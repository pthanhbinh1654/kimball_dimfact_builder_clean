"""Standard dbt Dimension (SCD1) with Composite BK, Multi/Polymorphic Joins, and dim_date."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.adapters.dialects import get_dialect, quote_ident
from backend.generators.sources_yml import upsert_model_yml
from backend.security import safe_sql_literal, to_snake_case, validate_identifier
from backend.services.sql_analyzer import validate_sql

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def normalize_dim_name(raw_name: str) -> str:
    clean = to_snake_case(raw_name)
    while clean.startswith("dim_"):
        clean = clean[4:]
    name = f"dim_{clean or 'entity'}"
    return validate_identifier(name, "dimension")


def _normalize_joins(
    joins: list[dict[str, Any]] | None,
    join_model: str,
    join_left_col: str,
    join_right_col: str,
    join_attributes: list[str] | None,
) -> list[dict[str, Any]]:
    items = [j for j in (joins or []) if isinstance(j, dict) and j.get("model")]
    if not items and join_model and join_left_col and join_right_col:
        items = [
            {
                "model": join_model,
                "left_col": join_left_col,
                "right_col": join_right_col,
                "attributes": list(join_attributes or []),
            }
        ]
    return items


def build_dimension_sql(
    *,
    name: str,
    staging_model: str,
    business_key: str = "",
    business_keys: list[str] | None = None,
    attributes: list[str],
    db_type: str,
    target_schema: str = "analytics_dw",
    join_model: str = "",
    join_left_col: str = "",
    join_right_col: str = "",
    join_attributes: list[str] | None = None,
    joins: list[dict[str, Any]] | None = None,
    include_unknown_row: bool = False,
) -> dict[str, Any]:
    """Generate clean standard dbt Dimension SQL supporting Composite BK, Multi-Joins & Unknown -1."""
    dim_name = normalize_dim_name(name)
    validate_identifier(staging_model, "staging_model")
    validate_identifier(target_schema, "target_schema")

    bks_raw = business_keys if (business_keys and len(business_keys) > 0) else ([business_key] if business_key else [])
    bks = list(dict.fromkeys(validate_identifier(k, "khóa nghiệp vụ") for k in bks_raw if str(k).strip()))
    if not bks:
        raise ValueError("Dimension cần ít nhất 1 cột Khóa nghiệp vụ (Business Key).")

    bk_set = set(bks)
    clean_attrs = list(dict.fromkeys(validate_identifier(a, "thuộc tính") for a in attributes if a and a not in bk_set))
    sk_col = f"{dim_name[4:]}_sk"
    q_sk = quote_ident(sk_col, db_type)

    sk_inputs = ", ".join(f"'base.{k}'" for k in bks)
    select_lines = [f"        {{{{ dbt_utils.generate_surrogate_key([{sk_inputs}]) }}}} as {q_sk}"]
    for k in bks:
        select_lines.append(f"        base.{quote_ident(k, db_type)}")
    for col in clean_attrs:
        select_lines.append(f"        base.{quote_ident(col, db_type)}")

    used_out = {sk_col, *bks, *clean_attrs}
    join_items = _normalize_joins(joins, join_model, join_left_col, join_right_col, join_attributes)
    cte_blocks = [f"base as (\n    select * from {{{{ ref('{staging_model}') }}}}\n)"]
    join_clauses: list[str] = []
    alias_by_model: dict[str, str] = {"base": "base", staging_model: "base"}

    for idx, j in enumerate(join_items, start=1):
        j_model = validate_identifier(str(j.get("model") or ""), "bảng phụ")
        j_left = validate_identifier(str(j.get("left_col") or ""), "cột nối bảng chính")
        j_right = validate_identifier(str(j.get("right_col") or ""), "cột nối bảng phụ")
        alias = f"j{idx}"
        left_src_in = str(j.get("left_source") or "base").strip()
        left_alias = alias_by_model.get(left_src_in, "base")
        if left_src_in.startswith("j") and left_src_in[1:].isdigit():
            ref_idx = int(left_src_in[1:])
            left_alias = left_src_in if 1 <= ref_idx < idx else "base"

        cte_blocks.append(f"{alias} as (\n    select * from {{{{ ref('{j_model}') }}}}\n)")
        if j_model not in alias_by_model:
            alias_by_model[j_model] = alias
        alias_by_model[alias] = alias

        on_parts = [f"{left_alias}.{quote_ident(j_left, db_type)} = {alias}.{quote_ident(j_right, db_type)}"]
        for extra in (j.get("extra_on") or []):
            if not isinstance(extra, dict):
                continue
            el = str(extra.get("left_col") or "").strip()
            er = str(extra.get("right_col") or "").strip()
            if el and er:
                validate_identifier(el, "cột nối bổ sung")
                validate_identifier(er, "cột nối bổ sung")
                on_parts.append(f"{left_alias}.{quote_ident(el, db_type)} = {alias}.{quote_ident(er, db_type)}")
        const_col = str(j.get("constant_col") or "").strip()
        const_val = str(j.get("constant_value") or "").strip()
        if const_col and const_val:
            validate_identifier(const_col, "cột điều kiện hằng số")
            side = alias if str(j.get("constant_side") or "base") == "right" else left_alias
            on_parts.append(f"{side}.{quote_ident(const_col, db_type)} = {safe_sql_literal(const_val)}")
        join_clauses.append(f"    left join {alias}\n        on {' and '.join(on_parts)}")

        attr_prefix = str(j.get("attr_prefix") or "").strip()
        for a in (j.get("attributes") or []):
            col = validate_identifier(str(a), "thuộc tính bảng phụ")
            out_col = validate_identifier(f"{attr_prefix}_{col}", "bí danh cột") if attr_prefix else col
            if out_col in used_out:
                out_col = validate_identifier(f"{alias}_{col}", "bí danh cột")
            if out_col not in used_out:
                q_src = f"{alias}.{quote_ident(col, db_type)}"
                if out_col == col:
                    select_lines.append(f"        {q_src}")
                else:
                    select_lines.append(f"        {q_src} as {quote_ident(out_col, db_type)}")
                used_out.add(out_col)

    joins_sql = ("\n" + "\n".join(join_clauses)) if join_clauses else ""
    cte_blocks.append(
        "final as (\n"
        "    select\n"
        f"{',\n'.join(select_lines)}\n"
        f"    from base{joins_sql}\n"
        ")"
    )

    final_select = "select * from final"
    if include_unknown_row:
        unk_vals = ["'-1'"] + ["null"] * (len(select_lines) - 1)
        final_select = f"select * from final\nunion all\nselect {', '.join(unk_vals)}"

    sql = (
        f"{{{{ config(\n"
        f"    materialized='table',\n"
        f"    schema='{target_schema}'\n"
        f") }}}}\n\n"
        f"with {',\n\n'.join(cte_blocks)}\n\n"
        f"{final_select}\n"
    )

    check = validate_sql(sql, db_type)
    if not check["valid"]:
        raise ValueError(f"SQL Dimension không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    return {
        "model_name": dim_name,
        "surrogate_key": sk_col,
        "business_key": bks[0],
        "business_keys": bks,
        "include_unknown_row": include_unknown_row,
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
        "business_keys": ["full_date"],
        "include_unknown_row": False,
        "sql": sql,
        "validation": check,
    }


def save_dimension_model(
    *,
    project_dir: Path,
    model_name: str,
    surrogate_key: str,
    business_key: str = "",
    business_keys: list[str] | None = None,
    include_unknown_row: bool = False,
    sql: str,
    description: str = "",
) -> dict[str, str]:
    validate_identifier(model_name, "dimension")
    sql_path = project_dir / "models" / "marts" / f"{model_name}.sql"
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    sql_path.write_text(sql, encoding="utf-8")

    bks = [k for k in (business_keys or ([business_key] if business_key else [])) if k and k != surrogate_key]
    yml_cols = [{"name": surrogate_key, "tests": ["unique", "not_null"]}]
    combo_unique: list[str] = []
    if len(bks) == 1:
        yml_cols.append({"name": bks[0], "tests": ["unique"] if include_unknown_row else ["unique", "not_null"]})
    elif len(bks) >= 2:
        combo_unique = bks
        if not include_unknown_row:
            for k in bks:
                yml_cols.append({"name": k, "tests": ["not_null"]})

    yml_path = upsert_model_yml(
        project_dir / "models" / "marts" / "_marts.yml",
        model_name=model_name,
        description=description or f"Bảng danh mục {model_name}",
        columns=yml_cols,
        composite_unique_columns=combo_unique,
    )
    return {
        "model_name": model_name,
        "sql_path": f"models/marts/{model_name}.sql",
        "yml_path": f"models/marts/{yml_path.name}",
    }
