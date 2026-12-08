"""Standard dbt Staging generator (1-to-1 clean view/table + bulk generation)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.adapters.dialects import quote_ident
from backend.generators.sources_yml import upsert_model_yml, upsert_source_tables
from backend.security import to_snake_case, validate_identifier
from backend.services.sql_analyzer import validate_sql


def default_staging_name(source_name: str, table_name: str) -> str:
    s = to_snake_case(source_name)
    t = to_snake_case(table_name)
    return f"stg_{s}__{t}"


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
) -> dict[str, Any]:
    """Render a clean ~25-line dbt Labs standard staging SQL model and validate with SQLGlot."""
    validate_identifier(source_name, "source_name")
    validate_identifier(table_name, "table_name")
    validate_identifier(staging_schema, "staging_schema")
    mat = "table" if str(materialized).lower() == "table" else "view"

    selected_cols = [c for c in columns if c.get("include", True)]
    if not selected_cols:
        raise ValueError(f"Bảng '{table_name}' cần chọn ít nhất 1 cột.")

    projections: list[str] = []
    out_names: list[str] = []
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

        expr = quote_ident(raw_name, db_type)
        cast_type = str(col.get("cast_type") or "").strip()
        if cast_type:
            _validate_cast_type(cast_type)
            expr = f"cast({expr} as {cast_type})"

        q_target = quote_ident(target_name, db_type)
        if expr == q_target:
            projections.append(f"        {q_target}")
        else:
            projections.append(f"        {expr} as {q_target}")

    select_block = ",\n".join(projections)
    where_sql = ""
    clean_where = (where_clause or "").strip()
    if clean_where:
        if ";" in clean_where:
            raise ValueError("Điều kiện lọc WHERE không được chứa dấu chấm phẩy (;).")
        where_sql = f"\n    where {clean_where}"

    sql = (
        f"{{{{ config(\n"
        f"    materialized='{mat}',\n"
        f"    schema='{staging_schema}'\n"
        f") }}}}\n\n"
        f"with source as (\n"
        f"    select * from {{{{ source('{source_name}', '{table_name}') }}}}\n"
        f"),\n\n"
        f"renamed as (\n"
        f"    select\n"
        f"{select_block}\n"
        f"    from source{where_sql}\n"
        f")\n\n"
        f"select * from renamed\n"
    )

    check = validate_sql(sql, db_type)
    if not check["valid"]:
        raise ValueError(f"SQL Staging không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    model_name = default_staging_name(source_name, table_name)
    return {
        "model_name": model_name,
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
    not_null_columns: list[str] | None = None,
) -> dict[str, str]:
    validate_identifier(model_name, "model_name")
    upsert_source_tables(project_dir, source_name, source_schema, [table_name])

    sql_path = project_dir / "models" / "staging" / f"{model_name}.sql"
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    sql_path.write_text(sql, encoding="utf-8")

    col_tests: dict[str, list[str]] = {}
    if pk_column:
        pk_clean = validate_identifier(pk_column, "khóa chính")
        col_tests[pk_clean] = ["unique", "not_null"]
    for col in (not_null_columns or []):
        c = validate_identifier(col, "cột not_null")
        col_tests.setdefault(c, [])
        if "not_null" not in col_tests[c]:
            col_tests[c].append("not_null")

    yml_cols = [{"name": k, "tests": v} for k, v in col_tests.items()]
    yml_path = upsert_model_yml(
        project_dir / "models" / "staging" / "_stg.yml",
        model_name=model_name,
        description=f"Làm sạch 1-1 từ bảng nguồn {source_schema}.{table_name}",
        columns=yml_cols,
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
