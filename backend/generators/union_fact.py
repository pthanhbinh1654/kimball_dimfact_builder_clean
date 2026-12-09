"""Multi-source UNION ALL Fact SQL generator (e.g. payments_bank + payments_ewallet)."""

from __future__ import annotations

from typing import Any

from backend.adapters.dialects import quote_ident
from backend.generators.fact import normalize_fact_name
from backend.security import safe_sql_literal, validate_identifier
from backend.services.sql_analyzer import validate_sql


def build_union_fact_sql(
    *,
    name: str,
    sources: list[dict[str, Any]],
    target_columns: list[str],
    db_type: str,
    target_schema: str = "analytics_dw",
    tag_column: str = "channel",
    grain_columns: list[str] | None = None,
    dim_lookups: list[dict[str, Any]] | None = None,
    coalesce_unknown_sk: bool = True,
) -> dict[str, Any]:
    """Generate clean standard dbt UNION ALL Fact SQL aligning 2+ heterogeneous Staging models."""
    fct_name = normalize_fact_name(name)
    validate_identifier(target_schema, "target_schema")

    clean_sources = [s for s in (sources or []) if isinstance(s, dict) and s.get("staging_model")]
    if len(clean_sources) < 2:
        raise ValueError("Chế độ UNION ALL cần chọn ít nhất 2 bảng Staging nguồn.")

    clean_targets = list(
        dict.fromkeys(validate_identifier(str(c), "cột đích") for c in (target_columns or []) if str(c).strip())
    )
    if not clean_targets:
        raise ValueError("Cần định nghĩa ít nhất 1 cột đầu ra cho bảng UNION ALL.")

    tag_col = validate_identifier(tag_column.strip(), "cột phân loại nguồn") if (tag_column or "").strip() else ""
    if tag_col and tag_col in clean_targets:
        tag_col = ""

    grains_in = [validate_identifier(str(g), "cột Grain") for g in (grain_columns or []) if str(g).strip()]
    grains = [g for g in grains_in if g in clean_targets or g == tag_col] or [clean_targets[0]]

    cte_blocks: list[str] = []
    branch_selects: list[str] = []

    for idx, src in enumerate(clean_sources, start=1):
        stg_model = validate_identifier(str(src.get("staging_model") or ""), "bảng Staging nguồn")
        alias = f"src_{idx}"
        cte_blocks.append(f"{alias} as (\n    select * from {{{{ ref('{stg_model}') }}}}\n)")

        col_map = src.get("column_map") if isinstance(src.get("column_map"), dict) else {}
        proj: list[str] = []
        for tgt in clean_targets:
            q_tgt = quote_ident(tgt, db_type)
            raw_src_col = str(col_map.get(tgt) or "").strip()
            if raw_src_col:
                validate_identifier(raw_src_col, "cột nguồn")
                q_src = quote_ident(raw_src_col, db_type)
                proj.append(f"        {q_src}" if raw_src_col == tgt else f"        {q_src} as {q_tgt}")
            else:
                proj.append(f"        null as {q_tgt}")

        if tag_col:
            tag_val = str(src.get("tag_value") or stg_model.split("__")[-1]).strip()
            proj.append(f"        {safe_sql_literal(tag_val)} as {quote_ident(tag_col, db_type)}")

        branch_selects.append(f"    select\n{',\n'.join(proj)}\n    from {alias}")

    cte_blocks.append("unioned as (\n" + "\n    union all\n".join(branch_selects) + "\n)")

    # Optional Dimension lookups on the unified stream
    join_clauses: list[str] = []
    sk_selects: list[str] = []
    used_sk: set[str] = set()
    for idx, lk in enumerate(dim_lookups or [], start=1):
        if not isinstance(lk, dict) or not lk.get("dim_model") or not lk.get("fact_fk") or not lk.get("dim_key"):
            continue
        dim_model = validate_identifier(str(lk["dim_model"]), "bảng Dimension")
        dim_key = validate_identifier(str(lk["dim_key"]), "khóa Dimension")
        dim_sk = validate_identifier(str(lk.get("dim_sk") or f"{dim_model[4:]}_sk"), "khóa SK")
        out_alias = validate_identifier(str(lk.get("output_alias") or "").strip() or dim_sk, "bí danh SK")
        if out_alias in used_sk:
            out_alias = validate_identifier(f"{out_alias}_{idx}", "bí danh SK")
        used_sk.add(out_alias)
        fact_fk = validate_identifier(str(lk["fact_fk"]), "cột FK")

        d_alias = f"d{idx}"
        if lk.get("scd2_current_only"):
            q_vt = quote_ident("valid_to", db_type)
            cte_blocks.append(f"{d_alias} as (\n    select * from {{{{ ref('{dim_model}') }}}}\n    where {q_vt} is null\n)")
        else:
            cte_blocks.append(f"{d_alias} as (\n    select * from {{{{ ref('{dim_model}') }}}}\n)")
        join_clauses.append(
            f"    left join {d_alias}\n        on u.{quote_ident(fact_fk, db_type)} = {d_alias}.{quote_ident(dim_key, db_type)}"
        )
        q_sk, q_out = quote_ident(dim_sk, db_type), quote_ident(out_alias, db_type)
        if coalesce_unknown_sk:
            sk_selects.append(f"        coalesce({d_alias}.{q_sk}, '-1') as {q_out}")
        elif out_alias == dim_sk:
            sk_selects.append(f"        {d_alias}.{q_sk}")
        else:
            sk_selects.append(f"        {d_alias}.{q_sk} as {q_out}")

    final_cols = [f"        u.{quote_ident(c, db_type)}" for c in clean_targets]
    if tag_col:
        final_cols.append(f"        u.{quote_ident(tag_col, db_type)}")
    final_cols.extend(sk_selects)

    joins_sql = ("\n" + "\n".join(join_clauses)) if join_clauses else ""
    cte_blocks.append(
        "final as (\n"
        "    select\n"
        f"{',\n'.join(final_cols)}\n"
        f"    from unioned u{joins_sql}\n"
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
        raise ValueError(f"SQL UNION ALL không hợp lệ theo SQLGlot ({db_type}): {check['error']}")

    return {
        "model_name": fct_name,
        "grain_column": grains[0],
        "grain_columns": grains,
        "sql": sql,
        "validation": check,
    }
