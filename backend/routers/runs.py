"""Screen 3 API — Run & Check: 1-click dbt build, live status, and output table preview."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from backend.adapters.db_inspector import preview_table
from backend.config import app_state
from backend.security import sanitize_error
from backend.services.dbt_runner import run_manager

bp = Blueprint("runs", __name__, url_prefix="/api/runs")


@bp.post("/start")
def start_run():
    data = request.get_json(silent=True) or {}
    select_models = data.get("select") or []
    try:
        rec = run_manager.start_build(select_models=select_models)
        return jsonify({"success": True, "run": rec}), 202
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": sanitize_error(exc)}), 500


@bp.get("/latest")
def latest_run():
    rec = run_manager.get_latest()
    return jsonify({"run": rec})


@bp.get("/<run_id>")
def get_run(run_id: str):
    rec = run_manager.get_run(run_id)
    if rec is None:
        return jsonify({"error": "Không tìm thấy phiên chạy này."}), 404
    return jsonify({"run": rec})


@bp.get("/preview-output")
def preview_output():
    engine = app_state.get_engine()
    conn = app_state.get_connection()
    if engine is None or conn is None:
        return jsonify({"error": "Chưa kết nối cơ sở dữ liệu."}), 400
    schema = (request.args.get("schema") or conn.get("target_schema") or "").strip()
    table = (request.args.get("table") or "").strip()
    limit = int(request.args.get("limit") or 20)
    try:
        data = preview_table(engine, conn["db_type"], schema, table, limit=limit)
        return jsonify({"schema": schema, "table": table, **data})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Không xem được bảng kết quả: {sanitize_error(exc)}"}), 400
