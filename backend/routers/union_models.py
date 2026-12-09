"""API endpoints for native visual UNION ALL multi-source Fact builder."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, request

from backend.config import app_state, get_dbt_project_dir
from backend.generators.fact import save_fact_model
from backend.generators.union_fact import build_union_fact_sql
from backend.routers._model_helpers import enrich_scd2_lookups

bp = Blueprint("union_models", __name__, url_prefix="/api/models/fact")


def _db_and_dw() -> tuple[str, str]:
    conn = app_state.get_connection() or {}
    return str(conn.get("db_type") or "postgres"), str(conn.get("target_schema") or "analytics_dw")


def _union_kwargs(data: dict[str, Any], db_type: str, dw_schema: str) -> dict[str, Any]:
    return {
        "name": str(data.get("name") or ""),
        "sources": list(data.get("sources") or []),
        "target_columns": list(data.get("target_columns") or []),
        "db_type": db_type,
        "target_schema": str(data.get("target_schema") or dw_schema),
        "tag_column": str(data.get("tag_column") if data.get("tag_column") is not None else "channel"),
        "grain_columns": list(data.get("grain_columns") or []),
        "dim_lookups": enrich_scd2_lookups(get_dbt_project_dir(), list(data.get("dim_lookups") or [])),
        "coalesce_unknown_sk": bool(data.get("coalesce_unknown_sk", True)),
    }


@bp.post("/union-preview")
def preview_union_fact():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    db_type, dw_schema = _db_and_dw()
    try:
        return jsonify({"success": True, **build_union_fact_sql(**_union_kwargs(data, db_type, dw_schema))})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/union-save")
def save_union_fact():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    db_type, dw_schema = _db_and_dw()
    try:
        res = build_union_fact_sql(**_union_kwargs(data, db_type, dw_schema))
        saved = save_fact_model(
            project_dir=get_dbt_project_dir(),
            model_name=res["model_name"],
            grain_columns=res["grain_columns"],
            sql=res["sql"],
            description=f"Bảng Fact hợp nhất nhiều nguồn (UNION ALL): {res['model_name']}",
        )
        return jsonify({"success": True, **res, **saved})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
