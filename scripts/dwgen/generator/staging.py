#!/usr/bin/env python3
"""
DWGen - Staging Generator
==========================
Sinh staging SQL sử dụng Jinja2 template.
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional, Set
import re

from jinja2 import Environment, FileSystemLoader

from dwgen.models import ColumnMeta, TableMeta
from dwgen.paths import get_templates_dir, prepend_sql_banner


def _raw_table_name(table: str) -> str:
    """Chuẩn hóa tên bảng: bỏ prefix 'stg_' nếu có (tránh stg_stg_xxx)."""
    return table[4:] if table.startswith("stg_") else table

# Data type classifications
DATE_TYPES = {'timestamp', 'date', 'datetime', 'timestamp without time zone',
              'timestamp with time zone', 'timestamptz'}
TEXT_TYPES = {'varchar', 'character varying', 'text', 'char', 'character',
             'nvarchar', 'nchar', 'ntext', 'clob', 'string'}
JSON_TYPES = {'jsonb', 'json'}  # trim() không hỗ trợ jsonb → cast text trước
# Cột Airbyte thường là jsonb (dù có thể khai báo text) - tránh trim(jsonb) lỗi
AIRBYTE_JSON_COLUMNS = frozenset({'_airbyte_meta', '_airbyte_raw_id'})
NUMERIC_TYPES = {'integer', 'int', 'smallint', 'bigint', 'tinyint',
                 'numeric', 'decimal', 'float', 'double', 'real',
                 'double precision', 'int4', 'int8', 'float4', 'float8', 'number'}

# Cột hệ thống nên loại hẳn khỏi staging (metadata thuần) – KHÔNG dùng cho DIM/FACT.
# Các cột CDC (_ab_cdc_*) được xử lý riêng:
#   - `_ab_cdc_log_file`, `_ab_cdc_log_pos`, `_ab_cdc_cursor` → coi là metadata → cũng loại khi user chọn "Loại bỏ cột hệ thống tự động"
#   - `_ab_cdc_deleted_at`, `_ab_cdc_updated_at` → vẫn giữ lại để phục vụ soft delete / audit.
SYSTEM_COLUMN_PATTERNS = frozenset({
    '_airbyte_raw_id',
    '_airbyte_extracted_at',
    '_airbyte_meta',
    '_airbyte_generation_id',
    '_ab_cdc_log_file',
    '_ab_cdc_log_pos',
    '_ab_cdc_cursor',
})


def _quote_ident_for(db_type: str):
    """Return a quote_ident function appropriate for *db_type*."""
    if db_type == "mysql":
        return lambda s: f'`{s}`'
    return lambda s: f'"{s}"'


# ============================================================================
# Business Rules Engine
# ============================================================================

def _process_business_rules(rules: List[Dict[str, Any]], q: str) -> Dict[str, Any]:
    """
    Pre-process business rules thành các cấu trúc sẵn sàng cho Jinja2 template.

    Các loại rule:
        date_swap        — Swap 2 cột ngày nếu col_a > col_b
        range_check      — Cột [op] giá_trị  → đánh dấu is_invalid khi điều kiện đúng
        cross_column_check — col_a [op] col_b → đánh dấu is_invalid
        value_map        — Ánh xạ giá trị cột qua dict (CASE WHEN)
        custom_expr      — Thêm cột mới bằng biểu thức SQL tuỳ ý
    """
    # col_name → (sql_expression, description)  — thay thế cách render mặc định
    biz_col_overrides: Dict[str, tuple] = {}
    # list of {output_col, expression, description} — cột mới thêm sau danh sách cột gốc
    biz_extra_cols: List[Dict[str, str]] = []
    # list of {sql_condition, description} — điều kiện tạo is_invalid
    biz_flag_conditions: List[Dict[str, str]] = []

    for rule in (rules or []):
        rtype = rule.get("type", "")
        desc = rule.get("description", "") or rtype

        # ── date_swap ──────────────────────────────────────────────────────
        if rtype == "date_swap":
            col_a = rule.get("col_a", "")
            col_b = rule.get("col_b", "")
            if col_a and col_b:
                qa = f"{q}{col_a}{q}"
                qb = f"{q}{col_b}{q}"
                swap_desc = desc or f"Swap {col_a} ↔ {col_b} nếu {col_a} > {col_b}"
                # col_a lấy giá trị nhỏ hơn (start), col_b lấy giá trị lớn hơn (end)
                biz_col_overrides[col_a] = (
                    f"CASE WHEN {qa} IS NOT NULL AND {qb} IS NOT NULL "
                    f"AND {qa} > {qb} THEN {qb} ELSE {qa} END",
                    swap_desc,
                )
                biz_col_overrides[col_b] = (
                    f"CASE WHEN {qa} IS NOT NULL AND {qb} IS NOT NULL "
                    f"AND {qa} > {qb} THEN {qa} ELSE {qb} END",
                    swap_desc,
                )

        # ── value_map ──────────────────────────────────────────────────────
        elif rtype == "value_map":
            col = rule.get("column", "")
            out_col = rule.get("output_column") or col
            mapping: Dict[str, str] = rule.get("mapping", {})
            default_val = rule.get("default", "NULL")
            out_type = rule.get("output_type", "")

            if col and mapping:
                when_clauses = "\n            ".join(
                    f"WHEN {q}{col}{q} = '{k}' THEN {v}"
                    for k, v in mapping.items()
                )
                expr = (
                    f"CASE\n"
                    f"            {when_clauses}\n"
                    f"            ELSE {default_val}\n"
                    f"        END"
                )
                if out_type:
                    expr = f"CAST({expr} AS {out_type})"
                map_desc = desc or f"Value map {col}" + (f" → {out_col}" if out_col != col else "")
                if out_col == col:
                    biz_col_overrides[col] = (expr, map_desc)
                else:
                    biz_extra_cols.append({
                        "output_col": out_col,
                        "expression": expr,
                        "description": map_desc,
                    })

        # ── range_check ───────────────────────────────────────────────────
        elif rtype == "range_check":
            col = rule.get("column", "")
            op = rule.get("operator", "<=")  # operator khiến record INVALID
            val = rule.get("value", "0")
            if col and op:
                # Wrap value in quotes if not numeric/NULL/expression
                val_sql = val if _is_sql_literal(val) else f"'{val}'"
                biz_flag_conditions.append({
                    "sql_condition": f"{q}{col}{q} {op} {val_sql}",
                    "description": desc or f"{col} {op} {val}",
                })

        # ── cross_column_check ────────────────────────────────────────────
        elif rtype == "cross_column_check":
            col_a = rule.get("col_a", "")
            op = rule.get("operator", "<")  # operator khiến record INVALID
            col_b = rule.get("col_b", "")
            if col_a and col_b and op:
                biz_flag_conditions.append({
                    "sql_condition": f"{q}{col_a}{q} {op} {q}{col_b}{q}",
                    "description": desc or f"{col_a} {op} {col_b}",
                })

        # ── custom_expr ───────────────────────────────────────────────────
        elif rtype == "custom_expr":
            out_col = rule.get("output_column", "")
            expr = rule.get("expression", "")
            if out_col and expr:
                biz_extra_cols.append({
                    "output_col": out_col,
                    "expression": expr,
                    "description": desc or f"Custom: {out_col}",
                })

    return {
        "biz_col_overrides": biz_col_overrides,
        "biz_extra_cols": biz_extra_cols,
        "biz_flag_conditions": biz_flag_conditions,
    }


def _is_sql_literal(val: str) -> bool:
    """Trả về True nếu val là số, NULL, hoặc biểu thức SQL không cần quote."""
    if not val:
        return True
    if val.upper() in ("NULL", "TRUE", "FALSE"):
        return True
    try:
        float(val)
        return True
    except ValueError:
        return False


class StagingGenerator:
    """Sinh staging SQL từ Jinja2 template (V3: dual view history + latest)."""

    def __init__(self):
        self.env = Environment(
            loader=FileSystemLoader(str(get_templates_dir())),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.env.filters["quote_ident"] = _quote_ident_for("postgres")
        # Single template: full first run, incremental by CDC cursor on next runs.
        self.template_latest = self.env.get_template("staging_latest.sql.j2")
        # Keep old template for backward compat if needed
        self.template = self.env.get_template("staging.sql.j2")

    def generate(
        self,
        table: TableMeta,
        source_name: str = "raw",
        exclude_columns: Optional[Set[str]] = None,
        rename_map: Optional[Dict[str, str]] = None,
        exclude_system_cols: bool = False,
        cdc_soft_delete: bool = True,
        db_type: str = "postgres",
        fk_columns: Optional[List[Dict[str, str]]] = None,
        materialization: str = "view",
        business_rules: Optional[List[Dict[str, Any]]] = None,
        grain_columns: Optional[List[str]] = None,
        regexp_clean_columns: Optional[List[str]] = None,
        latest_dedup_strategy: str = "row_number",
        staging_watermark_model: str = "",
        staging_ingestion_dedup: bool = True,
        staging_row_semantics: str = "current_state",
        pipeline_state_name: Optional[str] = None,
    ) -> Dict[str, str]:
        """Sinh SQL staging cho 1 bảng.

        Returns:
            dict với 1 key chính:
                sql_latest — mặc định snapshot CDC (current_state); event_buffer = log stream (SCD2/fact event).
        """
        self.env.filters["quote_ident"] = _quote_ident_for(db_type)
        q = '`' if db_type == 'mysql' else '"'

        raw_table = _raw_table_name(table.name)

        effective_exclude: set = set(exclude_columns) if exclude_columns else set()
        if exclude_system_cols:
            col_names = {c.name for c in table.columns}
            effective_exclude |= (SYSTEM_COLUMN_PATTERNS & col_names)

        # CDC soft delete: chỉ bật khi user cho phép + bảng có cột CDC delete hợp lệ
        col_names = {c.name for c in table.columns}
        deleted_candidates = {"_ab_cdc_deleted_at", "cdc_deleted_at"}
        has_cdc_deleted = bool(cdc_soft_delete and (col_names & deleted_candidates))

        fk_column_names = set()
        fk_refs: Dict[str, str] = {}
        for fk in (fk_columns or []):
            col = fk.get("column", "")
            if col:
                fk_column_names.add(col)
                ref_table = fk.get("referenced_table") or ""
                ref_col = fk.get("referenced_column") or ""
                if ref_table and ref_col:
                    fk_refs[col] = f'{ref_table}.{ref_col}'
                else:
                    fk_refs[col] = ""

        # Process business rules
        biz = _process_business_rules(business_rules or [], q)

        # CDC order (metadata cho dim/fact): ưu tiên log_file/log_pos; không dùng _ab_cdc_cursor cho dedup ingestion.
        # Staging_latest: CDC dedup (ROW_NUMBER) + UNION ALL snapshot; không loại snapshot chỉ vì có CDC trong batch.
        #
        # Note: dù UI có thể exclude các cột metadata CDC khỏi output, ta vẫn cần chúng để ORDER BY / dedup.
        protected_cdc_for_order = {
            "_ab_cdc_log_file",
            "_ab_cdc_log_pos",
            "_ab_cdc_cursor",
            "_ab_cdc_updated_at",
            "_ab_cdc_deleted_at",
        }
        # Keep CDC columns for BOTH history aliases and latest dedup,
        # even when "exclude system columns" is enabled.
        effective_exclude -= protected_cdc_for_order
        col_names_visible = col_names - (effective_exclude - protected_cdc_for_order)
        _cdc_priority = [
            "_ab_cdc_cursor",
            "_ab_cdc_log_file",
            "_ab_cdc_log_pos",
            "_ab_cdc_lsn",
            "_ab_cdc_updated_at",
            "modifiedDate",
            "modified_date",
            "updated_at",
            "updateDate",
        ]
        cdc_order_columns = [c for c in _cdc_priority if c in col_names_visible]

        # Ingestion time: dùng từ raw nếu có, không tự tạo current_timestamp
        loaded_at_from_raw = "_airbyte_emitted_at" if "_airbyte_emitted_at" in col_names else None

        # Dedup keys:
        # 1) explicit grain from config
        # 2) PK metadata
        # 3) smart fallback when raw CDC tables don't declare PK in warehouse:
        #    prefer table-specific business id and avoid generic ids (userId/groupId/companyId)
        dedup_grain = list(grain_columns or [])
        if not dedup_grain:
            dedup_grain = list(table.pk_columns or [])
        if not dedup_grain:
            table_tokens = [t.lower() for t in re.split(r"[_\W]+", raw_table) if t]
            ignore_tokens = {"stg", "raw", "src", "ext", "ctdt"}
            table_tokens = [t for t in table_tokens if t not in ignore_tokens and len(t) >= 3]
            generic_id_cols = {"userid", "groupid", "companyid", "classpk", "classid", "tenantid"}

            id_candidates: list[tuple[int, str]] = []
            for c in table.columns:
                col = (c.name or "").strip()
                if not col or col.startswith("_"):
                    continue
                col_l = col.lower()
                if not (col_l.endswith("id") or col_l.endswith("_id")):
                    continue

                score = 0
                if col_l in generic_id_cols:
                    score -= 3
                for tok in table_tokens:
                    if col_l == f"{tok}id" or col_l == f"{tok}_id":
                        score += 5
                    elif tok in col_l:
                        score += 2
                score += min(len(col_l), 30) // 10
                id_candidates.append((score, col))

            id_candidates.sort(key=lambda x: x[0], reverse=True)
            if id_candidates and id_candidates[0][0] > 0:
                dedup_grain = [id_candidates[0][1]]

        staging_row_semantics = (staging_row_semantics or "current_state").strip().lower()
        if staging_row_semantics not in ("event_buffer", "current_state"):
            staging_row_semantics = "current_state"
        pipeline_state_name = (pipeline_state_name or "").strip() or table.name

        _rename = rename_map or {}
        staging_unique_key: List[str]
        if staging_row_semantics == "current_state":
            uk_cs: List[str] = []
            for g in dedup_grain:
                if g in SYSTEM_COLUMN_PATTERNS:
                    continue
                out = _rename.get(g, g)
                if out and out not in uk_cs:
                    uk_cs.append(out)
            if not uk_cs:
                for pk in table.pk_columns or []:
                    if pk in SYSTEM_COLUMN_PATTERNS:
                        continue
                    out = _rename.get(pk, pk)
                    if out:
                        uk_cs = [out]
                        break
            if uk_cs:
                staging_unique_key = uk_cs
            else:
                staging_row_semantics = "event_buffer"

        if staging_row_semantics == "event_buffer":
            # delete+insert: CDC event (+ BK/PK trên snapshot) unique theo log + grain khi cần.
            staging_unique_key = ["cdc_log_file", "cdc_log_pos"]
            _uk_seen = set(staging_unique_key)
            for pk in table.pk_columns or []:
                if pk in SYSTEM_COLUMN_PATTERNS:
                    continue
                out = _rename.get(pk, pk)
                if out and out not in _uk_seen:
                    staging_unique_key.append(out)
                    _uk_seen.add(out)
            if len(staging_unique_key) == 2:
                for g in dedup_grain:
                    if g in SYSTEM_COLUMN_PATTERNS:
                        continue
                    out = _rename.get(g, g)
                    if out and out not in _uk_seen:
                        staging_unique_key.append(out)
                        _uk_seen.add(out)
                        break

        # Shared render context
        ctx = dict(
            table_name=table.name,
            raw_table_name=raw_table,
            source_name=source_name,
            columns=table.columns,
            pk_columns=table.pk_columns,
            date_types=DATE_TYPES,
            text_types=TEXT_TYPES,
            json_types=JSON_TYPES,
            numeric_types=NUMERIC_TYPES,
            exclude_columns=effective_exclude,
            rename_map=rename_map or {},
            fk_column_names=fk_column_names,
            fk_refs=fk_refs,
            q=q,
            db_type=db_type,
            materialization=materialization,
            biz_col_overrides=biz["biz_col_overrides"],
            biz_extra_cols=biz["biz_extra_cols"],
            biz_flag_conditions=biz["biz_flag_conditions"],
            regexp_clean_columns=regexp_clean_columns or [],
            cdc_order_columns=cdc_order_columns,
            loaded_at_from_raw=loaded_at_from_raw,
            staging_watermark_model=(staging_watermark_model or "").strip(),
            staging_ingestion_dedup=staging_ingestion_dedup,
            staging_unique_key=staging_unique_key,
            staging_row_semantics=staging_row_semantics,
            pipeline_state_name=pipeline_state_name,
        )

        has_cdc_cursor = "_ab_cdc_cursor" in col_names
        # Staging buffer — full CDC events + snapshot + event_type; incremental unique_key gồm log + BK/PK khi cần
        sql_latest = prepend_sql_banner(
            self.template_latest.render(
                **ctx,
                has_cdc_deleted=has_cdc_deleted,
                has_cdc_cursor=has_cdc_cursor,
                grain_columns=dedup_grain,
                latest_dedup_strategy=latest_dedup_strategy,
            ),
            generator="staging_latest",
            model_name=table.name,
        )

        return {
            "sql_latest": sql_latest,
        }

    def generate_from_raw(
        self,
        table_name: str,
        columns: List[tuple],  # [(name, data_type), ...]
        pk_columns: List[str] = None,
        source_name: str = "raw",
        exclude_columns: Optional[Set[str]] = None,
        rename_map: Optional[Dict[str, str]] = None,
        exclude_system_cols: bool = False,
        cdc_soft_delete: bool = True,
        db_type: str = "postgres",
        fk_columns: Optional[List[Dict[str, str]]] = None,
        materialization: str = "view",
        business_rules: Optional[List[Dict[str, Any]]] = None,
        grain_columns: Optional[List[str]] = None,
        regexp_clean_columns: Optional[List[str]] = None,
        latest_dedup_strategy: str = "row_number",
        staging_watermark_model: str = "",
        staging_ingestion_dedup: bool = True,
        staging_row_semantics: str = "current_state",
        pipeline_state_name: Optional[str] = None,
    ) -> Dict[str, str]:
        """Sinh SQL từ dữ liệu thô. Trả về dict(sql_latest)."""
        # Never treat Airbyte/Fivetran internal columns as business PKs.
        # Some pipelines may not materialize these system columns in the warehouse,
        # but the template would still reference them (is_invalid_pk / where pk is not null).
        _pk_in = list(pk_columns or [])
        pk_columns = [c for c in _pk_in if c not in SYSTEM_COLUMN_PATTERNS]

        col_metas = []
        for name, dtype in columns:
            dt = (dtype or "").lower()
            dt_base = dt.split('(')[0].strip()
            if name in AIRBYTE_JSON_COLUMNS:
                dt_base = "jsonb"
            col_metas.append(ColumnMeta(name=name, data_type=dt_base or "varchar", is_pk=(name in (pk_columns or []))))
        table = TableMeta(
            name=table_name,
            columns=col_metas,
            pk_columns=pk_columns or [],
        )
        return self.generate(
            table, source_name,
            exclude_columns=exclude_columns,
            rename_map=rename_map,
            exclude_system_cols=exclude_system_cols,
            cdc_soft_delete=cdc_soft_delete,
            db_type=db_type,
            fk_columns=fk_columns,
            materialization=materialization,
            business_rules=business_rules,
            grain_columns=grain_columns,
            regexp_clean_columns=regexp_clean_columns,
            latest_dedup_strategy=latest_dedup_strategy,
            staging_watermark_model=staging_watermark_model,
            staging_ingestion_dedup=staging_ingestion_dedup,
            staging_row_semantics=staging_row_semantics,
            pipeline_state_name=pipeline_state_name,
        )
