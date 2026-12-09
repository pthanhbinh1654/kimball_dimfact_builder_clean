"""Helper functions for Models router: payload parsing and standard + polymorphic join discovery."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from backend.adapters.db_inspector import inspect_table
from backend.services.sql_analyzer import extract_model_dependencies, validate_sql

_POLY_TYPE_COLS = ("class_name", "classname", "entity_type", "ref_type", "object_type", "target_type", "record_type")
_POLY_FK_COLS = ("class_pk", "classpk", "entity_id", "ref_id", "object_id", "target_id", "record_id")


def scan_project_models(project_dir: Path, db_type: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for layer in ("staging", "marts"):
        folder = project_dir / "models" / layer
        if not folder.exists():
            continue
        for path in sorted(folder.glob("*.sql")):
            sql_text = path.read_text(encoding="utf-8")
            sources, refs = extract_model_dependencies(sql_text)
            check = validate_sql(sql_text, db_type)
            kind = "staging" if layer == "staging" else ("fact" if path.stem.startswith("fct_") else "dimension")
            items.append(
                {
                    "name": path.stem,
                    "layer": layer,
                    "kind": kind,
                    "path": f"models/{layer}/{path.name}",
                    "lines": len(sql_text.splitlines()),
                    "columns": check["output_columns"],
                    "sources": [f"{s}.{t}" for s, t in sources],
                    "refs": refs,
                    "sql_valid": check["valid"],
                }
            )
    return items


def build_dim_kwargs(data: dict[str, Any], db_type: str, dw_schema: str) -> dict[str, Any]:
    bks = [str(x) for x in (data.get("business_keys") or []) if str(x).strip()]
    return {
        "name": str(data.get("name") or ""),
        "staging_model": str(data.get("staging_model") or ""),
        "business_key": str(data.get("business_key") or ""),
        "business_keys": bks or None,
        "attributes": list(data.get("attributes") or []),
        "db_type": db_type,
        "target_schema": str(data.get("target_schema") or dw_schema),
        "join_model": str(data.get("join_model") or ""),
        "join_left_col": str(data.get("join_left_col") or ""),
        "join_right_col": str(data.get("join_right_col") or ""),
        "join_attributes": list(data.get("join_attributes") or []),
        "joins": list(data.get("joins") or []),
        "include_unknown_row": bool(data.get("include_unknown_row", False)),
        "scd_type": int(data.get("scd_type") or 1),
        "scd_strategy": str(data.get("scd_strategy") or "timestamp"),
        "scd_updated_at": str(data.get("scd_updated_at") or ""),
        "scd_check_cols": list(data.get("scd_check_cols") or []),
    }


def resolve_staging_rules(
    item: Any,
    meta: dict[str, Any],
    cols: list[Any],
    auto_dedup: bool,
    detect_soft_delete: bool,
) -> tuple[list[str], list[str], str | list[str], str]:
    """Resolve PK columns, dedup keys/order (incl. 2-col CDC), and soft-delete column for a table."""
    is_dict = isinstance(item, dict)
    pk_raw_list: list[str] = []
    if is_dict and item.get("pk_columns"):
        pk_raw_list = [str(x) for x in item["pk_columns"] if str(x).strip()]
    elif is_dict and item.get("pk_column"):
        pk_raw_list = [str(item["pk_column"])]
    elif meta.get("primary_keys"):
        pk_raw_list = list(meta["primary_keys"])
    elif meta.get("suggested_pks"):
        pk_raw_list = list(meta["suggested_pks"])
    elif meta.get("suggested_pk"):
        pk_raw_list = [str(meta["suggested_pk"])]

    dedup_keys: list[str] = []
    dedup_order: str | list[str] = ""
    col_low = {c["name"].lower(): c["name"] for c in cols if isinstance(c, dict) and c.get("name")}
    cdc_ord = (
        [col_low["_ab_cdc_log_file"], col_low["_ab_cdc_log_pos"]]
        if ("_ab_cdc_log_file" in col_low and "_ab_cdc_log_pos" in col_low)
        else ""
    )
    if is_dict and item.get("dedup_keys"):
        dedup_keys = [str(x) for x in item["dedup_keys"] if str(x).strip()]
        dedup_order = item.get("dedup_order_by") or cdc_ord or str(meta.get("suggested_date") or "")
    elif auto_dedup and pk_raw_list:
        dedup_keys = list(pk_raw_list)
        dedup_order = cdc_ord or str(meta.get("suggested_date") or "")

    sd_col = ""
    if is_dict and item.get("soft_delete_column"):
        sd_col = str(item["soft_delete_column"])
    elif detect_soft_delete and meta.get("suggested_soft_delete"):
        sd_col = str(meta["suggested_soft_delete"])
    return pk_raw_list, dedup_keys, dedup_order, sd_col


def enrich_scd2_lookups(project_dir: Path, lookups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Auto-flag Dimension lookups targeting SCD Type 2 dimensions to prevent Wave-2 fan-out."""
    out: list[dict[str, Any]] = []
    for lk in lookups or []:
        if not isinstance(lk, dict):
            continue
        item = dict(lk)
        dmodel = str(item.get("dim_model") or "")
        if dmodel and "scd2_current_only" not in item:
            bare = dmodel[4:] if dmodel.startswith("dim_") else dmodel
            if (project_dir / "snapshots" / f"snap_{bare}.sql").exists():
                item["scd2_current_only"] = True
        out.append(item)
    return out


