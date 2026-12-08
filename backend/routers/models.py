"""Screen 2 API — Models: bulk Staging, Dimension (+ dim_date), Fact, and smart join hints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flask import Blueprint, jsonify, request

from backend.adapters.db_inspector import inspect_table
from backend.config import app_state, get_dbt_project_dir
from backend.generators.dimension import (
    build_dim_date_sql,
    build_dimension_sql,
    save_dimension_model,
)
from backend.generators.fact import build_fact_sql, save_fact_model
from backend.generators.sources_yml import remove_model_from_yml
from backend.generators.staging import (
    build_staging_sql,
    default_staging_name,
    save_staging_model,
)
from backend.security import safe_resolve_path, sanitize_error, to_snake_case, validate_identifier
from backend.services.sql_analyzer import extract_model_dependencies, validate_sql

bp = Blueprint("models", __name__, url_prefix="/api/models")


def _active_db_type() -> str:
    conn = app_state.get_connection()
    return str(conn["db_type"]) if conn else "postgres"


def _active_schemas() -> tuple[str, str]:
    conn = app_state.get_connection() or {}
    return (
        str(conn.get("staging_schema") or "analytics_stg"),
        str(conn.get("target_schema") or "analytics_dw"),
    )


def _scan_models(project_dir: Path, db_type: str) -> list[dict[str, Any]]:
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


@bp.get("")
def list_models():
    project_dir = get_dbt_project_dir()
    items = _scan_models(project_dir, _active_db_type())
    return jsonify({"models": items, "count": len(items)})


@bp.get("/<layer>/<name>")
def get_model(layer: str, name: str):
    if layer not in ("staging", "marts"):
        return jsonify({"error": "Layer không hợp lệ (chỉ hỗ trợ staging hoặc marts)."}), 400
    try:
        validate_identifier(name, "model")
        project_dir = get_dbt_project_dir()
        target = safe_resolve_path(project_dir / "models", f"{layer}/{name}.sql")
        if not target.exists():
            return jsonify({"error": f"Không tìm thấy model '{name}'."}), 404
        sql_text = target.read_text(encoding="utf-8")
        check = validate_sql(sql_text, _active_db_type())
        return jsonify(
            {
                "name": name,
                "layer": layer,
                "path": f"models/{layer}/{name}.sql",
                "sql": sql_text,
                "columns": check["output_columns"],
                "validation": check,
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.delete("/<layer>/<name>")
def delete_model(layer: str, name: str):
    if layer not in ("staging", "marts"):
        return jsonify({"error": "Layer không hợp lệ."}), 400
    try:
        validate_identifier(name, "model")
        project_dir = get_dbt_project_dir()
        target = safe_resolve_path(project_dir / "models", f"{layer}/{name}.sql")
        if not target.exists():
            return jsonify({"error": f"Model '{name}' không tồn tại."}), 404
        target.unlink()
        yml_name = "_stg.yml" if layer == "staging" else "_marts.yml"
        remove_model_from_yml(project_dir / "models" / layer / yml_name, name)
        return jsonify({"success": True, "deleted": f"models/{layer}/{name}.sql"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/staging/preview")
def preview_staging():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    stg_schema, _ = _active_schemas()
    try:
        result = build_staging_sql(
            source_name=str(data.get("source_name") or "raw"),
            table_name=str(data.get("table_name") or ""),
            columns=list(data.get("columns") or []),
            db_type=_active_db_type(),
            staging_schema=str(data.get("staging_schema") or stg_schema),
            materialized=str(data.get("materialized") or "view"),
            where_clause=str(data.get("where_clause") or ""),
            normalize_snake_case=bool(data.get("normalize_snake_case", True)),
        )
        return jsonify({"success": True, **result})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/staging/generate-bulk")
def generate_bulk_staging():
    """Generate clean Staging models + _sources.yml + _stg.yml for multiple tables in 1 click."""
    engine = app_state.get_engine()
    conn = app_state.get_connection()
    if engine is None or conn is None:
        return jsonify({"error": "Vui lòng kết nối cơ sở dữ liệu trước khi tạo Staging."}), 400

    data: dict[str, Any] = request.get_json(silent=True) or {}
    schema = str(data.get("source_schema") or conn.get("source_schema") or "").strip()
    source_name = to_snake_case(str(data.get("source_name") or schema or "raw"))
    tables: list[dict[str, Any]] = list(data.get("tables") or [])
    if not tables:
        return jsonify({"error": "Vui lòng chọn ít nhất 1 bảng nguồn."}), 400

    stg_schema = str(data.get("staging_schema") or conn.get("staging_schema") or "analytics_stg")
    materialized = str(data.get("materialized") or "view")
    normalize_snake = bool(data.get("normalize_snake_case", True))
    add_pk_tests = bool(data.get("add_pk_tests", True))
    project_dir = get_dbt_project_dir()
    created: list[dict[str, Any]] = []

    try:
        for item in tables:
            tname = str(item.get("name") or item) if isinstance(item, dict) else str(item)
            meta = inspect_table(engine, conn["db_type"], schema, tname)
            cols = item.get("columns") if (isinstance(item, dict) and item.get("columns")) else meta["columns"]
            where_clause = str(item.get("where_clause") or "") if isinstance(item, dict) else ""

            built = build_staging_sql(
                source_name=source_name,
                table_name=tname,
                columns=cols,
                db_type=conn["db_type"],
                staging_schema=stg_schema,
                materialized=materialized,
                where_clause=where_clause,
                normalize_snake_case=normalize_snake,
            )
            pk_raw = (item.get("pk_column") if isinstance(item, dict) else None) or meta.get("suggested_pk") or ""
            pk_out = to_snake_case(pk_raw) if (pk_raw and normalize_snake) else pk_raw
            saved = save_staging_model(
                project_dir=project_dir,
                source_name=source_name,
                source_schema=schema,
                table_name=tname,
                model_name=built["model_name"],
                sql=built["sql"],
                pk_column=pk_out if (add_pk_tests and pk_out in built["output_columns"]) else "",
            )
            created.append({**saved, "sql": built["sql"], "columns": built["output_columns"]})

        return jsonify({"success": True, "created": created, "count": len(created)})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": sanitize_error(exc)}), 500


def _dim_kwargs(data: dict[str, Any]) -> dict[str, Any]:
    _, dw_schema = _active_schemas()
    return {
        "name": str(data.get("name") or ""),
        "staging_model": str(data.get("staging_model") or ""),
        "business_key": str(data.get("business_key") or ""),
        "attributes": list(data.get("attributes") or []),
        "db_type": _active_db_type(),
        "target_schema": str(data.get("target_schema") or dw_schema),
        "join_model": str(data.get("join_model") or ""),
        "join_left_col": str(data.get("join_left_col") or ""),
        "join_right_col": str(data.get("join_right_col") or ""),
        "join_attributes": list(data.get("join_attributes") or []),
        "include_unknown_row": bool(data.get("include_unknown_row", False)),
    }


def _fact_kwargs(data: dict[str, Any]) -> dict[str, Any]:
    _, dw_schema = _active_schemas()
    return {
        "name": str(data.get("name") or ""),
        "staging_model": str(data.get("staging_model") or ""),
        "grain_column": str(data.get("grain_column") or ""),
        "measures": list(data.get("measures") or []),
        "db_type": _active_db_type(),
        "target_schema": str(data.get("target_schema") or dw_schema),
        "event_date_column": str(data.get("event_date_column") or ""),
        "event_date_source": str(data.get("event_date_source") or "base"),
        "join_model": str(data.get("join_model") or ""),
        "join_left_col": str(data.get("join_left_col") or ""),
        "join_right_col": str(data.get("join_right_col") or ""),
        "extra_columns": list(data.get("extra_columns") or []),
        "dim_lookups": list(data.get("dim_lookups") or []),
        "where_clause": str(data.get("where_clause") or ""),
    }


@bp.post("/dimension/preview")
def preview_dimension():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    try:
        return jsonify({"success": True, **build_dimension_sql(**_dim_kwargs(data))})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/dimension/save")
def save_dimension():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    try:
        res = build_dimension_sql(**_dim_kwargs(data))
        saved = save_dimension_model(
            project_dir=get_dbt_project_dir(),
            model_name=res["model_name"],
            surrogate_key=res["surrogate_key"],
            business_key=res["business_key"],
            sql=res["sql"],
        )
        return jsonify({"success": True, **res, **saved})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/dimension/date")
def create_dim_date():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    _, dw_schema = _active_schemas()
    try:
        res = build_dim_date_sql(
            db_type=_active_db_type(),
            target_schema=str(data.get("target_schema") or dw_schema),
            start_date=str(data.get("start_date") or "2023-01-01"),
            end_date=str(data.get("end_date") or "2026-12-31"),
        )
        saved = save_dimension_model(
            project_dir=get_dbt_project_dir(),
            model_name=res["model_name"],
            surrogate_key=res["surrogate_key"],
            business_key=res["business_key"],
            sql=res["sql"],
            description="Bảng chiều thời gian chuẩn (dim_date)",
        )
        return jsonify({"success": True, **res, **saved})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/fact/preview")
def preview_fact():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    try:
        return jsonify({"success": True, **build_fact_sql(**_fact_kwargs(data))})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/fact/save")
def save_fact():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    try:
        res = build_fact_sql(**_fact_kwargs(data))
        saved = save_fact_model(
            project_dir=get_dbt_project_dir(),
            model_name=res["model_name"],
            grain_column=res["grain_column"],
            sql=res["sql"],
        )
        return jsonify({"success": True, **res, **saved})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.get("/suggest-joins")
def suggest_joins():
    """Auto-suggest existing Dimension lookups matching columns of a Staging model."""
    stg_name = (request.args.get("staging_model") or "").strip()
    sec_name = (request.args.get("join_model") or "").strip()
    project_dir = get_dbt_project_dir()
    db_type = _active_db_type()
    all_models = _scan_models(project_dir, db_type)

    stg = next((m for m in all_models if m["name"] == stg_name), None)
    sec = next((m for m in all_models if m["name"] == sec_name), None) if sec_name else None
    base_cols = set(stg["columns"]) if stg else set()
    sec_cols = set(sec["columns"]) if sec else set()

    suggestions: list[dict[str, str]] = []
    for m in all_models:
        if m["kind"] != "dimension" or m["name"] == "dim_date":
            continue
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
    return jsonify({"suggestions": suggestions})
