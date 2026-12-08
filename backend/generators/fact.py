"""Standard dbt Fact (Transaction) generator with clean Dimension lookups."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.adapters.dialects import quote_ident
from backend.generators.sources_yml import upsert_model_yml
from backend.security import to_snake_case, validate_identifier
from backend.services.sql_analyzer import validate_sql


def normalize_fact_name(raw_name: str) -> str:
    clean = to_snake_case(raw_name)
    for prefix in ("fct_", "fact_"):
        while clean.startswith(prefix):
            clean = clean[len(prefix):]
    name = f"fct_{clean or 'events'}"
    return validate_identifier(name, "fact")


def build_fact_sql(
    *,
    name: str,
    staging_model: str,
    grain_column: str,
    measures: list[str],
    db_type: str,
    target_schema: str = "analytics_dw",
    event_date_column: str = "",
    event_date_source: str = "base",
    join_model: str = "",
    join_left_col: str = "",
    join_right_col: str = "",
    extra_columns: list[dict[str, str]] | None = None,
    dim_lookups: list[dict[str, str]] | None = None,
    where_clause: str = "",
) -> dict[str, Any]:
    """Generate a clean ~45-line standard dbt Transaction Fact SQL model."""
    fct_name = normalize_fact_name(name)
    validate_identifier(staging_model, "staging_model")
    validate_identifier(grain_column, "khóa định danh (Grain)")
    validate_identifier(target_schema, "target_schema")

    clean_measures = [validate_identifier(m, "cột số liệu") for m in measures if m]
    clean_measures = list(dict.fromkeys(clean_measures))
    if not clean_measures:
        raise ValueError("Bảng Fact cần chọn ít nhất 1 cột số liệu (Measure).")

    has_sec_join = bool(join_model and join_left_col and join_right_col)
    if has_sec_join:
        validate_identifier(join_model, "bảng staging phụ")
        validate_identifier(join_left_col, "cột nối bảng chính")
        validate_identifier(join_right_col, "cột nối bảng phụ")

    cte_blocks = [
        f"base as (\n    select * from {{{{ ref('{staging_model}') }}}}\n)"
    ]
    if has_sec_join:
        cte_blocks.append(f"sec as (\n    select * from {{{{ ref('{join_model}') }}}}\n)")

    select_lines = [f"        base.{quote_ident(grain_column, db_type)}"]
    join_clauses: list[str] = []
    if has_sec_join:
        join_clauses.append(
            f"    left join sec\n"
            f"        on base.{quote_ident(join_left_col, db_type)} = "
            f"sec.{quote_ident(join_right_col, db_type)}"
        )

    # Dimension lookups -> clean surrogate keys
    for idx, lk in enumerate(dim_lookups or [], start=1):
        dim_model = validate_identifier(str(lk.get("dim_model") or ""), "bảng Dimension")
        dim_key = validate_identifier(str(lk.get("dim_key") or ""), "khóa Dimension")
        dim_sk = validate_identifier(str(lk.get("dim_sk") or f"{dim_model[4:]}_sk"), "khóa SK")
        fact_fk = validate_identifier(str(lk.get("fact_fk") or ""), "khóa nối Fact")
        fk_src = "sec" if (has_sec_join and str(lk.get("fk_source") or "base") == "sec") else "base"

        alias = f"d{idx}"
        cte_blocks.append(f"{alias} as (\n    select * from {{{{ ref('{dim_model}') }}}}\n)")
        join_clauses.append(
            f"    left join {alias}\n"
            f"        on {fk_src}.{quote_ident(fact_fk, db_type)} = {alias}.{quote_ident(dim_key, db_type)}"
        )
        select_lines.append(f"        {alias}.{quote_ident(dim_sk, db_type)}")

    if event_date_column:
        validate_identifier(event_date_column, "cột ngày sự kiện")
        ed_src = "sec" if (has_sec_join and event_date_source == "sec") else "base"
        select_lines.append(f"        {ed_src}.{quote_ident(event_date_column, db_type)}")

    for col in clean_measures:
        if col != grain_column:
            select_lines.append(f"        base.{quote_ident(col, db_type)}")

    for extra in (extra_columns or []):
        alias = validate_identifier(str(extra.get("alias") or ""), "tên cột bổ sung")
        expr = str(extra.get("expression") or "").strip()
        if not expr or ";" in expr:
            raise ValueError(f"Biểu thức cho cột '{alias}' không hợp lệ.")
        select_lines.append(f"        {expr} as {quote_ident(alias, db_type)}")

    joins_sql = ("\n" + "\n".join(join_clauses)) if join_clauses else ""
    where_sql = ""
    clean_where = (where_clause or "").strip()
    if clean_where:
        if ";" in clean_where:
            raise ValueError("Điều kiện lọc WHERE không được chứa dấu chấm phẩy (;).")
        where_sql = f"\n    where {clean_where}"

    cte_blocks.append(
        "final as (\n"
        "    select\n"
        f"{',\n'.join(select_lines)}\n"
        f"    from base{joins_sql}{where_sql}\n"
        ")"
    )

    sql = (
        f"{{{{ config(\n"
        f"    materialized='table',\n"
        f"    schema='{target_schema}'\n"
        f") }}}}\n\n"
        f"with {',\n\n'.join(cte_blocks)}\n\n"
        f"select * from final\n"
    )

    check = validate_sql(sql, db_type)
    if not check["valid"]:
        raise ValueError(f"SQL Fact không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    return {
        "model_name": fct_name,
        "grain_column": grain_column,
        "sql": sql,
        "validation": check,
    }


def save_fact_model(
    *,
    project_dir: Path,
    model_name: str,
    grain_column: str,
    sql: str,
    description: str = "",
) -> dict[str, str]:
    validate_identifier(model_name, "fact")
    sql_path = project_dir / "models" / "marts" / f"{model_name}.sql"
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    sql_path.write_text(sql, encoding="utf-8")

    yml_path = upsert_model_yml(
        project_dir / "models" / "marts" / "_marts.yml",
        model_name=model_name,
        description=description or f"Bảng giao dịch / chỉ số {model_name}",
        columns=[{"name": grain_column, "tests": ["unique", "not_null"]}],
    )
    return {
        "model_name": model_name,
        "sql_path": f"models/marts/{model_name}.sql",
        "yml_path": f"models/marts/{yml_path.name}",
    }
