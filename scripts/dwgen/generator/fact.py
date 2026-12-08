#!/usr/bin/env python3
"""
DWGen - Fact Generator
=======================
Sinh fact SQL sử dụng Jinja2 template.
Kimball Patterns:
  - Grain Declaration (BẮT BUỘC)
  - Surrogate Key from grain columns
  - Dimension FK Lookup (COALESCE → -1)
  - Measures with additivity
  - Degenerate Dimensions
  - Incremental support
"""

from __future__ import annotations
from typing import Dict, List, Optional

from jinja2 import Environment, FileSystemLoader

from dwgen.models import (
    Additivity, FactConfig, FactType, MeasureConfig, TableMeta, ValidationResult,
)
from dwgen.paths import get_templates_dir, prepend_sql_banner
from dwgen.validator.engine import ValidationEngine


def _raw_table_name(table: str, source_name: str = "") -> str:
    """Chuẩn hóa tên bảng: bỏ 'stg_' và 'source_name_' nếu có."""
    t = table[4:] if table.startswith("stg_") else table
    if source_name and t.startswith(f"{source_name}_"):
        t = t[len(source_name) + 1:]
    return t


def _normalize_table_alias(table: str, source_name: str = "") -> str:
    """
    Normalize table identifier from UI/config to generator alias space.
    Accepts forms: stg_xxx, schema.stg_xxx, raw alias xxx.
    """
    t = (table or "").strip()
    if not t:
        return ""
    if "." in t:
        t = t.split(".")[-1].strip()
    return _raw_table_name(t, source_name)


def _infer_pk_from_table_name(table_name: str) -> str:
    """
    Suy luận tên cột PK phổ biến từ tên bảng (vd: cfla_LichThi → lichThiId).
    Dùng khi polymorphic join chỉ có type_value (LichThi) chứ không có Table.column.
    """
    if not table_name or "." in table_name:
        return ""
    # Lấy entity name (phần có chữ hoa đầu): cfla_LichThi → LichThi, SUKIEN_SuKien → SuKien
    parts = table_name.replace(".", "_").split("_")
    entity = ""
    for p in parts:
        if p and p[0].isupper():
            entity = p
            break
    if not entity:
        entity = parts[-1] if parts else table_name
    # camelCase entity + Id: LichThi → lichThiId, SuKien → suKienId
    if len(entity) > 1:
        return entity[0].lower() + entity[1:] + "Id"
    return entity.lower() + "Id"


def _make_format_join(q: str = '"'):
    """Return a format_join filter that uses the correct quote character."""
    def _format_join(join_col: str, from_table: str, to_table: str) -> str:
        return f'{from_table}.{q}{join_col}{q} = {to_table}.{q}{join_col}{q}'
    return _format_join


def _safe_join_type(value: str | None, default: str = "inner") -> str:
    """Normalize join type to one of left/right/inner."""
    v = (value or default or "inner").strip().lower()
    return v if v in {"left", "right", "inner"} else default


def _fact_sk_column_alias(event_name: str) -> str:
    """SK cột fact = sk_fact_<hậu tố>; bỏ prefix fact_/dim_, tail thông minh khi kết thúc bằng số."""
    ev = (event_name or "").strip()
    if ev.startswith("fact_"):
        ev = ev[5:]
    if ev.startswith("dim_"):
        ev = ev[4:]
    parts = [p for p in ev.split("_") if p]
    if not parts:
        return "sk_fact_grain"
    tail = parts[-1]
    if tail.isdigit() and len(parts) >= 2:
        tail = f"{parts[-2]}_{tail}"
    return f"sk_fact_{tail}"