def build_fact_kwargs(data: dict[str, Any], db_type: str, dw_schema: str) -> dict[str, Any]:
    grains = [str(x) for x in (data.get("grain_columns") or []) if str(x).strip()]
    return {
        "name": str(data.get("name") or ""),
        "staging_model": str(data.get("staging_model") or ""),
        "grain_column": str(data.get("grain_column") or ""),
        "grain_columns": grains or None,
        "measures": list(data.get("measures") or []),
        "db_type": db_type,
        "target_schema": str(data.get("target_schema") or dw_schema),
        "event_date_column": str(data.get("event_date_column") or ""),
        "event_date_source": str(data.get("event_date_source") or "base"),
        "join_model": str(data.get("join_model") or ""),
        "join_left_col": str(data.get("join_left_col") or ""),
        "join_right_col": str(data.get("join_right_col") or ""),
        "joins": list(data.get("joins") or []),
        "extra_columns": list(data.get("extra_columns") or []),
        "dim_lookups": list(data.get("dim_lookups") or []),
        "coalesce_unknown_sk": bool(data.get("coalesce_unknown_sk", True)),
        "is_factless": bool(data.get("is_factless", False)),
        "where_clause": str(data.get("where_clause") or ""),
        "materialized": str(data.get("materialized") or "table"),
        "incremental_column": str(data.get("incremental_column") or ""),
    }


