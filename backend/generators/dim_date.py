"""Cross-DB calendar dimension (`dim_date`) SQL generator (PostgreSQL & MySQL 8)."""

from __future__ import annotations

import re
from typing import Any

from backend.adapters.dialects import get_dialect
from backend.security import validate_identifier
from backend.services.sql_analyzer import validate_sql

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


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
        "business_keys": ["full_date"],
        "include_unknown_row": False,
        "sql": sql,
        "validation": check,
    }
