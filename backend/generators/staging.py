"""Standard dbt Staging generator with Dedup, Soft Delete, and Composite PK support."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.adapters.dialects import quote_ident
from backend.generators.sources_yml import upsert_model_yml, upsert_source_tables
from backend.security import to_snake_case, validate_identifier
from backend.services.sql_analyzer import validate_sql


def default_staging_name(source_name: str, table_name: str) -> str:
    return f"stg_{to_snake_case(source_name)}__{to_snake_case(table_name)}"


def build_staging_sql(
    *,
    source_name: str,
    table_name: str,
    columns: list[dict[str, Any]],
    db_type: str,
    staging_schema: str = "analytics_stg",
    materialized: str = "view",
    where_clause: str = "",
    normalize_snake_case: bool = True,
    dedup_keys: list[str] | None = None,
    dedup_order_by: str | list[str] = "",
    soft_delete_column: str = "",
    filter_deleted: bool = False,
) -> dict[str, Any]:
    """Render clean dbt Labs standard staging SQL with optional Dedup & Soft-Delete handling."""
    validate_identifier(source_name, "source_name")
    validate_identifier(table_name, "table_name")
    validate_identifier(staging_schema, "staging_schema")
    mat = "table" if str(materialized).lower() == "table" else "view"

    selected_cols = [c for c in columns if c.get("include", True)]
    if not selected_cols:
        raise ValueError(f"Bảng '{table_name}' cần chọn ít nhất 1 cột.")

    projections: list[str] = []
    out_names: list[str] = []
    raw_to_out: dict[str, str] = {}
    seen_out: set[str] = set()

    for col in selected_cols:
        raw_name = str(col.get("name") or "").strip()
        if not raw_name:
            continue
        target_name = str(col.get("alias") or "").strip()
        if not target_name:
            target_name = to_snake_case(raw_name) if normalize_snake_case else raw_name
        validate_identifier(target_name, "cột đích")
        if target_name in seen_out:
            raise ValueError(f"Tên cột đích '{target_name}' bị trùng trong bảng '{table_name}'.")
        seen_out.add(target_name)
        out_names.append(target_name)
        raw_to_out[raw_name.lower()] = target_name
        raw_to_out[target_name.lower()] = target_name

        expr = quote_ident(raw_name, db_type)
        cast_type = str(col.get("cast_type") or "").strip()
        if cast_type:
            _validate_cast_type(cast_type)
            expr = f"cast({expr} as {cast_type})"

        q_target = quote_ident(target_name, db_type)
        projections.append(f"        {q_target}" if expr == q_target else f"        {expr} as {q_target}")

    # Soft-delete normalization -> standardized boolean `is_deleted`
    soft_col_out = ""
    if soft_delete_column:
        soft_col_out = raw_to_out.get(soft_delete_column.lower(), "")
        if not soft_col_out:
            raise ValueError(f"Cột xóa mềm '{soft_delete_column}' không nằm trong danh sách cột của '{table_name}'.")
        if "is_deleted" not in seen_out:
            q_raw_sd = quote_ident(
                next((c["name"] for c in selected_cols if raw_to_out.get(c["name"].lower()) == soft_col_out), soft_delete_column),
                db_type,
            )
            q_is_del = quote_ident("is_deleted", db_type)
            projections.append(f"        case when {q_raw_sd} is not null then true else false end as {q_is_del}")
            out_names.append("is_deleted")
            seen_out.add("is_deleted")

    select_block = ",\n".join(projections)
    where_sql = ""
    clean_where = (where_clause or "").strip()
    if clean_where:
        if ";" in clean_where:
            raise ValueError("Điều kiện lọc WHERE không được chứa dấu chấm phẩy (;).")
        where_sql = f"\n    where {clean_where}"

    ctes = [
        f"source as (\n    select * from {{{{ source('{source_name}', '{table_name}') }}}}\n)",
        f"renamed as (\n    select\n{select_block}\n    from source{where_sql}\n)",
    ]
    current_cte = "renamed"

    # Optional deduplication (keep latest row per dedup key(s))
    clean_dedup_keys = [
        raw_to_out.get(k.lower(), to_snake_case(k) if normalize_snake_case else k)
        for k in (dedup_keys or [])
        if str(k).strip()
    ]
    clean_dedup_keys = [validate_identifier(k, "khóa loại trùng") for k in dict.fromkeys(clean_dedup_keys)]
    if clean_dedup_keys:
        part_expr = ", ".join(quote_ident(k, db_type) for k in clean_dedup_keys)
        raw_ord_list = (
            dedup_order_by
            if isinstance(dedup_order_by, list)
            else [x.strip() for x in str(dedup_order_by or "").split(",") if x.strip()]
        )
        ord_cols: list[str] = []
        for oc in raw_ord_list:
            resolved = raw_to_out.get(oc.lower(), to_snake_case(oc) if normalize_snake_case else oc)
            ord_cols.append(validate_identifier(resolved, "cột sắp xếp mới nhất"))
        if ord_cols:
            order_expr = ", ".join(f"{quote_ident(c, db_type)} desc" for c in dict.fromkeys(ord_cols))
        else:
            order_expr = f"{part_expr} desc"
        cols_list = ",\n        ".join(quote_ident(c, db_type) for c in out_names)
        ctes.append(
            f"deduped as (\n"
            f"    select\n"
            f"        *,\n"
            f"        row_number() over (\n"
            f"            partition by {part_expr}\n"
            f"            order by {order_expr}\n"
            f"        ) as _dedup_rn\n"
            f"    from {current_cte}\n"
            f")"
        )
        filter_conds = ["_dedup_rn = 1"]
        if filter_deleted and "is_deleted" in seen_out:
            filter_conds.append(f"{quote_ident('is_deleted', db_type)} = false")
        ctes.append(
            f"final as (\n"
            f"    select\n"
            f"        {cols_list}\n"
            f"    from deduped\n"
            f"    where {' and '.join(filter_conds)}\n"
            f")"
        )
        current_cte = "final"
    elif filter_deleted and "is_deleted" in seen_out:
        cols_list = ",\n        ".join(quote_ident(c, db_type) for c in out_names)
        ctes.append(
            f"final as (\n"
            f"    select\n"
            f"        {cols_list}\n"
            f"    from {current_cte}\n"
            f"    where {quote_ident('is_deleted', db_type)} = false\n"
            f")"
        )
        current_cte = "final"

    sql = (
        f"{{{{ config(\n"
        f"    materialized='{mat}',\n"
        f"    schema='{staging_schema}'\n"
        f") }}}}\n\n"
        f"with {',\n\n'.join(ctes)}\n\n"
        f"select * from {current_cte}\n"
    )

    check = validate_sql(sql, db_type)
    if not check["valid"]:
        raise ValueError(f"SQL Staging không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    return {
        "model_name": default_staging_name(source_name, table_name),
        "sql": sql,
        "output_columns": out_names,
        "validation": check,
    }


def save_staging_model(
    *,
    project_dir: Path,
    source_name: str,
    source_schema: str,
    table_name: str,
    model_name: str,
    sql: str,
    pk_column: str = "",
    pk_columns: list[str] | None = None,
    not_null_columns: list[str] | None = None,
) -> dict[str, str]:
    validate_identifier(model_name, "model_name")
    upsert_source_tables(project_dir, source_name, source_schema, [table_name])

    sql_path = project_dir / "models" / "staging" / f"{model_name}.sql"
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    sql_path.write_text(sql, encoding="utf-8")

    pks = [validate_identifier(c, "khóa chính") for c in (pk_columns or ([pk_column] if pk_column else [])) if c]
    pks = list(dict.fromkeys(pks))

    col_tests: dict[str, list[str]] = {}
    combo_unique: list[str] = []
    if len(pks) == 1:
        col_tests[pks[0]] = ["unique", "not_null"]
    elif len(pks) >= 2:
        combo_unique = pks
        for c in pks:
            col_tests[c] = ["not_null"]

    for col in (not_null_columns or []):
        c = validate_identifier(col, "cột not_null")
        col_tests.setdefault(c, [])
        if "not_null" not in col_tests[c]:
            col_tests[c].append("not_null")

    yml_cols = [{"name": k, "tests": v} for k, v in col_tests.items()]
    yml_path = upsert_model_yml(
        project_dir / "models" / "staging" / "_stg.yml",
        model_name=model_name,
        description=f"Làm sạch từ bảng nguồn {source_schema}.{table_name}",
        columns=yml_cols,
        composite_unique_columns=combo_unique,
    )
    return {
        "model_name": model_name,
        "sql_path": f"models/staging/{model_name}.sql",
        "yml_path": f"models/staging/{yml_path.name}",
    }


def _validate_cast_type(cast_type: str) -> None:
    allowed = {
        "varchar", "text", "integer", "int", "bigint", "numeric",
        "decimal", "double precision", "float", "boolean", "date", "timestamp",
    }
    low = cast_type.lower().strip()
    if low not in allowed and not (low.startswith(("varchar(", "decimal(", "numeric(")) and low.endswith(")")):
        raise ValueError(f"Kiểu ép dữ liệu '{cast_type}' chưa được hỗ trợ.")