def suggest_dim_lookups(
    *,
    project_dir: Path,
    db_type: str,
    engine: Any,
    stg_name: str,
    sec_name: str = "",
) -> dict[str, Any]:
    """Suggest both standard FK joins and Polymorphic (type_col + fk_col) Dimension lookups."""
    all_models = scan_project_models(project_dir, db_type)
    stg = next((m for m in all_models if m["name"] == stg_name), None)
    sec = next((m for m in all_models if m["name"] == sec_name), None) if sec_name else None
    base_cols = set(stg["columns"]) if stg else set()
    sec_cols = set(sec["columns"]) if sec else set()

    dims = [m for m in all_models if m["kind"] == "dimension" and m["name"] != "dim_date"]
    suggestions: list[dict[str, Any]] = []

    # 1. Standard exact-key & Role-Playing suffix matching (e.g. sender_branch_id -> dim_org_branches)
    for m in dims:
        sk_col = next((c for c in m["columns"] if c.endswith("_sk")), f"{m['name'][4:]}_sk")
        bk_col = next((c for c in m["columns"] if c != sk_col), "")
        if not bk_col:
            continue
        fk_src = "base" if bk_col in base_cols else ("sec" if bk_col in sec_cols else "")
        if fk_src:
            suggestions.append(
                {
                    "dim_model": m["name"],
                    "dim_key": bk_col,
                    "dim_sk": sk_col,
                    "fact_fk": bk_col,
                    "fk_source": fk_src,
                }
            )
            continue
        # Role-Playing FKs: columns ending with '_<bk_col>' (e.g. sender_branch_id, receiver_branch_id)
        suffix = f"_{bk_col}"
        rp_cols = [c for c in (stg["columns"] if stg else []) if c.endswith(suffix) and c != bk_col]
        for rp_col in rp_cols:
            out_alias = f"{rp_col.removesuffix('_id')}_sk"
            suggestions.append(
                {
                    "dim_model": m["name"],
                    "dim_key": bk_col,
                    "dim_sk": sk_col,
                    "output_alias": out_alias,
                    "fact_fk": rp_col,
                    "fk_source": "base",
                }
            )

    # 2. Polymorphic pair detection (e.g. class_name + class_pk -> dim_users / dim_projects)
    poly_info: list[dict[str, Any]] = []
    type_col = next((c for c in base_cols if c.lower() in _POLY_TYPE_COLS), "")
    fk_col = next((c for c in base_cols if c.lower() in _POLY_FK_COLS), "")
    if type_col and fk_col and stg and engine is not None:
        distinct_vals = _fetch_poly_values_for_staging(project_dir, engine, db_type, stg)
        poly_info.append({"type_column": type_col, "fk_column": fk_col, "distinct_values": distinct_vals})
        for val in distinct_vals:
            matched_dim = _match_dim_by_type_value(dims, val)
            if matched_dim:
                sk_col = next((c for c in matched_dim["columns"] if c.endswith("_sk")), f"{matched_dim['name'][4:]}_sk")
                bk_col = next((c for c in matched_dim["columns"] if c != sk_col), "")
                if bk_col:
                    suggestions.append(
                        {
                            "dim_model": matched_dim["name"],
                            "dim_key": bk_col,
                            "dim_sk": sk_col,
                            "fact_fk": fk_col,
                            "fk_source": "base",
                            "constant_col": type_col,
                            "constant_value": val,
                        }
                    )

    return {"suggestions": suggestions, "polymorphic": poly_info}


def _fetch_poly_values_for_staging(project_dir: Path, engine: Any, db_type: str, stg: dict[str, Any]) -> list[str]:
    if not stg.get("sources"):
        return []
    src_ref = stg["sources"][0]
    if "." not in src_ref:
        return []
    sname, tname = src_ref.split(".", 1)
    schema = sname
    src_yml = project_dir / "models" / "staging" / "_sources.yml"
    if src_yml.exists():
        doc = yaml.safe_load(src_yml.read_text(encoding="utf-8")) or {}
        for s in doc.get("sources", []) or []:
            if s.get("name") == sname:
                schema = str(s.get("schema") or sname)
                break
    try:
        meta = inspect_table(engine, db_type, schema, tname)
        cands = meta.get("polymorphic_candidates") or []
        return list(cands[0].get("distinct_values") or []) if cands else []
    except Exception:
        return []


def _singularize(word: str) -> str:
    w = word.strip().lower()
    if w.endswith("ies") and len(w) > 3:
        return w[:-3] + "y"
    if w.endswith(("ches", "shes", "xes", "zes", "ses")) and len(w) > 4:
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 2:
        return w[:-1]
    return w


def _match_dim_by_type_value(dims: list[dict[str, Any]], raw_val: str) -> dict[str, Any] | None:
    token = _singularize(raw_val.strip().lower().split(".")[-1])
    for d in dims:
        bare = d["name"].lower().removeprefix("dim_")
        last_part = bare.split("_")[-1]
        if _singularize(bare) == token or bare == token or _singularize(last_part) == token or last_part == token:
            return d
    return None