class FactGenerator:
    """Sinh fact SQL từ Jinja2 template."""

    def __init__(self):
        self.env = Environment(
            loader=FileSystemLoader(str(get_templates_dir())),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        from dwgen.generator.staging import _quote_ident_for
        self.env.filters["quote"] = lambda s: f"'{s}'"
        self.env.filters["quote_ident"] = _quote_ident_for("postgres")
        self.env.filters["format_join"] = _make_format_join('"')
        self.template = self.env.get_template("fact.sql.j2")
        self.snapshot_template = self.env.get_template("fact_snapshot.sql.j2")
        self.validator = ValidationEngine()

    def generate(
        self,
        config: FactConfig,
        tables_meta: Optional[List[TableMeta]] = None,
        db_type: str = "postgres",
    ) -> tuple:
        """
        Sinh fact SQL.

        Returns:
            (sql: str, validation_results: List[ValidationResult])
        """
        from dwgen.generator.staging import _quote_ident_for

        q = '`' if db_type == 'mysql' else '"'
        self.env.filters["quote_ident"] = _quote_ident_for(db_type)
        self.env.filters["format_join"] = _make_format_join(q)

        # Validate first
        results = self.validator.validate_fact(config, tables_meta)

        # Block if FATAL
        if self.validator.has_fatal(results):
            error_msg = self.validator.format_results(results)
            return f"-- ❌ VALIDATION FAILED\n-- {error_msg}", results

        # Prepare measure dicts for template
        measures_data = [
            {"column": m.column, "additivity": m.additivity.value}
            for m in config.measures
        ]

        # Generate SQL - dùng raw table names cho ref() để tránh stg_stg_xxx, stg_giaviet_giaviet_xxx
        source_ref_map_input = getattr(config, "source_ref_map", None) or {}
        def _latest_model_name(base: str) -> str:
            # User requested not to use *_latest naming.
            # Also normalize incoming mappings that may still carry that suffix.
            name = str(base or "").strip()
            if name.lower().endswith("_latest"):
                return name[:-7]
            return name
        def _strip_latest_suffix(name: str) -> str:
            n = str(name or "").strip()
            return n[:-7] if n.lower().endswith("_latest") else n
        raw_tables = [_strip_latest_suffix(_raw_table_name(t, config.source_name)) for t in config.source_tables]
        def _source_map_value(table_name: str) -> str:
            # Accept both normalized key and legacy "<name>_latest" key from older UI payloads.
            v = source_ref_map_input.get(table_name)
            if not v:
                v = source_ref_map_input.get(f"{table_name}_latest")
            if v:
                return str(v)
            # If upstream table is already a model (dim_/fact_), default to itself.
            if str(table_name).startswith("dim_") or str(table_name).startswith("fact_"):
                return str(table_name)
            return f"stg_{table_name}"
        source_ref_map = {
            t: _source_map_value(t)
            for t in raw_tables
        }
        source_ref_map_latest = {}
        for t in raw_tables:
            base_name = _latest_model_name(_source_map_value(t))
            source_ref_map_latest[t] = base_name
            # Defensive alias: if any caller still references table name with *_latest.
            source_ref_map_latest[f"{t}_latest"] = base_name
        # Chuẩn hóa join_conditions: hỗ trợ legacy (left_column/right_column) và format mới (conditions[])
        # Output: [{ join_type, left_table, right_table, conditions: [ {type, ...} ] }]
        raw_joins = getattr(config, "join_conditions", None) or []
        join_rows: Dict[str, dict] = {}  # right_table -> normalized row
        for c in raw_joins:
            if not isinstance(c, dict):
                continue
            lt = _raw_table_name(str(c.get("left_table") or ""), config.source_name)
            rt = _raw_table_name(str(c.get("right_table") or ""), config.source_name)
            jt = _safe_join_type(c.get("join_type"), default="left")
            if not lt or not rt:
                continue
            conds = c.get("conditions")
            if isinstance(conds, list):
                # Format mới: conditions[]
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
                        if tbl and col and val is not None and str(val).strip() != "":
                            sub.append({"type": "constant", "table": tbl, "column": col, "value": str(val)})
                if sub:
                    key = rt
                    if key not in join_rows:
                        join_rows[key] = {"join_type": jt, "left_table": lt, "right_table": rt, "conditions": []}
                    join_rows[key]["conditions"].extend(sub)
                    join_rows[key]["join_type"] = jt
            else:
                # Legacy: left_column, right_column
                lc, rc = c.get("left_column"), c.get("right_column")
                if lc and rc:
                    key = rt
                    if key not in join_rows:
                        join_rows[key] = {"join_type": jt, "left_table": lt, "right_table": rt, "conditions": []}
                    join_rows[key]["conditions"].append({"type": "column", "left_column": lc, "right_column": rc})
        join_conds = list(join_rows.values())
        # Build table -> join_type map — đúng theo lựa chọn UI (LEFT / INNER / RIGHT).
        join_type_map: Dict[str, str] = {}
        for r in join_conds:
            rt = r["right_table"]
            jt = _safe_join_type(r.get("join_type"), default="left")
            join_type_map[rt] = jt

        # Fact SQL template (fact.sql.j2) expects `join_conditions` in a *flat* shape:
        #   [{ left_table, left_column, right_table, right_column }]
        # Our normalized join_conds carry nested `conditions: [{type, ...}]`.
        # If we pass nested structure directly, Jinja will render undefined fields
        # as empty strings => invalid SQL like `."" = ""`.
        join_conditions_flat: List[Dict[str, str]] = []
        import re as _re
        def _sql_literal(v: str) -> str:
            vv = (v or "").strip()
            if vv == "":
                return ""
            if vv.lower() == "null":
                return "NULL"
            # number (int/decimal)
            if _re.match(r"^-?\d+(\.\d+)?$", vv):
                return vv
            # already quoted
            if (len(vv) >= 2 and ((vv[0] == vv[-1] and vv[0] in ("'", '"')))):
                return vv
            # fallback: treat as string
            return "'" + vv.replace("'", "''") + "'"

        for jr in join_conds:
            lt = jr.get("left_table", "")
            rt = jr.get("right_table", "")
            for sc in jr.get("conditions") or []:
                if sc.get("type") == "column":
                    lc = sc.get("left_column") or ""
                    rc = sc.get("right_column") or ""
                    if lc and rc:
                        join_conditions_flat.append({
                            "type": "column",
                            "left_table": lt,
                            "left_column": lc,
                            "right_table": rt,
                            "right_column": rc,
                        })
                elif sc.get("type") == "constant":
                    tbl = sc.get("table") or lt or rt
                    col = sc.get("column") or ""
                    val = sc.get("value") or ""
                    value_sql = _sql_literal(str(val))
                    if tbl and col and value_sql:
                        join_conditions_flat.append({
                            "type": "constant",
                            "right_table": rt,
                            "table": tbl,
                            "column": col,
                            "value_sql": value_sql,
                        })
        # Dedup key: right_column từ column join, hoặc parse "Table.column" từ constant value
        dedup_keys: Dict[str, str] = {}
        if raw_tables:
            dedup_keys[raw_tables[0]] = config.grain_columns[0] if config.grain_columns else "id"
        for r in join_conds:
            rt = r["right_table"]
            if rt in dedup_keys:
                continue
            for sc in r.get("conditions") or []:
                if sc.get("type") == "column" and sc.get("right_column"):
                    dedup_keys[rt] = sc["right_column"]
                    break
                elif sc.get("type") == "constant":
                    # value phải có dạng "RightTable.column" (ví dụ cfla_LichThi.lichThiId).
                    # Bỏ qua nếu là class name (vd: vn.ctu.edu.cfla.model.LichThi → LichThi không phải cột).
                    val = str(sc.get("value") or "")
                    if "." in val:
                        prefix, col = val.rsplit(".", 1)
                        if col and col.strip():
                            # Chỉ dùng khi prefix khớp right table (ref đến cột của bảng đích)
                            if prefix.strip().lower() == rt.lower():
                                dedup_keys[rt] = col.strip()
                                break
            # Fallback: polymorphic join thường không có Table.column trong value → suy luận PK
            if rt not in dedup_keys:
                inferred = _infer_pk_from_table_name(rt)
                if inferred:
                    dedup_keys[rt] = inferred

        # Polymorphic fix: nếu constant có column=classPK (hoặc tương tự) mà value giống class name
        # (vd vn.ctu.edu.cfla.model.LichThi) thì thay bằng RightTable.PK để sinh column reference.
        _FK_COLS = ("classpk", "class_pk", "typeid", "type_id")
        def _looks_like_class_name(v: str) -> bool:
            v = (v or "").strip()
            return "." in v and ("model." in v.lower() or v.count(".") >= 2)
        for r in join_conds:
            rt = r["right_table"]
            pk_col = dedup_keys.get(rt) or _infer_pk_from_table_name(rt)
            if not pk_col:
                continue
            for sc in r.get("conditions") or []:
                if sc.get("type") != "constant":
                    continue
                col = (sc.get("column") or "").strip().lower()
                val = str(sc.get("value") or "").strip()
                if col in _FK_COLS and _looks_like_class_name(val) and not val.lower().startswith(rt.lower()):
                    sc["value"] = f"{rt}.{pk_col}"

        # Dedup order: user column > event_date > _ab_cdc_log_pos (CDC out-of-order) > 1
        dedup_order = (
            getattr(config, "incremental_column", None)
            or getattr(config, "event_date_column", None)
            or "_ab_cdc_log_pos"
        )
        dedup_order = dedup_order or "1"

        # Deduplicate: grain ≠ degenerate ≠ measure. Loại CDC metadata khỏi degenerate/measure.
        _METADATA_PREFIXES = ("_airbyte", "_ab_", "_ab_cdc")
        def _is_metadata(col: str) -> bool:
            # Internal dedup CDC cursor must be available for fact-level CDC ordering.
            if (col or "").strip() == "_ab_cdc_cursor":
                return False
            return col and (any(col.startswith(p) for p in _METADATA_PREFIXES) or "_ab_cdc" in col)
        grain_set = set(config.grain_columns)
        deg_filtered = [d for d in (config.degenerate_dims or []) if d not in grain_set and not _is_metadata(d)]
        deg_set = set(deg_filtered)
        measures_filtered = [
            m for m in measures_data
            if m["column"] not in grain_set and m["column"] not in deg_set and not _is_metadata(m["column"])
        ]

        # Cột cần từ source: grain + degenerate + measures + FK dùng cho lookup. Loại CDC metadata.
        event_date = getattr(config, "event_date_column", None) or ""
        fact_cols = list(grain_set) + deg_filtered + [m["column"] for m in measures_filtered]
        _ssp = getattr(config, "staging_snapshot_pipeline", True)
        # Legacy event+CDC fact: cần cursor để template dedup/watermark.
        if not _ssp and "_ab_cdc_cursor" not in fact_cols:
            fact_cols.append("_ab_cdc_cursor")
        normalized_dim_lookups = []
        for lk in (config.dimension_lookups or []):
            if isinstance(lk, dict):
                item = dict(lk)
                item.setdefault("sk_strategy", item.get("surrogate_key_strategy") or "hash")
                item.setdefault("is_scd2", True)
            else:
                item = {
                    "dim_name": getattr(lk, "dim_name", ""),
                    "natural_key": getattr(lk, "natural_key", ""),
                    "source_column": getattr(lk, "source_column", ""),
                    "fact_column": getattr(lk, "fact_column", ""),
                    "source_table": getattr(lk, "source_table", ""),
                    "sk_strategy": getattr(lk, "sk_strategy", None) or getattr(lk, "surrogate_key_strategy", None) or "hash",
                    "is_scd2": getattr(lk, "is_scd2", True),
                    "join_type": getattr(lk, "join_type", "left"),
                }
            item.setdefault("is_scd2", True)
            item["join_type"] = _safe_join_type(item.get("join_type"), default="left")
            nk = item.get("natural_key") or ""
            if not item.get("source_column"):
                # Ưu tiên fact_column (FK staging từ UI) trước khi suy từ natural_key.
                fc = item.get("fact_column") or ""
                if fc:
                    item["source_column"] = fc
                elif nk.endswith("_nk"):
                    item["source_column"] = nk[:-3]
                else:
                    item["source_column"] = nk
            normalized_dim_lookups.append(item)

        def _lookup_is_scd2(lk: dict) -> bool:
            v = lk.get("is_scd2", True)
            return v not in (False, "false", "False", 0, "0")

        for lk in normalized_dim_lookups:
            # Cột FK bên Fact: source_column | fact_column | natural_key
            src = lk.get("source_column") or lk.get("fact_column") or lk.get("natural_key")
            if src and src not in fact_cols:
                fact_cols.append(src)
        _has_scd2 = any(_lookup_is_scd2(lk) for lk in normalized_dim_lookups)
        _scd2_ts_col = (event_date or "").strip()
        # System-time mode: FACT join DIM theo is_current/is_deleted, không bắt buộc event_date_column.
        if _scd2_ts_col and _scd2_ts_col not in fact_cols:
            fact_cols.append(_scd2_ts_col)
        if getattr(config, "exclude_is_deleted", True) and "is_deleted" not in fact_cols:
            fact_cols.append("is_deleted")
        inc_col = getattr(config, "incremental_column", None) or ""
        if config.incremental and inc_col and inc_col not in fact_cols:
            fact_cols.append(inc_col)
        fact_cols = [c for c in fact_cols if not _is_metadata(c)]
        # Multi-source + driver là dim: grain dedup ưu tiên system-time (cdc_updated_at).
        _fbp = (getattr(config, "fact_build_pattern", "join_fact") or "join_fact").strip().lower()
        if (
            _ssp
            and _fbp != "union_event"
            and len(raw_tables or []) > 1
            and config.grain_columns
            and raw_tables
            and str(raw_tables[0]).startswith("dim_")
            and "cdc_updated_at" not in fact_cols
        ):
            fact_cols.append("cdc_updated_at")

        # Với multi-source, cùng một tên cột có thể xuất hiện ở nhiều bảng (vd kyThiId ở cả cfla_LichThi và cfla_KyThi).
        # Build map: column -> [tables] cung cấp cột đó.
        column_source_map: Dict[str, set] = {c: set() for c in fact_cols}
        if raw_tables:
            main_table = raw_tables[0]
        else:
            main_table = None

        # Cột FK từ dimension lookups — KHÔNG mặc định main_table (thường ở bảng phụ: cfla_LichThi, cfla_KyThi).
        fk_cols = {lk.get("source_column") or lk.get("fact_column") or lk.get("natural_key")
                   for lk in normalized_dim_lookups if lk.get("source_column") or lk.get("fact_column") or lk.get("natural_key")}

        # Chỉ gán main_table cho grain, degenerate, measures, event/CDC time cho SCD2, incremental — cột thường có ở bảng chính.
        main_table_cols = grain_set | set(deg_filtered) | {m["column"] for m in measures_filtered}
        if _scd2_ts_col:
            main_table_cols.add(_scd2_ts_col)
        if inc_col:
            main_table_cols.add(inc_col)
        if getattr(config, "exclude_is_deleted", True):
            main_table_cols.add("is_deleted")
        if (
            _ssp
            and _fbp != "union_event"
            and len(raw_tables or []) > 1
            and config.grain_columns
            and raw_tables
            and str(raw_tables[0]).startswith("dim_")
        ):
            main_table_cols.add("cdc_updated_at")
        if main_table:
            for c in main_table_cols:
                if c in column_source_map:
                    column_source_map[c].add(main_table)

        # Measures: honor explicit source table mapping from backend/UI when provided.
        raw_lookup = {t.lower(): t for t in (raw_tables or [])}
        measure_source_map = getattr(config, "measure_source_map", None) or {}
        for m in measures_filtered:
            col = m.get("column")
            if not col:
                continue
            src_tbl = _normalize_table_alias(str(measure_source_map.get(col) or ""), config.source_name)
            if not src_tbl:
                continue
            resolved_tbl = raw_lookup.get(src_tbl.lower())
            if resolved_tbl:
                column_source_map[col] = {resolved_tbl}

        # Additional columns: explicit alias -> source table mapping from UI/backend.
        additional_column_source_map = getattr(config, "additional_column_source_map", None) or {}
        for out_col, src_alias in additional_column_source_map.items():
            if not out_col:
                continue
            src_tbl = _normalize_table_alias(str(src_alias or ""), config.source_name)
            if not src_tbl:
                continue
            resolved_tbl = raw_lookup.get(src_tbl.lower())
            if resolved_tbl and out_col in column_source_map:
                column_source_map[out_col] = {resolved_tbl}

        # Từ join_conditions: ánh xạ left/right_column về từng bảng.
        for jr in join_conds:
            lt = jr.get("left_table")
            rt = jr.get("right_table")
            for cond in jr.get("conditions") or []:
                if cond.get("type") == "column":
                    lc = cond.get("left_column")
                    rc = cond.get("right_column")
                    if lc in column_source_map and lt:
                        column_source_map[lc].add(lt)
                    if rc in column_source_map and rt:
                        column_source_map[rc].add(rt)
                elif cond.get("type") == "constant":
                    val = str(cond.get("value") or "")
                    if "." in val:
                        prefix, col = val.rsplit(".", 1)
                        col = col.strip()
                        if col in column_source_map:
                            tbl = prefix.strip()
                            if tbl:
                                column_source_map[col].add(tbl)

        # Bảng chứa FK: luôn dùng source_table khi user đã chọn (bỏ qua join inference).
        # Robust normalize: chấp nhận source_table dạng stg_xxx / schema.stg_xxx / raw alias.
        raw_lookup = {t.lower(): t for t in (raw_tables or [])}
        for lk in normalized_dim_lookups:
            src = lk.get("source_column") or lk.get("fact_column") or lk.get("natural_key")
            st = _normalize_table_alias(lk.get("source_table") or "", config.source_name)
            if not (src and st):
                continue
            resolved = raw_lookup.get(st.lower())
            if resolved:
                column_source_map[src] = {resolved}

        # Global explicit mapping from backend (grain/degenerate/event/incremental/measure/additional).
        explicit_source_map = getattr(config, "fact_column_source_map", None) or {}
        for out_col, src_alias in explicit_source_map.items():
            if not out_col:
                continue
            src_tbl = _normalize_table_alias(str(src_alias or ""), config.source_name)
            if not src_tbl:
                continue
            resolved = raw_lookup.get(src_tbl.lower())
            if resolved and out_col in column_source_map:
                # Explicit mapping wins; avoid wrong fallback to main table.
                column_source_map[out_col] = {resolved}

        # Xóa main_table khỏi cột FK khi có bảng khác — tránh coalesce(main.col, ...) khi main không có col.
        for c in fk_cols:
            if c in column_source_map and main_table in column_source_map[c] and len(column_source_map[c]) > 1:
                column_source_map[c].discard(main_table)

        # Fallback: cột chưa có bảng nào → dùng main_table.
        for c, tbls in column_source_map.items():
            if not tbls and main_table:
                tbls.add(main_table)

        inc_strategy = getattr(config, "incremental_strategy", None) or "append"
        if getattr(config, "staging_snapshot_pipeline", True) and config.incremental:
            inc_strategy = "delete+insert"
        lookback = getattr(config, "incremental_lookback_days", None)
        if lookback is None:
            # Kimchinam v7: incremental CDC log-based, no lookback by default.
            lookback = 0

        sql = self.template.render(
            fact_name=config.name,
            event_name=config.event_name(),
            fact_sk_column=_fact_sk_column_alias(config.event_name()),
            grain_description=config.grain_description,
            grain_columns=config.grain_columns,
            source_tables=raw_tables,
            source_ref_map=source_ref_map,
            source_ref_map_latest=source_ref_map_latest,
            fact_type=config.fact_type.value,
            measures=measures_filtered,
            measure_numeric_map=(getattr(config, "measure_numeric_map", None) or {}),
            column_source_expr_map=(getattr(config, "additional_column_expr_map", None) or {}),
            degenerate_dims=deg_filtered,
            fact_columns=fact_cols,
            dimension_lookups=normalized_dim_lookups,
             column_source_map={k: sorted(v) for k, v in column_source_map.items()},
            join_columns=config.join_columns,
            join_conditions=join_conditions_flat,
            join_type_map=join_type_map,
            dedup_keys=dedup_keys,
            dedup_order=dedup_order,
            source_name=config.source_name,
            dimension_schema=(getattr(config, "dimension_schema", None) or getattr(config, "schema", None) or "public"),
            source_schema=(getattr(config, "source_schema", None) or getattr(config, "source_name", None) or "public"),
            incremental=config.incremental,
            incremental_column=config.incremental_column,
            event_date_column=_scd2_ts_col,
            incremental_strategy=inc_strategy,
            lookback_days=lookback,
            # New fact types
            is_factless=getattr(config, 'is_factless', False),
            is_late_arriving=getattr(config, 'is_late_arriving', False),
            hash_diff=getattr(config, 'hash_diff', False),
            is_aggregate=getattr(config, 'is_aggregate', False),
            aggregate_group_by=getattr(config, 'aggregate_group_by', None) or [],
            aggregate_functions=getattr(config, 'aggregate_functions', None) or [],
            milestone_dates=getattr(config, 'milestone_dates', None) or [],
            bridge_fks=getattr(config, 'bridge_fks', None) or [],
            staging_from_source=getattr(config, 'staging_from_source', True),
            staging_latest_mode=getattr(config, 'staging_latest_mode', 'use_latest_models'),
            staging_snapshot_pipeline=getattr(config, "staging_snapshot_pipeline", True),
            exclude_is_deleted=getattr(config, "exclude_is_deleted", True),
            fact_build_pattern=(getattr(config, "fact_build_pattern", "join_fact") or "join_fact").strip().lower(),
            event_type_column=(getattr(config, "event_type_column", "event_type") or "event_type").strip(),
            event_type_map=(getattr(config, "event_type_map", None) or {}),
            q=q,
            db_type=db_type,
            materialization=getattr(config, 'materialization', 'table'),
        )

        sql = prepend_sql_banner(
            sql,
            generator="fact",
            model_name=config.name,
        )
        return sql, results

    def generate_snapshot(
        self,
        fact_name: str,
        source_table: str,
        snapshot_date_column: str,
        snapshot_period: str,
        dimension_keys: List[str],
        measures: List[Dict[str, str]],
        grain_description: str = "",
        db_type: str = "postgres",
    ) -> tuple:
        """
        Generate periodic snapshot fact SQL.

        Args:
            fact_name: Name of the fact table (e.g. fact_monthly_revenue).
            source_table: Single staging/source table name.
            snapshot_date_column: Column used as snapshot date.
            snapshot_period: 'daily', 'weekly', or 'monthly'.
            dimension_keys: Columns to group by alongside snapshot date.
            measures: List of dicts with keys: column, agg_function
                      (SUM/COUNT/AVG/MIN/MAX), alias.
            grain_description: Human-readable grain description.

        Returns:
            (sql: str, validation_results: List[ValidationResult])
        """
        q = '`' if db_type == 'mysql' else '"'
        event_name = fact_name.replace("fact_", "")
        sql = prepend_sql_banner(
            self.snapshot_template.render(
                fact_name=fact_name,
                event_name=event_name,
                grain_description=grain_description,
                source_table=source_table,
                snapshot_date_column=snapshot_date_column,
                snapshot_period=snapshot_period,
                dimension_keys=dimension_keys,
                measures=measures,
                q=q,
                db_type=db_type,
            ),
            generator="fact_snapshot",
            model_name=fact_name,
        )
        return sql, []

    def generate_from_raw(
        self,
        fact_name: str,
        source_tables: List[str],
        grain_columns: List[str],
        grain_description: str = "",
        measure_columns: List[str] = None,
        degenerate_dims: List[str] = None,
        dimension_mappings: List[Dict[str, str]] = None,
        source_name: str = "giaviet",
        schema: str = "public",
        join_columns: List[str] = None,
        join_conditions: List[Dict[str, str]] = None,
        event_date_column: str = "",
        incremental: bool = False,
        incremental_column: str = "",
        fact_type: str = "transaction",
        incremental_strategy: str = "append",
        measure_additivity: Optional[Dict[str, str]] = None,
        # periodic_snapshot-specific params
        snapshot_date_column: str = "",
        snapshot_period: str = "daily",
        dimension_keys: Optional[List[str]] = None,
        snapshot_measures: Optional[List[Dict[str, str]]] = None,
        source_ref_map: Optional[Dict[str, str]] = None,
        dimension_schema: Optional[str] = None,
        source_schema: Optional[str] = None,
        measure_source_map: Optional[Dict[str, str]] = None,
        measure_numeric_map: Optional[Dict[str, bool]] = None,
        fact_column_source_map: Optional[Dict[str, str]] = None,
        additional_column_source_map: Optional[Dict[str, str]] = None,
        additional_column_expr_map: Optional[Dict[str, str]] = None,
        db_type: str = "postgres",
        materialization: str = "table",
        # New fact type params
        is_factless: bool = False,
        is_late_arriving: bool = False,
        hash_diff: bool = False,
        is_aggregate: bool = False,
        aggregate_group_by: Optional[List[str]] = None,
        aggregate_functions: Optional[List[Dict[str, str]]] = None,
        milestone_dates: Optional[List[str]] = None,
        bridge_fks: Optional[List[Dict[str, str]]] = None,
        staging_from_source: bool = True,
        staging_latest_mode: str = "use_latest_models",
        staging_snapshot_pipeline: bool = True,
        # Kimchinam v7 FACT patterns
        # - join_fact (default): base+dimensions join pattern (legacy)
        # - union_event: multi-source -> event fact via UNION ALL, requires event_type per source
        fact_build_pattern: str = "join_fact",
        event_type_column: str = "event_type",
        event_type_map: Optional[Dict[str, str]] = None,
    ) -> tuple:
        """Backward-compatible API with extended fact_type support."""
        if fact_type == "periodic_snapshot":
            # Fallback: if UI didn't provide snapshot_measures, derive a basic SUM list from measure_columns.
            derived_snapshot_measures = snapshot_measures
            if not derived_snapshot_measures:
                derived_snapshot_measures = [
                    {"column": m, "agg_function": "sum", "alias": m}
                    for m in (measure_columns or [])
                ]
            return self.generate_snapshot(
                fact_name=fact_name,
                source_table=source_tables[0] if source_tables else "",
                snapshot_date_column=snapshot_date_column or event_date_column,
                snapshot_period=snapshot_period,
                dimension_keys=dimension_keys or grain_columns,
                measures=derived_snapshot_measures or [],
                grain_description=grain_description,
                db_type=db_type,
            )

        additivity_map = measure_additivity or {}
        _ADDITIVITY_LOOKUP = {
            "additive": Additivity.ADDITIVE,
            "semi_additive": Additivity.SEMI_ADDITIVE,
            "non_additive": Additivity.NON_ADDITIVE,
        }
        measures = [
            MeasureConfig(
                column=m,
                additivity=_ADDITIVITY_LOOKUP.get(
                    additivity_map.get(m, "additive"), Additivity.ADDITIVE
                ),
            )
            for m in (measure_columns or [])
        ]
        # RULES.md §5: Tuyệt đối KHÔNG dùng event_date cho incremental.
        # Chỉ fallback về _loaded_at ở legacy CDC mode (staging_snapshot_pipeline=False);
        # ở snapshot pipeline, staging dùng cdc_updated_at/updated_at chứ không có _loaded_at.
        inc_col = incremental_column or ("_loaded_at" if (incremental and not staging_snapshot_pipeline) else "")
        if inc_col == event_date_column and event_date_column:
            inc_col = "" if staging_snapshot_pipeline else "_loaded_at"

        ft = FactType.TRANSACTION
        if fact_type == "accumulating_snapshot":
            ft = FactType.ACCUMULATING_SNAPSHOT

        config = FactConfig(
            name=fact_name,
            grain_columns=grain_columns,
            grain_description=grain_description,
            source_tables=source_tables,
            fact_type=ft,
            measures=measures,
            degenerate_dims=degenerate_dims or [],
            dimension_lookups=dimension_mappings or [],
            source_name=source_name,
            schema=schema or "public",
            join_columns=join_columns or [],
            join_conditions=join_conditions or [],
            event_date_column=event_date_column or "",
            incremental=incremental,
            incremental_column=inc_col,
            incremental_strategy=incremental_strategy,
            incremental_lookback_days=7 if incremental else 0,
            is_factless=is_factless,
            is_late_arriving=is_late_arriving,
            is_aggregate=is_aggregate,
            aggregate_group_by=aggregate_group_by or [],
            aggregate_functions=aggregate_functions or [],
            milestone_dates=milestone_dates or [],
            bridge_fks=bridge_fks or [],
            staging_snapshot_pipeline=bool(staging_snapshot_pipeline),
        )
        # Template-level variable; not part of FactConfig dataclass contract.
        setattr(config, "hash_diff", hash_diff)
        setattr(config, "staging_from_source", staging_from_source)
        setattr(config, "staging_latest_mode", (staging_latest_mode or "use_latest_models"))
        setattr(config, "fact_build_pattern", (fact_build_pattern or "join_fact").strip().lower())
        setattr(config, "event_type_column", (event_type_column or "event_type").strip())
        setattr(config, "event_type_map", event_type_map or {})
        setattr(config, "source_ref_map", source_ref_map or {})
        if dimension_schema:
            setattr(config, "dimension_schema", dimension_schema)
        if source_schema:
            setattr(config, "source_schema", source_schema)
        setattr(config, "measure_source_map", measure_source_map or {})
        setattr(config, "measure_numeric_map", measure_numeric_map or {})
        setattr(config, "fact_column_source_map", fact_column_source_map or {})
        setattr(config, "additional_column_source_map", additional_column_source_map or {})
        setattr(config, "additional_column_expr_map", additional_column_expr_map or {})
        config.materialization = materialization
        return self.generate(config, db_type=db_type)
