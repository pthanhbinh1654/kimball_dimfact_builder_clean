"""Screen 2 API — Models: bulk Staging (Dedup/Soft-Delete), Dimension, Fact, and smart/polymorphic joins."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, request

from backend.adapters.db_inspector import inspect_table
from backend.config import app_state, get_dbt_project_dir
from backend.generators.dimension import build_dim_date_sql, build_dimension_sql, save_dimension_model
from backend.generators.fact import build_fact_sql, save_fact_model
from backend.generators.sources_yml import prune_missing_column_tests
from backend.generators.staging import build_staging_sql, save_staging_model
from backend.routers._model_helpers import (
    build_dim_kwargs,
    build_fact_kwargs,
    scan_project_models,
    suggest_dim_lookups,
)
from backend.security import safe_resolve_path, sanitize_error, to_snake_case, validate_identifier
from backend.services.sql_analyzer import validate_sql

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


@bp.get("")
def list_models():
    items = scan_project_models(get_dbt_project_dir(), _active_db_type())
    return jsonify({"models": items, "count": len(items)})


@bp.get("/<layer>/<name>")
def get_model(layer: str, name: str):
    if layer not in ("staging", "marts"):
        return jsonify({"error": "Layer không hợp lệ (chỉ hỗ trợ staging hoặc marts)."}), 400
    try:
        validate_identifier(name, "model")
        target = safe_resolve_path(get_dbt_project_dir() / "models", f"{layer}/{name}.sql")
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


@bp.put("/<layer>/<name>")
def update_model_sql(layer: str, name: str):
    """Allow manual SQL editing for edge cases, validated through SQLGlot before saving."""
    if layer not in ("staging", "marts"):
        return jsonify({"error": "Layer không hợp lệ (chỉ hỗ trợ staging hoặc marts)."}), 400
    data: dict[str, Any] = request.get_json(silent=True) or {}
    sql_text = str(data.get("sql") or "")
    if not sql_text.strip():
        return jsonify({"error": "Nội dung SQL không được để trống."}), 400
    try:
        validate_identifier(name, "model")
        target = safe_resolve_path(get_dbt_project_dir() / "models", f"{layer}/{name}.sql")
        if not target.exists():
            return jsonify({"error": f"Không tìm thấy model '{name}' để cập nhật."}), 404
        db_type = _active_db_type()
        check = validate_sql(sql_text, db_type)
        if not check["valid"]:
            return jsonify({"error": f"Cú pháp SQL chưa hợp lệ ({db_type}): {check['error']}"}), 400
        normalized_sql = sql_text.rstrip() + "\n"
        target.write_text(normalized_sql, encoding="utf-8")
        yml_name = "_stg.yml" if layer == "staging" else "_marts.yml"
        prune_missing_column_tests(
            get_dbt_project_dir() / "models" / layer / yml_name,
            name,
            check["output_columns"],
        )
        return jsonify(
            {
                "success": True,
                "name": name,
                "layer": layer,
                "path": f"models/{layer}/{name}.sql",
                "sql": normalized_sql,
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
        target = safe_resolve_path(get_dbt_project_dir() / "models", f"{layer}/{name}.sql")
        if not target.exists():
            return jsonify({"error": f"Model '{name}' không tồn tại."}), 404
        target.unlink()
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
            dedup_keys=list(data.get("dedup_keys") or []),
            dedup_order_by=str(data.get("dedup_order_by") or ""),
            soft_delete_column=str(data.get("soft_delete_column") or ""),
            filter_deleted=bool(data.get("filter_deleted", False)),
        )
        return jsonify({"success": True, **result})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/staging/generate-bulk")
def generate_bulk_staging():
    """Generate clean Staging models + _sources.yml + _stg.yml (supports Dedup, Soft Delete, Composite PK)."""
    engine = app_state.get_engine()
    conn = app_state.get_connection()
    if engine is None or conn is None:
        return jsonify({"error": "Vui lòng kết nối cơ sở dữ liệu trước khi tạo Staging."}), 400

    data: dict[str, Any] = request.get_json(silent=True) or {}
    schema = str(data.get("source_schema") or conn.get("source_schema") or "").strip()
    source_name = to_snake_case(str(data.get("source_name") or schema or "raw"))
    tables: list[Any] = list(data.get("tables") or [])
    if not tables:
        return jsonify({"error": "Vui lòng chọn ít nhất 1 bảng nguồn."}), 400

    stg_schema = str(data.get("staging_schema") or conn.get("staging_schema") or "analytics_stg")
    materialized = str(data.get("materialized") or "view")
    normalize_snake = bool(data.get("normalize_snake_case", True))
    add_pk_tests = bool(data.get("add_pk_tests", True))
    auto_dedup = bool(data.get("auto_dedup", False))
    detect_soft_delete = bool(data.get("detect_soft_delete", True))
    filter_deleted = bool(data.get("filter_deleted", False))

    project_dir = get_dbt_project_dir()
    created: list[dict[str, Any]] = []

    try:
        for item in tables:
            is_dict = isinstance(item, dict)
            tname = str(item.get("name") or item) if is_dict else str(item)
            meta = inspect_table(engine, conn["db_type"], schema, tname)
            cols = item.get("columns") if (is_dict and item.get("columns")) else meta["columns"]
            where_clause = str(item.get("where_clause") or "") if is_dict else ""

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
            col_names_low = {c["name"].lower(): c["name"] for c in cols if isinstance(c, dict) and c.get("name")}
            cdc_order = (
                [col_names_low["_ab_cdc_log_file"], col_names_low["_ab_cdc_log_pos"]]
                if ("_ab_cdc_log_file" in col_names_low and "_ab_cdc_log_pos" in col_names_low)
                else ""
            )
            if is_dict and item.get("dedup_keys"):
                dedup_keys = [str(x) for x in item["dedup_keys"] if str(x).strip()]
                dedup_order = item.get("dedup_order_by") or cdc_order or str(meta.get("suggested_date") or "")
            elif auto_dedup and pk_raw_list:
                dedup_keys = list(pk_raw_list)
                dedup_order = cdc_order or str(meta.get("suggested_date") or "")

            sd_col = ""
            if is_dict and item.get("soft_delete_column"):
                sd_col = str(item["soft_delete_column"])
            elif detect_soft_delete and meta.get("suggested_soft_delete"):
                sd_col = str(meta["suggested_soft_delete"])

            built = build_staging_sql(
                source_name=source_name,
                table_name=tname,
                columns=cols,
                db_type=conn["db_type"],
                staging_schema=stg_schema,
                materialized=materialized,
                where_clause=where_clause,
                normalize_snake_case=normalize_snake,
                dedup_keys=dedup_keys,
                dedup_order_by=dedup_order,
                soft_delete_column=sd_col,
                filter_deleted=bool(item.get("filter_deleted", filter_deleted)) if is_dict else filter_deleted,
            )

            pk_out_list = [
                (to_snake_case(p) if normalize_snake else p)
                for p in pk_raw_list
                if (to_snake_case(p) if normalize_snake else p) in built["output_columns"]
            ]
            saved = save_staging_model(
                project_dir=project_dir,
                source_name=source_name,
                source_schema=schema,
                table_name=tname,
                model_name=built["model_name"],
                sql=built["sql"],
                pk_columns=pk_out_list if add_pk_tests else [],
            )
            created.append({**saved, "sql": built["sql"], "columns": built["output_columns"]})

        return jsonify({"success": True, "created": created, "count": len(created)})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": sanitize_error(exc)}), 500


@bp.post("/dimension/preview")
def preview_dimension():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    _, dw_schema = _active_schemas()
    try:
        return jsonify({"success": True, **build_dimension_sql(**build_dim_kwargs(data, _active_db_type(), dw_schema))})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/dimension/save")
def save_dimension():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    _, dw_schema = _active_schemas()
    try:
        res = build_dimension_sql(**build_dim_kwargs(data, _active_db_type(), dw_schema))
        saved = save_dimension_model(
            project_dir=get_dbt_project_dir(),
            model_name=res["model_name"],
            surrogate_key=res["surrogate_key"],
            business_keys=res["business_keys"],
            include_unknown_row=res["include_unknown_row"],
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
            business_keys=res["business_keys"],
            sql=res["sql"],
            description="Bảng chiều thời gian chuẩn (dim_date)",
        )
        return jsonify({"success": True, **res, **saved})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/fact/preview")
def preview_fact():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    _, dw_schema = _active_schemas()
    try:
        return jsonify({"success": True, **build_fact_sql(**build_fact_kwargs(data, _active_db_type(), dw_schema))})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.post("/fact/save")
def save_fact():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    _, dw_schema = _active_schemas()
    try:
        res = build_fact_sql(**build_fact_kwargs(data, _active_db_type(), dw_schema))
        saved = save_fact_model(
            project_dir=get_dbt_project_dir(),
            model_name=res["model_name"],
            grain_columns=res["grain_columns"],
            sql=res["sql"],
        )
        return jsonify({"success": True, **res, **saved})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.get("/suggest-joins")
def suggest_joins():
    """Auto-suggest standard FK AND Polymorphic Dimension lookups for a Staging model."""
    stg_name = (request.args.get("staging_model") or "").strip()
    sec_name = (request.args.get("join_model") or "").strip()
    result = suggest_dim_lookups(
        project_dir=get_dbt_project_dir(),
        db_type=_active_db_type(),
        engine=app_state.get_engine(),
        stg_name=stg_name,
        sec_name=sec_name,
    )
    return jsonify(result)
