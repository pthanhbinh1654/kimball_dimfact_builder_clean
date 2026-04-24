#!/usr/bin/env python3
"""
DWGen - Dimension Generator
=============================
Sinh dimension SQL sử dụng Jinja2 template.
Kimball Patterns:
  - Surrogate Key
  - Business Key (Natural Key)
  - SCD Type 1 / Type 2
  - Unknown Record (SK = -1)
"""

from __future__ import annotations
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from jinja2 import Environment, FileSystemLoader

from dwgen.models import DimConfig, TableMeta, ValidationResult
from dwgen.paths import get_templates_dir, prepend_sql_banner
from dwgen.validator.engine import ValidationEngine

# Kimball: dimension chỉ chứa business context, không metadata CDC/Airbyte
_METADATA_PATTERN = re.compile(r"^(_airbyte|_ab_|_ab_cdc)", re.I)

# region agent log
import json as _agent_json
import time as _agent_time
from pathlib import Path as _AgentPath


def _agent_debug_log(run_id: str, hypothesis_id: str, location: str, message: str, data: dict) -> None:
    """
    Lightweight NDJSON logger for debug mode.
    Writes to /home/b2203708/projects/TT/Dimfact/.cursor/debug.log
    """
    try:
        log_path = _AgentPath("/home/b2203708/projects/TT/Dimfact/.cursor/debug.log")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "id": f"log_{int(_agent_time.time() * 1000)}",
            "timestamp": int(_agent_time.time() * 1000),
            "runId": run_id,
            "hypothesisId": hypothesis_id,
            "location": location,
            "message": message,
            "data": data,
        }
        with log_path.open("a", encoding="utf-8") as f:
            f.write(_agent_json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        # Logging must never break main flow
        pass
# endregion


def _is_metadata_column(name: str) -> bool:
    """Cột metadata kỹ thuật (Airbyte/CDC) - không đưa vào dimension. Kể cả alias person_X__ab_cdc_*."""
    if not name:
        return False
    # Ngoài pattern Airbyte/CDC, coi cả cột kỹ thuật staging là metadata (không đưa vào dimension):
    # - _loaded_at: timestamp nạp dữ liệu
    # - _row_num: số thứ tự dùng cho dedup
    if name in ("_loaded_at", "_row_num", "etl_batch_id"):
        return True
    return bool(_METADATA_PATTERN.match(name)) or "_ab_cdc" in name or "_airbyte" in name


def _raw_table_name(table: str, source_name: str = "") -> str:
    """Chuẩn hóa tên bảng: bỏ 'stg_' và 'source_name_' nếu có."""
    t = table[4:] if table.startswith("stg_") else table
    if source_name and t.startswith(f"{source_name}_"):
        t = t[len(source_name) + 1:]
    return t


def _make_format_join(q: str = '"'):
    """Return a format_join filter that uses the correct quote character."""
    def _format_join(join_col: str, from_table: str, to_table: str) -> str:
        return f'{from_table}.{q}{join_col}{q} = {to_table}.{q}{join_col}{q}'
    return _format_join


def _sql_null_type_for_union(dtype: Optional[str], db_type: str) -> str:
    """SQL type for cast(null as ...) so UNION ALL branches align."""
    d = (dtype or "varchar").lower()
    if db_type == "mysql":
        if any(x in d for x in ("bigint", "int", "smallint", "tinyint")):
            return "bigint"
        if "bool" in d or d == "bit":
            return "tinyint"
        if "timestamp" in d or "datetime" in d:
            return "datetime"
        if d == "date":
            return "date"
        return "varchar(512)"
    if any(x in d for x in ("bigint", "int", "smallint")):
        return "bigint"
    if "bool" in d:
        return "boolean"
    if "timestamp" in d or "datetime" in d:
        return "timestamp"
    if d == "date":
        return "date"
    return "text"


def _build_union_fanin_branches(
    raw_tables: List[str],
    col_sel: List[Tuple],
    attr_types: Dict[str, str],
    q: str,
    db_type: str,
) -> List[Dict[str, Any]]:
    """
    Kimchinam v7 dim fan-in: normalize → UNION ALL (per-table rows, aligned columns).
    col_sel: [(output_name, table, source_col), ...]
    """
    union_cols: List[str] = []
    for t in col_sel or []:
        if not t:
            continue
        out = t[0]
        if out not in union_cols:
            union_cols.append(out)
    branches: List[Dict[str, Any]] = []
    for tbl in raw_tables:
        parts: List[str] = []
        for out_col in union_cols:
            src_col = None
            for o, t, src in col_sel or []:
                if o == out_col and t == tbl and src:
                    src_col = src
                    break
            if src_col:
                parts.append(f"{tbl}.{q}{src_col}{q} as {q}{out_col}{q}")
            else:
                nt = _sql_null_type_for_union(attr_types.get(out_col), db_type)
                parts.append(f"cast(null as {nt}) as {q}{out_col}{q}")
        branches.append({"table": tbl, "select_parts": parts})
    return branches


class DimensionGenerator:
    """Sinh dimension SQL từ Jinja2 template."""

    def __init__(self):
        self.env = Environment(
            loader=FileSystemLoader(str(get_templates_dir())),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.env.filters["format_join"] = _make_format_join('"')
        self.template = self.env.get_template("dimension.sql.j2")
        self.validator = ValidationEngine()

    def generate(
        self,
        config: DimConfig,
        tables_meta: Optional[List[TableMeta]] = None,
        db_type: str = "postgres",
    ) -> tuple:
        """
        Sinh dimension SQL.

        Returns:
            (sql: str, validation_results: List[ValidationResult])
        """
        from dwgen.generator.staging import _quote_ident_for

        q = '`' if db_type == 'mysql' else '"'
        self.env.filters["quote_ident"] = _quote_ident_for(db_type)
        self.env.filters["format_join"] = _make_format_join(q)

        # Validate first
        results = self.validator.validate_dimension(config, tables_meta)

        # Block if FATAL
        if self.validator.has_fatal(results):
            error_msg = self.validator.format_results(results)
            return f"-- ❌ VALIDATION FAILED\n-- {error_msg}", results

        # Generate SQL: template nhận source_tables = raw alias (sau _raw_table_name);
        # đọc staging qua source('staging', …) mặc định — không bắt buộc model stg_* trùng tên file dim.
        raw_tables = [_raw_table_name(t, config.source_name) for t in config.source_tables]
        source_ref_map_input = getattr(config, "source_ref_map", None) or {}
        source_ref_map = {
            t: str(source_ref_map_input.get(t) or f"stg_{t}")
            for t in raw_tables
        }
        # Neo đúng tên bảng stg_* đã chọn trên UI (multi-source: từng bảng tương ứng raw_tables index).
        for _i, _phys in enumerate(config.source_tables or []):
            _p = (_phys or "").strip()
            if not _p.lower().startswith("stg_"):
                continue
            _rk = _raw_table_name(_p, config.source_name)
            if _rk in source_ref_map:
                source_ref_map[_rk] = _p
        attr_types = getattr(config, "attribute_types", None) or {}

        # Kimball: loại metadata Airbyte/CDC khỏi dimension - chỉ giữ business attributes
        dim_attributes = [a for a in config.attributes if not _is_metadata_column(a)]

        business_keys = list(getattr(config, "business_keys", None) or [])
        if not business_keys and getattr(config, "business_key", None):
            business_keys = [config.business_key]
        excluded_from_hash = set(business_keys) | {"_loaded_at", "_row_num"}
        change_ts = getattr(config, "change_timestamp_column", None) or ""
        fallback_ts = getattr(config, "change_timestamp_fallback", None) or ""
        if change_ts:
            excluded_from_hash.add(change_ts)  # timestamp không nằm trong hashdiff
        if fallback_ts:
            excluded_from_hash.add(fallback_ts)  # fallback dùng cho _effective_ts → không vào hash
        # Auto-detect fallback nếu chưa có: createDate, created_at, create_date
        if not fallback_ts and change_ts and config.scd_type.value == 2:
            for cand in ("createDate", "created_at", "create_date"):
                if cand in dim_attributes and cand != change_ts:
                    fallback_ts = cand
                    excluded_from_hash.add(fallback_ts)
                    break
        # Hash chỉ chứa business attributes - KHÔNG metadata CDC
        hash_attributes = [a for a in dim_attributes if a not in excluded_from_hash]

        # CDC soft-delete: tạm thời KHÔNG bật auto-detect trên dimension
        # để tránh trường hợp toàn bộ bản ghi có _ab_cdc_deleted_at ≠ null bị loại hết.
        # Nếu cần soft-delete SCD2 theo CDC, sẽ thêm flag cấu hình riêng.
        cdc_deleted_col = ""
        # CDC ordering: dedup theo CDC timestamp (log_pos > updated_at) thay vì business timestamp
        cdc_order_col = "_ab_cdc_log_pos" if "_ab_cdc_log_pos" in attr_types else \
                       "_ab_cdc_updated_at" if "_ab_cdc_updated_at" in attr_types else ""
        # Chuẩn hóa join_conditions giống Fact: legacy + format mới (conditions[])
        raw_joins = getattr(config, "join_conditions", None) or []
        join_rows: Dict[str, dict] = {}
        for c in raw_joins:
            if not isinstance(c, dict):
                continue
            lt = _raw_table_name(str(c.get("left_table") or ""), config.source_name)
            rt = _raw_table_name(str(c.get("right_table") or ""), config.source_name)
            jt = c.get("join_type") or "left"
            if not lt or not rt:
                continue
            conds = c.get("conditions")
            if isinstance(conds, list):
                sub = []
                for sc in conds:
                    if not isinstance(sc, dict):
                        continue
                    t = sc.get("type")
                    if t == "column":
                        lc, rc = sc.get("left_column"), sc.get("right_column")
                        if lc and rc:
                            sub.append({"type": "column", "left_column": lc, "right_column": rc})
                    elif t == "constant":
                        tbl = _raw_table_name(str(sc.get("table") or ""), config.source_name)
                        col, val = sc.get("column"), sc.get("value")
                        if tbl and col and val is not None:
                            sub.append({"type": "constant", "table": tbl, "column": col, "value": str(val)})
                if sub:
                    key = rt
                    if key not in join_rows:
                        join_rows[key] = {"join_type": jt, "left_table": lt, "right_table": rt, "conditions": []}
                    join_rows[key]["conditions"].extend(sub)
                    join_rows[key]["join_type"] = jt
            else:
                lc, rc = c.get("left_column"), c.get("right_column")
                if lc and rc:
                    key = rt
                    if key not in join_rows:
                        join_rows[key] = {"join_type": jt, "left_table": lt, "right_table": rt, "conditions": []}
                    join_rows[key]["conditions"].append({"type": "column", "left_column": lc, "right_column": rc})
        join_conds = list(join_rows.values())
        join_type_map = {r["right_table"]: r.get("join_type", "left") for r in join_conds}
        dedup_keys: Dict[str, str] = {}
        if raw_tables:
            dedup_keys[raw_tables[0]] = business_keys[0] if business_keys else config.business_key
        for r in join_conds:
            for sc in r.get("conditions") or []:
                if sc.get("type") == "column" and sc.get("right_column"):
                    dedup_keys[r["right_table"]] = sc["right_column"]
                    break

        # Production: column_selections - [(output_name, table, source_col)] alias tránh trùng
        # col_sel: giữ CDC trong source để dùng cho logic (dedup, close). out_attrs: loại CDC khỏi DIM (kể cả alias person_X__ab_cdc_*)
        column_sources = getattr(config, "column_sources", None) or []
        if column_sources:
            col_sel = list(column_sources)
            out_attrs = [x[0] for x in col_sel if not _is_metadata_column(x[2] if len(x) > 2 else x[0])]
        else:
            col_sel = [(a, raw_tables[0] if raw_tables else "", a) for a in dim_attributes]
            out_attrs = dim_attributes

        # Detect available columns on first source table (attr_types + tables_meta fallback).
        first_table = raw_tables[0] if raw_tables else ""
        all_known_cols = set(attr_types.keys())
        if tables_meta and first_table:
            for tm in tables_meta:
                if _raw_table_name(tm.name, config.source_name) == first_table:
                    all_known_cols |= {c.name for c in tm.columns}
                    break

        # Idempotent CDC batch support:
        # - SCD2/6 templates filter staged input by `etl_batch_id`.
        # - Even if `etl_batch_id` is excluded from DIM attributes/hashes,
        #   we should only project it when the column actually exists.
        if (
            config.scd_type.value in (2, 6)
            and raw_tables
            and "etl_batch_id" in all_known_cols
            and not any((t[2] if len(t) > 2 else t[0]) == "etl_batch_id" for t in col_sel)
        ):
            col_sel.append(("etl_batch_id", raw_tables[0], "etl_batch_id"))

        # SCD2: output không nên chứa BK gốc nếu đã có <bk>_nk (tránh duplicate/confuse)
        out_attrs_filtered = out_attrs
        if config.scd_type.value == 2 and business_keys:
            out_attrs_filtered = [a for a in out_attrs if a not in set(business_keys)]

        # SCD2: BẮT BUỘC inject CDC/timestamp vào source nếu thiếu (tránh _effective_ts=1900)
        # Chỉ inject cột có trong attr_types (tức tồn tại thực sự trong schema)
        _ts_cols = (
            "cdc_updated_at",
            "_ab_cdc_updated_at",
            "modifiedDate",
            "createDate",
            "updated_at",
            "created_at",
        )
        if config.scd_type.value in (2, 6) and first_table:
            existing_src = {t[2] for t in col_sel if len(t) >= 3}
            # Inject timestamp-like columns used cho _effective_ts
            for src_col in _ts_cols:
                if src_col not in existing_src and src_col in all_known_cols:
                    col_sel.append((src_col, first_table, src_col))
                    existing_src.add(src_col)
            # Soft-delete flag: cần cho SCD2 đóng bản ghi current khi staging is_deleted (template rows_to_close).
            if "is_deleted" in all_known_cols and "is_deleted" not in existing_src:
                col_sel.append(("is_deleted", first_table, "is_deleted"))
                existing_src.add("is_deleted")
            # Inject _ab_cdc_deleted_at nếu có trong schema để dùng cho soft-delete SCD2
            if cdc_deleted_col and cdc_deleted_col in all_known_cols and cdc_deleted_col not in existing_src:
                col_sel.append((cdc_deleted_col, first_table, cdc_deleted_col))
                existing_src.add(cdc_deleted_col)
            # Kimchinam v7: đưa log_file/log_pos vào source CTE (metadata) để SCD2 dedup đúng thứ tự CDC
            for src_col in ("_ab_cdc_log_file", "_ab_cdc_log_pos"):
                if src_col in all_known_cols and src_col not in existing_src:
                    col_sel.append((src_col, first_table, src_col))
                    existing_src.add(src_col)
            # Event-driven SCD2: cần event_type để phân nhánh INSERT/UPDATE/DELETE
            if "event_type" in all_known_cols and "event_type" not in existing_src:
                col_sel.append(("event_type", first_table, "event_type"))
                existing_src.add("event_type")

        # Một nguồn: đồng bộ alias trong column_selections với raw_tables[0] (tránh stale UI → prefix khác FROM).
        if len(raw_tables) == 1 and col_sel:
            _canon = raw_tables[0]
            _fixed: List[Tuple[Any, ...]] = []
            for row in col_sel:
                if len(row) >= 3:
                    _fixed.append((row[0], _canon, row[2]))
                elif len(row) == 2:
                    _fixed.append((row[0], _canon, row[1]))
                else:
                    _fixed.append((row[0], _canon, row[0]))
            col_sel = _fixed

        # Inject SCD2 (is_deleted) vào col_sel → phải bổ sung vào attributes để staging CTE và template nhận diện.
        if config.scd_type.value == 2 and any(
            len(t) >= 3 and t[0] == "is_deleted" for t in col_sel
        ):
            if "is_deleted" not in out_attrs_filtered:
                out_attrs_filtered = list(out_attrs_filtered) + ["is_deleted"]

        # Per-table dedup order: change_timestamp chỉ dùng khi bảng đó thực sự có cột đó (tránh "column end_ does not exist" trên bảng phụ)
        table_columns: Dict[str, set] = {}
        for _out, tbl, src_col in (col_sel or []):
            if tbl:
                table_columns.setdefault(tbl, set()).add(src_col)
        dedup_order_column: Dict[str, Optional[str]] = {}
        for tbl in raw_tables:
            cols = table_columns.get(tbl, set())
            if change_ts and change_ts in cols:
                dedup_order_column[tbl] = change_ts
            elif fallback_ts and fallback_ts in cols:
                dedup_order_column[tbl] = fallback_ts
            else:
                for cand in ("modifiedDate", "createDate", "updated_at", "created_at", "_ab_cdc_updated_at"):
                    if cand in cols:
                        dedup_order_column[tbl] = cand
                        break
                else:
                    dedup_order_column[tbl] = None

        # Hash subset để giảm CPU. Rỗng = hash mọi attr (trừ BK, timestamp)
        hash_cols = getattr(config, "hash_columns", None) or []
        scd0_cols = set(getattr(config, "scd0_columns", None) or [])
        excluded = set(business_keys) | {"_loaded_at", "_row_num", change_ts, fallback_ts, "is_deleted"}
        # SCD0 columns: KHÔNG BAO GIỜ thay đổi → loại khỏi hash_diff
        excluded.update(scd0_cols)
        base_hash_attrs = out_attrs_filtered if config.scd_type.value in (2, 6) else out_attrs
        hash_for_md5 = hash_cols if hash_cols else [a for a in base_hash_attrs if a not in excluded]

        # SCD2: _effective_ts dùng timestamp thật. Thứ tự ưu tiên: CDC > modifiedDate > createDate
        def _output_name(col_sel_list, src_name: str) -> Optional[str]:
            for t in (col_sel_list or []):
                if len(t) >= 3 and t[2] == src_name:
                    return t[0]
            return None

        source_col_names = {x[0] for x in col_sel}
        source_src_names = {x[2] for x in col_sel if len(x) >= 3}
        all_attr_keys = set(attr_types.keys())

        def _cdc_src_col(*cands: str) -> str:
            for c in cands:
                if c not in all_attr_keys:
                    continue
                if not any(len(t) >= 3 and t[2] == c for t in col_sel):
                    continue
                return _output_name(col_sel, c) or c
            return ""

        cdc_order_file_src = ""
        cdc_order_pos_src = ""
        if config.scd_type.value in (2, 6):
            cdc_order_file_src = _cdc_src_col("_ab_cdc_log_file", "cdc_log_file")
            cdc_order_pos_src = _cdc_src_col("_ab_cdc_log_pos", "cdc_log_pos")
            # Nếu attribute_types rỗng nhưng tables_meta có CDC — vẫn bật order (inject đã thêm vào col_sel)
            if not cdc_order_file_src and any(len(t) >= 3 and t[2] == "_ab_cdc_log_file" for t in col_sel):
                cdc_order_file_src = _output_name(col_sel, "_ab_cdc_log_file") or "_ab_cdc_log_file"
            if not cdc_order_pos_src and any(len(t) >= 3 and t[2] == "_ab_cdc_log_pos" for t in col_sel):
                cdc_order_pos_src = _output_name(col_sel, "_ab_cdc_log_pos") or "_ab_cdc_log_pos"
        effective_ts_candidates: List[str] = []
        # Thứ tự coalesce _effective_ts: CDC → modified/create kinh doanh → change_ts config → các tên chuẩn khác
        for cand in (
            "cdc_updated_at",
            "_ab_cdc_updated_at",
            "modifiedDate",
            "createDate",
            change_ts,
            fallback_ts,
            "updated_at",
            "created_at",
        ):
            if not cand:
                continue
            out_name = _output_name(col_sel, cand)
            if not out_name or out_name in effective_ts_candidates:
                continue
            if out_name in source_col_names:
                effective_ts_candidates.append(out_name)
        if not effective_ts_candidates and col_sel:
            for t in col_sel:
                if len(t) >= 3 and any(ts in str(t[2]).lower() for ts in ("date", "time", "updated", "modified", "create")):
                    effective_ts_candidates.append(t[0])

        # Debug instrumentation: capture SCD2 generation context
        try:
            _agent_debug_log(
                run_id="pre-fix",
                hypothesis_id="dim-one-row",
                location="dwgen/generator/dimension.py:generate",
                message="SCD dimension generation context",
                data={
                    "dim_name": config.name,
                    "source_tables": raw_tables,
                    "business_key": config.business_key,
                    "business_keys": business_keys,
                    "scd_type": config.scd_type.value,
                    "attr_count": len(dim_attributes),
                    "out_attr_count": len(out_attrs_filtered),
                    "cdc_deleted_col": cdc_deleted_col,
                    "cdc_order_col": cdc_order_col,
                    "effective_ts_candidates": effective_ts_candidates,
                    "out_includes_business_key": (config.business_key in out_attrs),
                    "out_filtered_includes_business_key": (config.business_key in out_attrs_filtered),
                },
            )
        except Exception:
            pass

        # SCD3 columns: sinh cặp current_<attr> + previous_<attr>
        scd3_cols = list(getattr(config, "scd3_columns", None) or [])
        # Role-playing roles metadata
        rp_roles = list(getattr(config, "role_playing_roles", None) or [])
        # Audit columns flag
        audit_cols = bool(getattr(config, "audit_columns", False))

        dim_fanin_mode = (getattr(config, "dim_fanin_mode", None) or "join").strip().lower()
        union_fanin_branches: List[Dict[str, Any]] = []
        if len(raw_tables) > 1 and dim_fanin_mode == "union":
            union_fanin_branches = _build_union_fanin_branches(
                raw_tables, col_sel, attr_types, q, db_type
            )

        # PostgreSQL SCD2: MERGE event-driven (run_query) — single staging, cột output = tên nguồn (out == src).
        col_sel_simple = True
        for t in col_sel or []:
            if len(t) >= 3 and t[0] != t[2]:
                col_sel_simple = False
                break
        # PG SCD2 window: chỉ khi bật rõ (staging event buffer). Mặc định snapshot staging → incremental hash compare.
        use_pg_window_scd2 = (
            bool(getattr(config, "use_event_stream_scd2", False))
            and config.scd_type.value == 2
            and db_type == "postgres"
            and len(raw_tables) == 1
            and not (dim_fanin_mode == "union" and union_fanin_branches)
            and col_sel_simple
        )
        staging_ref_model_name = (
            str(source_ref_map.get(raw_tables[0], f"stg_{raw_tables[0]}"))
            if raw_tables
            else ""
        )

        def _staging_model_exists(model_name: str) -> bool:
            mn = (model_name or "").strip()
            if not mn:
                return False
            project_root = Path(__file__).resolve().parents[3]
            return (project_root / "models" / "staging" / f"{mn}.sql").exists()

        # Ưu tiên ref(stg_*) để không phụ thuộc source name/schema (đỡ lỗi khi đổi DB/schema/case source).
        # Fallback source('staging', ...) nếu project chưa có đủ model node tương ứng.
        _stg_models = [str(source_ref_map.get(t, f"stg_{t}")) for t in raw_tables]
        use_ref_for_staging = bool(raw_tables) and all(_staging_model_exists(m) for m in _stg_models)

        # Một nguồn + tên vật lý stg_* trên UI: dùng làm identifier source('staging', …) tuyệt đối,
        # tránh source_ref_map từ request lệch với bảng đã chọn (vd. dim_*_new vs stg_*).
        primary_staging_source_table = ""
        if (
            len(raw_tables) == 1
            and config.source_tables
            and (config.source_tables[0] or "").strip().lower().startswith("stg_")
        ):
            primary_staging_source_table = (config.source_tables[0] or "").strip()

        sql = self.template.render(
            dim_name=config.name,
            entity_name=config.entity_name(),
            business_key=config.business_key,
            business_keys=business_keys,
            source_tables=raw_tables,
            source_ref_map=source_ref_map,
            primary_staging_source_table=primary_staging_source_table,
            attributes=out_attrs_filtered,
            dim_attributes=dim_attributes,
            hash_attributes=hash_for_md5,
            attribute_types=attr_types,
            join_columns=config.join_columns,
            join_conditions=join_conds,
            join_type_map=join_type_map,
            dedup_keys=dedup_keys,
            dedup_order_column=dedup_order_column,
            column_selections=col_sel,
            scd_type=config.scd_type.value,
            source_name=config.source_name,
            change_timestamp_column=change_ts,
            change_timestamp_fallback=fallback_ts,
            cdc_deleted_at_column=cdc_deleted_col,
            cdc_order_column=cdc_order_col,
            cdc_order_file_src=cdc_order_file_src,
            cdc_order_pos_src=cdc_order_pos_src,
            effective_ts_candidates=effective_ts_candidates,
            has_event_type_column=("event_type" in source_col_names or "event_type" in source_src_names),
            # SCD 0/3/6 extensions
            scd0_columns=list(scd0_cols),
            scd3_columns=scd3_cols,
            role_playing_roles=rp_roles,
            audit_columns=audit_cols,
            surrogate_key_strategy=getattr(config, "surrogate_key_strategy", "hash") or "hash",
            q=q,
            db_type=db_type,
            materialization=getattr(config, 'materialization', 'table'),
            dim_fanin_mode=dim_fanin_mode,
            union_fanin_branches=union_fanin_branches,
            use_pg_window_scd2=use_pg_window_scd2,
            use_ref_for_staging=use_ref_for_staging,
            staging_ref_model_name=staging_ref_model_name,
        )

        sql = prepend_sql_banner(
            sql,
            generator="dimension",
            model_name=config.name,
        )
        return sql, results

    def generate_date_dim(
        self,
        dim_name: str,
        start_date: str,
        end_date: str,
        holidays: Optional[List[str]] = None,
        db_type: str = "postgres",
        materialization: str = "table",
        locale: str = "vi",
    ) -> str:
        """Generate a standalone date dimension using a recursive CTE (no source/ref)."""
        tpl = self.env.get_template("dim_date.sql.j2")
        q = '`' if db_type == 'mysql' else '"'
        return prepend_sql_banner(
            tpl.render(
                dim_name=dim_name,
                start_date=start_date,
                end_date=end_date,
                holidays=holidays or [],
                q=q,
                db_type=db_type,
                materialization=materialization,
                locale=(locale or "vi").lower(),
            ),
            generator="dim_date",
            model_name=dim_name,
        )

    def generate_junk_dim(
        self,
        dim_name: str,
        source_table: str,
        junk_columns: List[str],
        db_type: str = "postgres",
        materialization: str = "table",
    ) -> str:
        """Generate a junk dimension combining low-cardinality flags into one table."""
        entity_name = dim_name.replace("dim_", "")
        tpl = self.env.get_template("dim_junk.sql.j2")
        q = '`' if db_type == 'mysql' else '"'
        return prepend_sql_banner(
            tpl.render(
                dim_name=dim_name,
                entity_name=entity_name,
                source_table=source_table,
                junk_columns=junk_columns,
                q=q,
                db_type=db_type,
                materialization=materialization,
            ),
            generator="dim_junk",
            model_name=dim_name,
        )

    def generate_from_raw(
        self,
        dim_name: str,
        source_tables: List[str],
        all_columns: List[tuple],  # [(name, data_type), ...] hoặc từ column_sources
        natural_key: str = "",
        natural_keys: Optional[List[str]] = None,
        scd_type: int = 1,
        source_name: str = "giaviet",
        join_columns: List[str] = None,
        join_conditions: List[dict] = None,
        change_timestamp_column: str = "",
        column_sources: List[Tuple[str, str, str]] = None,  # [(output_name, table, source_col)]
        hash_columns: List[str] = None,
        surrogate_key_strategy: str = "hash",
        source_ref_map: Optional[Dict[str, str]] = None,
        db_type: str = "postgres",
        materialization: str = "table",
        scd0_columns: List[str] = None,
        scd3_columns: List[str] = None,
        role_playing_roles: List[dict] = None,
        audit_columns: bool = False,
        dim_fanin_mode: Optional[str] = None,
    ) -> tuple:
        """Backward-compatible API with SCD 0/3/6 support."""
        from dwgen.models import SCDType

        col_sources = column_sources or []
        if col_sources:
            col_names = [x[0] for x in col_sources]
            attr_types = {}
            for _out, _tbl, src in col_sources:
                attr_types[_out] = next((d for n, d in all_columns if n == src), "varchar")
        else:
            col_names = [col[0] for col in all_columns]
            attr_types = {col[0]: col[1] for col in all_columns}
        if not change_timestamp_column and scd_type in (2, 6):
            for cand in ("modifiedDate", "modified_date", "updated_at", "updateDate"):
                if cand in col_names:
                    change_timestamp_column = cand
                    break
        change_timestamp_fallback = ""
        if change_timestamp_column and scd_type in (2, 6):
            for cand in ("createDate", "created_at", "create_date"):
                if cand in col_names and cand != change_timestamp_column:
                    change_timestamp_fallback = cand
                    break
        nk_list = [str(x).strip() for x in (natural_keys or []) if str(x).strip()]
        if not nk_list and natural_key:
            nk_list = [natural_key]
        primary_nk = nk_list[0] if nk_list else natural_key
        config = DimConfig(
            name=dim_name,
            business_key=primary_nk,
            business_keys=nk_list,
            source_tables=source_tables,
            attributes=col_names,
            scd_type=SCDType(scd_type),
            source_name=source_name,
            join_columns=join_columns or [],
            join_conditions=join_conditions or [],
            attribute_types=attr_types,
            change_timestamp_column=change_timestamp_column,
            change_timestamp_fallback=change_timestamp_fallback,
            column_sources=col_sources,
            hash_columns=hash_columns or [],
            scd0_columns=scd0_columns or [],
            scd3_columns=scd3_columns or [],
            role_playing_roles=role_playing_roles or [],
            audit_columns=audit_columns,
        )
        # Template-level variable; not part of DimConfig dataclass contract.
        setattr(config, "surrogate_key_strategy", (surrogate_key_strategy or "hash"))
        setattr(config, "source_ref_map", source_ref_map or {})
        config.materialization = materialization
        if dim_fanin_mode is not None:
            setattr(config, "dim_fanin_mode", str(dim_fanin_mode).strip().lower())
        return self.generate(config, db_type=db_type)
