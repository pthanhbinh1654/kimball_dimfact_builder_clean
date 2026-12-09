"""Standard dbt Fact generator with Composite Grain, Multi/Polymorphic Joins & Orphan -1 Protection."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.adapters.dialects import quote_ident
from backend.generators.sources_yml import upsert_model_yml
from backend.security import safe_sql_literal, to_snake_case, validate_identifier
from backend.services.sql_analyzer import validate_sql


def normalize_fact_name(raw_name: str) -> str:
    clean = to_snake_case(raw_name)
    for prefix in ("fct_", "fact_"):
        while clean.startswith(prefix):
            clean = clean[len(prefix):]
    name = f"fct_{clean or 'events'}"
    return validate_identifier(name, "fact")


def _normalize_sec_joins(
    joins: list[dict[str, Any]] | None,
    join_model: str,
    join_left_col: str,
    join_right_col: str,
) -> list[dict[str, Any]]:
    items = [j for j in (joins or []) if isinstance(j, dict) and j.get("model")]
    if not items and join_model and join_left_col and join_right_col:
        items = [{"model": join_model, "left_col": join_left_col, "right_col": join_right_col}]
    return items


def build_fact_sql(
    *,
    name: str,
    staging_model: str,
    grain_column: str = "",
    grain_columns: list[str] | None = None,
    measures: list[str],
    db_type: str,
    target_schema: str = "analytics_dw",
    event_date_column: str = "",
    event_date_source: str = "base",
    join_model: str = "",
    join_left_col: str = "",
    join_right_col: str = "",
    joins: list[dict[str, Any]] | None = None,
    extra_columns: list[dict[str, str]] | None = None,
    dim_lookups: list[dict[str, Any]] | None = None,
    coalesce_unknown_sk: bool = True,
    is_factless: bool = False,
    where_clause: str = "",
    materialized: str = "table",
    incremental_column: str = "",
) -> dict[str, Any]:
    """Generate clean standard dbt Fact SQL supporting Incremental, Composite Grain, Factless, Role-Playing & Polymorphic."""
    fct_name = normalize_fact_name(name)
    validate_identifier(staging_model, "staging_model")
    validate_identifier(target_schema, "target_schema")
    is_incr = str(materialized or "table").strip().lower() == "incremental"
    incr_col = ""
    if is_incr:
        incr_col = validate_identifier(str(incremental_column or "").strip(), "cột mốc Incremental (updated_at)")

    grains_raw = grain_columns if (grain_columns and len(grain_columns) > 0) else ([grain_column] if grain_column else [])
    grains = list(dict.fromkeys(validate_identifier(g, "khóa định danh (Grain)") for g in grains_raw if str(g).strip()))
    if not grains:
        raise ValueError("Bảng Fact cần ít nhất 1 cột khóa định danh dòng (Grain).")

    clean_measures = list(dict.fromkeys(validate_identifier(m, "cột số liệu") for m in measures if m))
    if not clean_measures and not is_factless:
        raise ValueError("Bảng Fact cần chọn ít nhất 1 cột số liệu (Measure), hoặc bật chế độ Factless.")

    sec_joins = _normalize_sec_joins(joins, join_model, join_left_col, join_right_col)
    if is_incr:
        q_ic = quote_ident(incr_col, db_type)
        base_cte = (
            f"base as (\n"
            f"    select * from {{{{ ref('{staging_model}') }}}}\n"
            f"    {{% if is_incremental() %}}\n"
            f"    where (select max({q_ic}) from {{{{ this }}}}) is null\n"
            f"       or {q_ic} >= (select max({q_ic}) from {{{{ this }}}})\n"
            f"    {{% endif %}}\n"
            f")"
        )
    else:
        base_cte = f"base as (\n    select * from {{{{ ref('{staging_model}') }}}}\n)"
    cte_blocks = [base_cte]
    join_clauses: list[str] = []
    sec_alias_map: dict[str, str] = {"base": "base", staging_model: "base"}

    for idx, sj in enumerate(sec_joins, start=1):
        s_model = validate_identifier(str(sj.get("model") or ""), "bảng staging phụ")
        s_left = validate_identifier(str(sj.get("left_col") or ""), "cột nối bảng chính")
        s_right = validate_identifier(str(sj.get("right_col") or ""), "cột nối bảng phụ")
        alias = "sec" if idx == 1 else f"sec{idx}"
        left_src_in = str(sj.get("left_source") or "base").strip()
        left_alias = sec_alias_map.get(left_src_in, "base")
        if left_src_in in ("sec", "base") or (left_src_in.startswith("sec") and left_src_in[3:].isdigit()):
            left_alias = left_src_in if left_src_in in sec_alias_map else "base"
        elif left_src_in.startswith("j") and left_src_in[1:].isdigit():
            left_alias = sec_alias_map.get(left_src_in, "base")
        if s_model not in sec_alias_map:
            sec_alias_map[s_model] = alias
        sec_alias_map[alias] = alias
        sec_alias_map[f"j{idx}"] = alias
        cte_blocks.append(f"{alias} as (\n    select * from {{{{ ref('{s_model}') }}}}\n)")

        on_parts = [f"{left_alias}.{quote_ident(s_left, db_type)} = {alias}.{quote_ident(s_right, db_type)}"]
        for extra in (sj.get("extra_on") or []):
            if not isinstance(extra, dict):
                continue
            el = str(extra.get("left_col") or "").strip()
            er = str(extra.get("right_col") or "").strip()
            if el and er:
                validate_identifier(el, "cột nối bổ sung")
                validate_identifier(er, "cột nối bổ sung")
                on_parts.append(f"{left_alias}.{quote_ident(el, db_type)} = {alias}.{quote_ident(er, db_type)}")
        c_col = str(sj.get("constant_col") or "").strip()
        c_val = str(sj.get("constant_value") or "").strip()
        if c_col and c_val:
            validate_identifier(c_col, "cột điều kiện hằng số")
            side = alias if str(sj.get("constant_side") or "base") == "right" else left_alias
            on_parts.append(f"{side}.{quote_ident(c_col, db_type)} = {safe_sql_literal(c_val)}")
        join_clauses.append(f"    left join {alias}\n        on {' and '.join(on_parts)}")

    select_lines = [f"        base.{quote_ident(g, db_type)}" for g in grains]
    grain_set = set(grains)
    used_sk_aliases: set[str] = set()

    # Dimension lookups (supports Role-Playing output_alias + Polymorphic constant + Orphan -1)
    for idx, lk in enumerate(dim_lookups or [], start=1):
        dim_model = validate_identifier(str(lk.get("dim_model") or ""), "bảng Dimension")
        dim_key = validate_identifier(str(lk.get("dim_key") or ""), "khóa Dimension")
        dim_sk = validate_identifier(str(lk.get("dim_sk") or f"{dim_model[4:]}_sk"), "khóa SK")
        out_alias_raw = str(lk.get("output_alias") or "").strip() or dim_sk
        out_alias = validate_identifier(out_alias_raw, "tên cột SK đầu ra")
        if out_alias in used_sk_aliases:
            # Auto-disambiguate Role-Playing Dimension SKs using fact_fk if user didn't set alias.
            fk_hint = str(lk.get("fact_fk") or "").strip().removesuffix("_id")
            candidate = validate_identifier(f"{fk_hint}_sk" if fk_hint else f"{out_alias}_{idx}", "tên cột SK đầu ra")
            out_alias = candidate if candidate not in used_sk_aliases else f"{out_alias}_{idx}"
        used_sk_aliases.add(out_alias)

        fact_fk = validate_identifier(str(lk.get("fact_fk") or ""), "khóa nối Fact")
        raw_src = str(lk.get("fk_source") or "base")
        fk_src = sec_alias_map.get(raw_src, "base") if raw_src != "base" else "base"

        alias = f"d{idx}"
        if lk.get("scd2_current_only"):
            q_vt = quote_ident("valid_to", db_type)
            cte_blocks.append(f"{alias} as (\n    select * from {{{{ ref('{dim_model}') }}}}\n    where {q_vt} is null\n)")
        else:
            cte_blocks.append(f"{alias} as (\n    select * from {{{{ ref('{dim_model}') }}}}\n)")
        on_parts = [f"{fk_src}.{quote_ident(fact_fk, db_type)} = {alias}.{quote_ident(dim_key, db_type)}"]

        poly_col = str(lk.get("constant_col") or "").strip()
        poly_val = str(lk.get("constant_value") or "").strip()
        if poly_col and poly_val:
            validate_identifier(poly_col, "cột loại Polymorphic")
            on_parts.append(f"{fk_src}.{quote_ident(poly_col, db_type)} = {safe_sql_literal(poly_val)}")

        join_clauses.append(f"    left join {alias}\n        on {' and '.join(on_parts)}")

        q_sk = quote_ident(dim_sk, db_type)
        q_out = quote_ident(out_alias, db_type)
        if coalesce_unknown_sk:
            select_lines.append(f"        coalesce({alias}.{q_sk}, '-1') as {q_out}")
        elif out_alias == dim_sk:
            select_lines.append(f"        {alias}.{q_sk}")
        else:
            select_lines.append(f"        {alias}.{q_sk} as {q_out}")

    ed_src = ""
    if event_date_column:
        validate_identifier(event_date_column, "cột ngày sự kiện")
        ed_src = "sec" if (sec_joins and event_date_source == "sec") else "base"
        if not (ed_src == "base" and event_date_column in grain_set):
            select_lines.append(f"        {ed_src}.{quote_ident(event_date_column, db_type)}")

    if is_factless and not clean_measures:
        select_lines.append(f"        1 as {quote_ident('event_count', db_type)}")
    else:
        for col in clean_measures:
            if col not in grain_set:
                select_lines.append(f"        base.{quote_ident(col, db_type)}")

    used_out = set(grains) | set(used_sk_aliases) | set(clean_measures)
    if event_date_column:
        used_out.add(event_date_column)
    if is_factless and not clean_measures:
        used_out.add("event_count")
    for idx, sj in enumerate(sec_joins, start=1):
        s_alias = "sec" if idx == 1 else f"sec{idx}"
        for a in (sj.get("attributes") or []):
            col = validate_identifier(str(a), "cột bảng phụ")
            if s_alias == ed_src and col == event_date_column:
                continue
            out_col = col if col not in used_out else validate_identifier(f"{s_alias}_{col}", "bí danh cột")
            if out_col not in used_out:
                q_src = f"{s_alias}.{quote_ident(col, db_type)}"
                select_lines.append(
                    f"        {q_src}" if out_col == col else f"        {q_src} as {quote_ident(out_col, db_type)}"
                )
                used_out.add(out_col)

    for extra in (extra_columns or []):
        alias = validate_identifier(str(extra.get("alias") or ""), "tên cột bổ sung")
        expr = str(extra.get("expression") or "").strip()
        if not expr or ";" in expr:
            raise ValueError(f"Biểu thức cho cột '{alias}' không hợp lệ.")
        select_lines.append(f"        {expr} as {quote_ident(alias, db_type)}")
        used_out.add(alias)

    if is_incr and incr_col not in used_out:
        select_lines.append(f"        base.{quote_ident(incr_col, db_type)}")
        used_out.add(incr_col)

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

    if is_incr:
        uk_cfg = f"'{grains[0]}'" if len(grains) == 1 else "[" + ", ".join(f"'{g}'" for g in grains) + "]"
        cfg_block = (
            f"{{{{ config(\n"
            f"    materialized='incremental',\n"
            f"    unique_key={uk_cfg},\n"
            f"    incremental_strategy='delete+insert',\n"
            f"    schema='{target_schema}'\n"
            f") }}}}"
        )
    else:
        cfg_block = f"{{{{ config(\n    materialized='table',\n    schema='{target_schema}'\n) }}}}"

    sql = f"{cfg_block}\n\nwith {',\n\n'.join(cte_blocks)}\n\nselect * from final\n"

    check = validate_sql(sql, db_type)
    if not check["valid"]:
        raise ValueError(f"SQL Fact không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    return {
        "model_name": fct_name,
        "grain_column": grains[0],
        "grain_columns": grains,
        "materialized": "incremental" if is_incr else "table",
        "incremental_column": incr_col,
        "sql": sql,
        "validation": check,
    }


def save_fact_model(
    *,
    project_dir: Path,
    model_name: str,
    grain_column: str = "",
    grain_columns: list[str] | None = None,
    sql: str,
    description: str = "",
) -> dict[str, str]:
    validate_identifier(model_name, "fact")
    sql_path = project_dir / "models" / "marts" / f"{model_name}.sql"
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    sql_path.write_text(sql, encoding="utf-8")

    grains = [g for g in (grain_columns or ([grain_column] if grain_column else [])) if g]
    yml_cols: list[dict[str, Any]] = []
    combo_unique: list[str] = []
    if len(grains) == 1:
        yml_cols.append({"name": grains[0], "tests": ["unique", "not_null"]})
    elif len(grains) >= 2:
        combo_unique = grains
        for g in grains:
            yml_cols.append({"name": g, "tests": ["not_null"]})

    yml_path = upsert_model_yml(
        project_dir / "models" / "marts" / "_marts.yml",
        model_name=model_name,
        description=description or f"Bảng giao dịch / chỉ số {model_name}",
        columns=yml_cols,
        composite_unique_columns=combo_unique,
    )
    return {
        "model_name": model_name,
        "sql_path": f"models/marts/{model_name}.sql",
        "yml_path": f"models/marts/{yml_path.name}",
    }
