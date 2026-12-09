"""Screen 1 API — Sources: database connections, schema browsing, and live data preview."""

from __future__ import annotations

import os
from typing import Any

from flask import Blueprint, jsonify, request
from sqlalchemy.exc import NoSuchTableError

from backend.adapters.db_inspector import (
    create_db_engine,
    inspect_table,
    list_schemas,
    list_tables,
    preview_table,
    test_engine,
)
from backend.adapters.dialects import DIALECTS, get_dialect, write_dbt_profile
from backend.config import (
    app_state,
    get_dbt_profiles_dir,
    load_saved_profiles,
    save_profile_meta,
)
from backend.security import sanitize_error, validate_identifier

bp = Blueprint("sources", __name__, url_prefix="/api/sources")


def _check_dbt_adapter(db_type: str) -> str:
    """Return execution mode available for this DB type ('native_dbt' or 'builtin_dag')."""
    if db_type == "postgres":
        try:
            import dbt.adapters.postgres  # noqa: F401
            return "native_dbt"
        except Exception:
            return "builtin_dag"
    if db_type == "mysql":
        try:
            import dbt.adapters.mysql  # noqa: F401
            return "native_dbt"
        except Exception:
            return "builtin_dag"
    return "builtin_dag"


@bp.get("/status")
def get_status():
    conn = app_state.public_connection()
    return jsonify(
        {
            "connected": conn is not None,
            "connection": conn,
            "dialects": [
                {"key": d.key, "label": d.label, "default_port": d.default_port}
                for d in DIALECTS.values()
            ],
            "saved_profiles": load_saved_profiles(),
        }
    )


