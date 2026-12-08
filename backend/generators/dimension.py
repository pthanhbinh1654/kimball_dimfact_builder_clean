"""Standard dbt Dimension (SCD1) and 1-click dim_date generators."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.adapters.dialects import get_dialect, quote_ident
from backend.generators.sources_yml import upsert_model_yml
from backend.security import to_snake_case, validate_identifier
from backend.services.sql_analyzer import validate_sql

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def normalize_dim_name(raw_name: str) -> str:
    clean = to_snake_case(raw_name)
    while clean.startswith("dim_"):
        clean = clean[4:]
    name = f"dim_{clean or 'entity'}"
    return validate_identifier(name, "dimension")


def build_dimension_sql(
    *,
    name: str,
    staging_model: str,
    business_key: str,
    attributes: list[str],
    db_type: str,
    target_schema: str = "analytics_dw",
    join_model: str = "",
    join_left_col: str = "",
    join_right_col: str = "",
    join_attributes: list[str] | None = None,
    include_unknown_row: bool = False,
) -> dict[str, Any]:
    """Generate a clean ~35-line standard dbt Dimension (SCD1) SQL model."""
    dim_name = normalize_dim_name(name)
    validate_identifier(staging_model, "staging_model")
    validate_identifier(business_key, "khóa nghiệp vụ")
    validate_identifier(target_schema, "target_schema")

    clean_attrs = [validate_identifier(a, "thuộc tính") for a in attributes if a and a != business_key]
    clean_attrs = list(dict.fromkeys(clean_attrs))
    sk_col = f"{dim_name[4:]}_sk"

    has_join = bool(join_model and join_left_col and join_right_col)
    clean_join_attrs: list[str] = []
    if has_join:
        validate_identifier(join_model, "bảng phụ")
        validate_identifier(join_left_col, "cột nối bảng chính")
        validate_identifier(join_right_col, "cột nối bảng phụ")
        clean_join_attrs = [
            validate_identifier(a, "thuộc tính bảng phụ")
            for a in (join_attributes or [])
            if a and a != business_key and a not in clean_attrs
        ]
        clean_join_attrs = list(dict.fromkeys(clean_join_attrs))

    q_bk = quote_ident(business_key, db_type)
    q_sk = quote_ident(sk_col, db_type)

    select_lines = [
        f"        {{{{ dbt_utils.generate_surrogate_key(['base.{business_key}']) }}}} as {q_sk}",
        f"        base.{q_bk}",
    ]
    for col in clean_attrs:
        select_lines.append(f"        base.{quote_ident(col, db_type)}")
    for col in clean_join_attrs:
        select_lines.append(f"        joined.{quote_ident(col, db_type)}")

    join_cte = ""
    join_clause = ""
    if has_join:
        join_cte = (
            f",\n\njoined as (\n"
            f"    select * from {{{{ ref('{join_model}') }}}}\n"
            f")"
        )
        join_clause = (
            f"\n    left join joined\n"
            f"        on base.{quote_ident(join_left_col, db_type)} = "
            f"joined.{quote_ident(join_right_col, db_type)}"
        )

    final_select = "select * from final"
    if include_unknown_row:
        unk_vals = ["'-1'", "null"] + ["null"] * (len(clean_attrs) + len(clean_join_attrs))
        unk_select = ", ".join(unk_vals)
        final_select = (
            f"select * from final\n"
            f"union all\n"
            f"select {unk_select}"
        )

    sql = (
        f"{{{{ config(\n"
        f"    materialized='table',\n"
        f"    schema='{target_schema}'\n"
        f") }}}}\n\n"
        f"with base as (\n"
        f"    select * from {{{{ ref('{staging_model}') }}}}\n"
        f"){join_cte},\n\n"
        f"final as (\n"
        f"    select\n"
        f"{',\n'.join(select_lines)}\n"
        f"    from base{join_clause}\n"
        f")\n\n"
        f"{final_select}\n"
    )

    check = validate_sql(sql, db_type)
    if not check["valid"]:
        raise ValueError(f"SQL Dimension không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    return {
        "model_name": dim_name,
        "surrogate_key": sk_col,
        "business_key": business_key,
        "sql": sql,
        "validation": check,
    }


def build_dim_date_sql(
    *,
    db_type: str,
    target_schema: str = "analytics_dw",
    start_date: str = "2023-01-01",
    end_date: str = "2026-12-31",
) -> dict[str, Any]:
    """Generate a clean cross-DB dim_date model (PostgreSQL or MySQL 8)."""
    validate_identifier(target_schema, "target_schema")
    if not _DATE_RE.match(start_date) or not _DATE_RE.match(end_date) or start_date > end_date:
        raise ValueError("Ngày bắt đầu / kết thúc không hợp lệ (định dạng YYYY-MM-DD).")

    spec = get_dialect(db_type)
    if spec.key == "mysql":
        sql = (
            f"{{{{ config(\n"
            f"    materialized='table',\n"
            f"    schema='{target_schema}'\n"
            f") }}}}\n\n"
            f"with digits as (\n"
            f"    select 0 as d union all select 1 union all select 2 union all select 3 union all select 4\n"
            f"    union all select 5 union all select 6 union all select 7 union all select 8 union all select 9\n"
            f"),\n\n"
            f"numbers as (\n"
            f"    select d0.d + d1.d * 10 + d2.d * 100 + d3.d * 1000 as n\n"
            f"    from digits d0\n"
            f"    cross join digits d1\n"
            f"    cross join digits d2\n"
            f"    cross join digits d3\n"
            f"),\n\n"
            f"date_spine as (\n"
            f"    select date_add('{start_date}', interval n day) as date_day\n"
            f"    from numbers\n"
            f"    where date_add('{start_date}', interval n day) <= '{end_date}'\n"
            f")\n\n"
            f"select\n"
            f"    cast(date_format(date_day, '%Y%m%d') as signed) as date_sk,\n"
            f"    date_day as full_date,\n"
            f"    year(date_day) as year_num,\n"
            f"    quarter(date_day) as quarter_num,\n"
            f"    month(date_day) as month_num,\n"
            f"    day(date_day) as day_num,\n"
            f"    dayofweek(date_day) as day_of_week,\n"
            f"    case when dayofweek(date_day) in (1, 7) then 1 else 0 end as is_weekend\n"
            f"from date_spine\n"
            f"order by date_day\n"
        )
    else:
        sql = (
            f"{{{{ config(\n"
            f"    materialized='table',\n"
            f"    schema='{target_schema}'\n"
            f") }}}}\n\n"
            f"with date_spine as (\n"
            f"    select generate_series(\n"
            f"        date '{start_date}',\n"
            f"        date '{end_date}',\n"
            f"        interval '1 day'\n"
            f"    )::date as date_day\n"
            f")\n\n"
            f"select\n"
            f"    cast(to_char(date_day, 'YYYYMMDD') as integer) as date_sk,\n"
            f"    date_day as full_date,\n"
            f"    extract(year from date_day)::integer as year_num,\n"
            f"    extract(quarter from date_day)::integer as quarter_num,\n"
            f"    extract(month from date_day)::integer as month_num,\n"
            f"    extract(day from date_day)::integer as day_num,\n"
            f"    extract(isodow from date_day)::integer as day_of_week,\n"
            f"    (extract(isodow from date_day) in (6, 7)) as is_weekend\n"
            f"from date_spine\n"
            f"order by date_day\n"
        )

    check = validate_sql(sql, db_type)
    if not check["valid"]:
        raise ValueError(f"SQL dim_date không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    return {
        "model_name": "dim_date",
        "surrogate_key": "date_sk",
        "business_key": "full_date",
        "sql": sql,
        "validation": check,
    }


def save_dimension_model(
    *,
    project_dir: Path,
    model_name: str,
    surrogate_key: str,
    business_key: str,
    sql: str,
    description: str = "",
) -> dict[str, str]:
    validate_identifier(model_name, "dimension")
    sql_path = project_dir / "models" / "marts" / f"{model_name}.sql"
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    sql_path.write_text(sql, encoding="utf-8")

    yml_cols = [{"name": surrogate_key, "tests": ["unique", "not_null"]}]
    if business_key and business_key != surrogate_key:
        yml_cols.append({"name": business_key, "tests": ["unique", "not_null"]})

    yml_path = upsert_model_yml(
        project_dir / "models" / "marts" / "_marts.yml",
        model_name=model_name,
        description=description or f"Bảng danh mục {model_name}",
        columns=yml_cols,
    )
    return {
        "model_name": model_name,
        "sql_path": f"models/marts/{model_name}.sql",
        "yml_path": f"models/marts/{yml_path.name}",
    }
