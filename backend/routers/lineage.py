"""Screen 4 API — Lineage: SQLGlot AST lineage graph for Sources -> Staging -> Marts."""

from __future__ import annotations

from flask import Blueprint, jsonify

from backend.config import app_state, get_dbt_project_dir
from backend.services.sql_analyzer import extract_lineage

bp = Blueprint("lineage", __name__, url_prefix="/api/lineage")


@bp.get("")
def get_lineage():
    conn = app_state.get_connection()
    db_type = str(conn["db_type"]) if conn else "postgres"
    graph = extract_lineage(get_dbt_project_dir(), db_type=db_type)
    return jsonify(graph)