@bp.post("/connect")
def connect():
    data: dict[str, Any] = request.get_json(silent=True) or {}
    try:
        spec = get_dialect(str(data.get("db_type", "postgres")))
        host = str(data.get("host") or "127.0.0.1").strip()
        port = int(data.get("port") or spec.default_port)
        database = str(data.get("database") or "").strip()
        user = str(data.get("user") or "").strip()
        password = str(data.get("password") or "")
        if not database or not user:
            return jsonify({"error": "Vui lòng nhập đầy đủ Tên Database và Tên đăng nhập."}), 400

        target_schema = str(data.get("target_schema") or "analytics_dw").strip()
        validate_identifier(target_schema, "target_schema")
        staging_schema = str(data.get("staging_schema") or "analytics_stg").strip()
        validate_identifier(staging_schema, "staging_schema")

        cfg = {
            "db_type": spec.key,
            "host": host,
            "port": port,
            "database": database,
            "user": user,
            "password": password,
            "staging_schema": staging_schema,
            "target_schema": target_schema,
        }
        engine = create_db_engine(cfg)
        info = test_engine(engine, spec.key)
        schemas = info["schemas"]

        default_src = str(data.get("source_schema") or "").strip()
        if not default_src or default_src not in schemas:
            default_src = _pick_default_source_schema(schemas, database, spec.key)
        cfg["source_schema"] = default_src
        cfg["version"] = info["version"]
        cfg["latency_ms"] = info["latency_ms"]
        cfg["execution_mode"] = _check_dbt_adapter(spec.key)

        write_dbt_profile(get_dbt_profiles_dir(), cfg)
        app_state.set_connection(engine, cfg)
        if data.get("save_profile", True):
            save_profile_meta({**cfg, "profile_name": data.get("profile_name")})

        return jsonify(
            {
                "success": True,
                "connection": app_state.public_connection(),
                "schemas": schemas,
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Không thể kết nối cơ sở dữ liệu: {sanitize_error(exc)}"}), 400


@bp.post("/disconnect")
def disconnect():
    app_state.clear_connection()
    return jsonify({"success": True})


@bp.post("/quick-demo")
def quick_demo():
    """1-click connect to local Docker test DB (PostgreSQL or MySQL) for instant exploration."""
    data = request.get_json(silent=True) or {}
    which = str(data.get("db_type") or "postgres").lower()
    if which == "mysql":
        preset = {
            "db_type": "mysql",
            "host": os.environ.get("DIMFACT_DEMO_MYSQL_HOST", "127.0.0.1"),
            "port": int(os.environ.get("DIMFACT_DEMO_MYSQL_PORT", "3309")),
            "database": "shop_analytics",
            "user": "dimfact_v2",
            "password": os.environ.get("DIMFACT_DEMO_MYSQL_PASSWORD", "dimfact_v2_dev"),
            "source_schema": "shop_analytics",
            "staging_schema": "analytics_stg",
            "target_schema": "analytics_dw",
            "profile_name": "Demo MySQL 8 (Shop)",
        }
    else:
        preset = {
            "db_type": "postgres",
            "host": os.environ.get("DIMFACT_DEMO_PG_HOST", "127.0.0.1"),
            "port": int(os.environ.get("DIMFACT_DEMO_PG_PORT", "5440")),
            "database": "shop_analytics",
            "user": "dimfact_v2",
            "password": os.environ.get("DIMFACT_DEMO_PG_PASSWORD", "dimfact_v2_dev"),
            "source_schema": "raw_shop",
            "staging_schema": "analytics_stg",
            "target_schema": "analytics_dw",
            "profile_name": "Demo PostgreSQL 15 (Shop)",
        }
    try:
        engine = create_db_engine(preset)
        info = test_engine(engine, preset["db_type"])
        preset["version"] = info["version"]
        preset["latency_ms"] = info["latency_ms"]
        preset["execution_mode"] = _check_dbt_adapter(preset["db_type"])
        write_dbt_profile(get_dbt_profiles_dir(), preset)
        app_state.set_connection(engine, preset)
        save_profile_meta(preset)
        return jsonify(
            {
                "success": True,
                "connection": app_state.public_connection(),
                "schemas": info["schemas"],
            }
        )
    except Exception as exc:
        return jsonify(
            {
                "error": (
                    f"Không kết nối được DB Demo ({which}). Hãy đảm bảo đã chạy "
                    f"'docker compose -f docker-compose.v2-test.yml up -d'. Chi tiết: {sanitize_error(exc)}"
                )
            }
        ), 400


@bp.get("/schemas")
def get_schemas():
    engine, conn = _require_conn()
    if engine is None or conn is None:
        return jsonify({"error": "Chưa kết nối cơ sở dữ liệu."}), 400
    try:
        return jsonify({"schemas": list_schemas(engine, conn["db_type"])})
    except Exception as exc:
        return jsonify({"error": sanitize_error(exc)}), 500


@bp.get("/tables")
def get_tables():
    engine, conn = _require_conn()
    if engine is None or conn is None:
        return jsonify({"error": "Chưa kết nối cơ sở dữ liệu."}), 400
    schema = (request.args.get("schema") or conn.get("source_schema") or "").strip()
    try:
        tables = list_tables(engine, conn["db_type"], schema)
        return jsonify({"schema": schema, "tables": tables})
    except NoSuchTableError:
        return jsonify({"error": f"Không tìm thấy bảng '{schema}.{table}'."}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": sanitize_error(exc)}), 500


@bp.get("/table-detail")
def get_table_detail():
    engine, conn = _require_conn()
    if engine is None or conn is None:
        return jsonify({"error": "Chưa kết nối cơ sở dữ liệu."}), 400
    schema = (request.args.get("schema") or conn.get("source_schema") or "").strip()
    table = (request.args.get("table") or "").strip()
    limit = int(request.args.get("limit") or 10)
    try:
        meta = inspect_table(engine, conn["db_type"], schema, table)
        preview = preview_table(engine, conn["db_type"], schema, table, limit=limit)
        return jsonify({**meta, "preview": preview})
    except NoSuchTableError:
        return jsonify({"error": f"Không tìm thấy bảng '{schema}.{table}'."}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": sanitize_error(exc)}), 500


def _require_conn():
    return app_state.get_engine(), app_state.get_connection()


def _pick_default_source_schema(schemas: list[str], database: str, db_type: str) -> str:
    if db_type == "mysql" and database in schemas:
        return database
    for candidate in ("raw_shop", "raw", "public", database):
        if candidate in schemas:
            return candidate
    return schemas[0] if schemas else ("public" if db_type == "postgres" else database)
