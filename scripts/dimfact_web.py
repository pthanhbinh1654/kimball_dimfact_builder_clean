import os
import re
import shlex
import sys
import shutil
import tempfile
from pathlib import Path
from subprocess import run, PIPE, Popen, STDOUT
from uuid import uuid4
from datetime import datetime

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import traceback
import json as _agent_json
import time as _agent_time
import yaml

# Make sure dwgen is importable
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

# Ensure current interpreter's bin/Scripts dir is on PATH so child `dbt` calls resolve inside .venv
_PY_BIN_DIR = str(Path(sys.executable).resolve().parent)
if _PY_BIN_DIR and _PY_BIN_DIR not in os.environ.get("PATH", "").split(os.pathsep):
    os.environ["PATH"] = _PY_BIN_DIR + os.pathsep + os.environ.get("PATH", "")

from dimfact_service import (
    DatabaseService,
    DbConfig,
    load_config_from_file,
    load_config_from_dict,
    list_databases_remote,
)

# DWGen generators & validator
from dwgen.generator.staging import StagingGenerator, SYSTEM_COLUMN_PATTERNS
from dwgen.generator.dimension import DimensionGenerator, _raw_table_name
from dwgen.generator.fact import FactGenerator
from dwgen.validator.engine import ValidationEngine

# Initialize Flask app with localhost-scoped CORS by default
app = Flask(__name__)
_cors_origins_env = os.environ.get("DIMFACT_CORS_ORIGINS", "").strip()
_cors_origins = (
    [o.strip() for o in _cors_origins_env.split(",") if o.strip()]
    if _cors_origins_env
    else [
        "http://127.0.0.1:5050",
        "http://localhost:5050",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]
)
CORS(app, origins=_cors_origins)

# DWGen singletons
_dim_generator = DimensionGenerator()
_fact_generator = FactGenerator()
_staging_generator = StagingGenerator()

# Global state
db_service: DatabaseService | None = None
current_config: DbConfig | None = None

# Per-context schema config (staging, dimension, fact) — mỗi chức năng có đầu vào/đầu ra riêng
_schema_config_by_context: dict[str, dict] = {}
_current_run_kind: str = ""  # staging|dimension|fact — cho _ensure_dbt_sources_complete

# Pipeline run state (in-memory, keyed by run_id)
_pipeline_runs: dict[str, dict] = {}

# Paths (SCRIPT_DIR already defined above)
PROJECT_ROOT = SCRIPT_DIR.parent
WEB_DIR = PROJECT_ROOT / "web"
VUE_DIST = WEB_DIR / "dist"  # Vue production build output
CONFIG_DIR = PROJECT_ROOT / "config"
MODELS_DIR = PROJECT_ROOT / "models"
DIM_DIR = MODELS_DIR / "dimensions"
FACT_DIR = MODELS_DIR / "facts"

_DEFAULT_PIPELINE_SCHEMAS = {
    "raw_schema": "raw",
    "staging_schema": "staging",
    "dim_schema": "dim",
    "fact_schema": "fact",
    # Keep empty by default; resolve from dbt_project.yml vars first.
    "metadata_schema": "",
}


def _load_project_schema_vars() -> dict[str, str]:
    """Read central schema config (raw/staging/dim/fact/metadata) from dbt_project.yml vars."""
    out = dict(_DEFAULT_PIPELINE_SCHEMAS)
    try:
        data = yaml.safe_load((PROJECT_ROOT / "dbt_project.yml").read_text(encoding="utf-8")) or {}
        vars_obj = data.get("vars") if isinstance(data, dict) else {}
        if isinstance(vars_obj, dict):
            for k in out.keys():
                v = vars_obj.get(k)
                if isinstance(v, str) and v.strip():
                    out[k] = v.strip()
            # Backward-compat: if only input/output exists, reuse them.
            in_s = vars_obj.get("input_schema")
            out_s = vars_obj.get("output_schema")
            if (not out.get("staging_schema")) and isinstance(in_s, str) and in_s.strip():
                out["staging_schema"] = in_s.strip()
            if (not out.get("dim_schema")) and isinstance(out_s, str) and out_s.strip():
                out["dim_schema"] = out_s.strip()
    except Exception:
        pass
    return out


def _build_dbt_vars(
    context: str,
    cfg: dict | None = None,
    req_schema: str | None = None,
    req_source_schema: str | None = None,
    batch_id: str | None = None,
    run_id: str | None = None,
    extra: dict | None = None,
) -> dict:
    """Build unified dbt vars across run/test/compile/pipeline."""
    schemas = _load_project_schema_vars()
    ctx = (context or "staging").strip().lower()
    cfg = cfg or {}
    stg_saved = _schema_config_by_context.get("staging") or {}
    dim_saved = _schema_config_by_context.get("dimension") or {}
    fact_saved = _schema_config_by_context.get("fact") or {}

    # raw_schema chỉ đại diện schema RAW vật lý.
    # Với dim/fact, ưu tiên schema staging/dim đã cấu hình theo context thay vì schema cứng cũ trong dbt_project.yml.
    raw_schema = (stg_saved.get("source_schema") or schemas["raw_schema"]).strip()
    if ctx == "staging":
        # Staging cho phép override schema nguồn RAW từ request/UI.
        raw_schema = (req_source_schema or cfg.get("source_schema") or raw_schema).strip()
        staging_schema = (req_schema or cfg.get("schema") or stg_saved.get("schema") or schemas["staging_schema"]).strip()
        dim_schema = (dim_saved.get("schema") or schemas["dim_schema"]).strip()
        fact_schema = (fact_saved.get("schema") or schemas["fact_schema"]).strip()
        input_schema = staging_schema
        output_schema = dim_schema
    elif ctx == "dimension":
        # Dimension đọc từ staging schema do user chọn ở UI (nếu có).
        staging_schema = (req_source_schema or cfg.get("source_schema") or stg_saved.get("schema") or schemas["staging_schema"]).strip()
        dim_schema = (req_schema or cfg.get("schema") or dim_saved.get("schema") or schemas["dim_schema"]).strip()
        fact_schema = (fact_saved.get("schema") or schemas["fact_schema"]).strip()
        input_schema = staging_schema
        output_schema = dim_schema
    else:  # fact
        staging_schema = (stg_saved.get("schema") or dim_saved.get("source_schema") or req_source_schema or schemas["staging_schema"]).strip()
        dim_schema = (dim_saved.get("schema") or req_source_schema or cfg.get("source_schema") or schemas["dim_schema"]).strip()
        fact_schema = (req_schema or cfg.get("schema") or fact_saved.get("schema") or schemas["fact_schema"]).strip()
        input_schema = dim_schema
        output_schema = fact_schema

    metadata_schema = (
        cfg.get("metadata_schema")
        or (schemas.get("metadata_schema") if isinstance(schemas.get("metadata_schema"), str) and schemas.get("metadata_schema").strip() else None)
        or (current_config.metadata_schema if current_config else None)
        or ((output_schema or "dimfact") + "_meta")
    )
    vars_obj = {
        "raw_schema": raw_schema,
        "staging_schema": staging_schema,
        "dim_schema": dim_schema,
        "fact_schema": fact_schema,
        # Backward-compat vars used by current templates/macros.
        "input_schema": input_schema,
        "output_schema": output_schema,
        "metadata_schema": metadata_schema,
    }
    if batch_id:
        vars_obj["batch_id"] = batch_id
    if run_id:
        vars_obj["run_id"] = run_id
    if extra:
        vars_obj.update(extra)
    return vars_obj


def _slug_model_name(name: str) -> str:
    """Safe dbt model identifier for runtime temporary files."""
    if not name:
        return "model"
    return re.sub(r"[^a-zA-Z0-9_]", "_", name)


def _with_alias_config(sql: str, alias: str) -> str:
    """Prefix SQL model text with alias config."""
    safe_alias = (alias or "").replace("'", "''")
    return "{{ config(alias='" + safe_alias + "') }}\n" + (sql or "")


def _backup_text_file(path: Path) -> tuple[bool, str]:
    """Return (existed, content) for later restoration."""
    if path.exists():
        try:
            return True, path.read_text(encoding="utf-8")
        except Exception:
            return True, ""
    return False, ""


def _restore_text_file(path: Path, existed: bool, content: str) -> None:
    """Restore file to previous state after temporary mutation."""
    try:
        if existed:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        elif path.exists():
            path.unlink()
    except Exception:
        pass


def _build_temp_profile_dir() -> tempfile.TemporaryDirectory:
    """Create temporary DBT profile directory (no persistent ~/.dbt writes)."""
    import yaml as _yaml

    if current_config is None:
        raise RuntimeError("No active database config")

    tmp_dir = tempfile.TemporaryDirectory(prefix="dimfact_dbt_profile_")
    profile_path = Path(tmp_dir.name) / "profiles.yml"

    dbtype = current_config.dbtype
    if dbtype == "mysql":
        dev_cfg = {
            "type": "mysql",
            "server": current_config.host,
            "port": current_config.port,
            "username": current_config.user,
            "password": current_config.password,
            "schema": current_config.schema or current_config.database,
            "threads": 1,
        }
    elif dbtype == "postgres":
        dev_cfg = {
            "type": "postgres",
            "host": current_config.host,
            "port": current_config.port,
            "user": current_config.user,
            "password": current_config.password,
            "dbname": current_config.database,
            "schema": current_config.schema,
            "threads": 4,
        }
    else:
        dev_cfg = {
            "type": dbtype,
            "host": current_config.host,
            "port": current_config.port,
            "user": current_config.user,
            "password": current_config.password,
            "dbname": current_config.database,
            "schema": current_config.schema,
            "threads": 4,
        }

    profile = {"dimfact_profile": {"target": "dev", "outputs": {"dev": dev_cfg}}}
    profile_path.write_text(_yaml.dump(profile, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return tmp_dir

def _pg_quote_ident(name: str) -> str:
    return '"' + (name or "").replace('"', '""') + '"'


# ============================================================================
# API Endpoints
# ============================================================================

@app.route("/")
def index():
    """Serve the Vue SPA index.html (production build)."""
    if VUE_DIST.exists() and (VUE_DIST / "index.html").exists():
        return send_from_directory(VUE_DIST, "index.html")
    return jsonify({"error": "Frontend bundle not built. Run: cd web && npm run build"}), 503


@app.route("/<path:path>")
def serve_static(path):
    """Serve static files from Vue dist, returning JSON 404 for unknown /api/* routes."""
    if path.startswith("api/") or path == "api":
        return jsonify({"error": f"API endpoint not found: /{path}"}), 404
    if VUE_DIST.exists():
        candidate = (VUE_DIST / path).resolve()
        try:
            candidate.relative_to(VUE_DIST.resolve())
            if candidate.is_file():
                return send_from_directory(VUE_DIST, path)
        except ValueError:
            pass
        if (VUE_DIST / "index.html").exists():
            return send_from_directory(VUE_DIST, "index.html")
    return jsonify({"error": "Frontend bundle not built. Run: cd web && npm run build"}), 503


@app.route("/api/config/default", methods=["GET"])
def get_default_config():
    """Return the server's default config directory and available config files"""
    configs = []
    if CONFIG_DIR.is_dir():
        all_cfgs = [
            {"name": f.name, "path": str(f)}
            for f in sorted(CONFIG_DIR.iterdir())
            if f.suffix.lower() in (".yml", ".yaml")
            and not f.name.startswith(".")
            and "example" not in f.name.lower()  # loại file example ra khỏi danh sách chính
        ]
        example_cfgs = [
            {"name": f.name, "path": str(f)}
            for f in sorted(CONFIG_DIR.iterdir())
            if f.suffix.lower() in (".yml", ".yaml")
            and not f.name.startswith(".")
            and "example" in f.name.lower()
        ]
        # Ưu tiên file thật (không phải example), example chỉ hiện khi không có file nào khác
        configs = all_cfgs if all_cfgs else example_cfgs
    return jsonify({
        "success": True,
        "config_dir": str(CONFIG_DIR),
        "configs": configs,
    })


@app.route("/api/health", methods=["GET"])
def health_check():
    """Health check endpoint"""
    return jsonify({"status": "ok", "message": "Dimfact API is running"})


@app.route("/api/browse", methods=["GET"])
def browse_files():
    """Browse directories inside CONFIG_DIR to find config files (.yml/.yaml)."""
    dir_path = request.args.get("path", str(CONFIG_DIR))
    config_root = CONFIG_DIR.resolve()
    try:
        p = Path(dir_path).resolve()
        if not p.is_dir():
            p = p.parent
        try:
            p.relative_to(config_root)
        except ValueError:
            return jsonify({"success": False, "error": "Truy cập thư mục ngoài config/ không được phép"}), 400

        items = []
        for entry in sorted(p.iterdir()):
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                items.append({"name": entry.name, "path": str(entry), "type": "dir"})
            elif entry.suffix.lower() in (".yml", ".yaml"):
                items.append({"name": entry.name, "path": str(entry), "type": "file"})

        parent_path = str(p.parent) if p != config_root else None
        return jsonify({
            "success": True,
            "current": str(p),
            "parent": parent_path,
            "items": items,
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/connect", methods=["POST"])
def connect_database():
    """Connect to database"""
    global db_service, current_config, _schema_config_by_context

    try:
        data = request.json or {}

        # Load config from request or file (confined strictly to CONFIG_DIR)
        if "config_file" in data:
            raw_cfg = str(data["config_file"] or "").strip()
            config_path = Path(raw_cfg)
            if not config_path.is_absolute():
                config_path = CONFIG_DIR / config_path
            resolved_cfg = config_path.resolve()
            try:
                resolved_cfg.relative_to(CONFIG_DIR.resolve())
            except ValueError:
                return jsonify({"success": False, "error": "config_file phải nằm trong thư mục config/"}), 400
            current_config = load_config_from_file(resolved_cfg)
        else:
            current_config = load_config_from_dict(data)
        
        # Create service and connect
        db_service = DatabaseService(current_config)
        db_service.connect()
        
        # Init per-context config: staging đọc raw→staging; dimension/fact đọc staging→target
        _schema_config_by_context.clear()
        target = current_config.schema or ""
        raw = current_config.source_schema or current_config.schema or ""
        staging_schema = current_config.schema or ""  # staging ghi vào đây
        _schema_config_by_context["staging"] = {"schema": staging_schema, "source_schema": raw}
        for ctx in ("dimension", "fact"):
            _schema_config_by_context[ctx] = {
                "schema": target,
                "source_schema": staging_schema or raw,  # đọc stg_* từ staging
            }

        # Get table count
        tables = db_service.list_tables()

        return jsonify({
            "success": True,
            "message": f"Connected successfully! Found {len(tables)} tables.",
            "config": {
                "dbtype": current_config.dbtype,
                "host": current_config.host,
                "port": current_config.port,
                "user": current_config.user,
                "database": current_config.database,
                "schema": current_config.schema,
                "source_schema": current_config.source_schema or current_config.schema,
                "metadata_schema": current_config.metadata_schema or ((current_config.schema or "dimfact") + "_meta"),
                "configs": dict(_schema_config_by_context),
            },
            "table_count": len(tables),
        })
        
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc(),
        }), 400


@app.route("/api/disconnect", methods=["POST"])
def disconnect_database():
    """Disconnect from database"""
    global db_service
    
    if db_service:
        db_service.disconnect()
        db_service = None
    
    return jsonify({"success": True, "message": "Disconnected"})


@app.route("/api/connect/reuse", methods=["POST"])
def reconnect_database():
    """Tái kết nối bằng cấu hình hiện tại (dùng cho nút Reconnect trong Debug panel)."""
    global db_service, current_config
    if not current_config:
        return jsonify({"success": False, "error": "Không có cấu hình kết nối nào đang lưu. Hãy kết nối lại từ màn hình Connection."}), 400
    try:
        if db_service:
            try:
                db_service.disconnect()
            except Exception:
                pass
        db_service = DatabaseService(current_config)
        db_service.connect()
        tables = db_service.list_tables()
        return jsonify({
            "success": True,
            "message": f"Đã kết nối lại thành công. Tìm thấy {len(tables)} bảng.",
            "config": {
                "schema": current_config.schema,
                "source_schema": current_config.source_schema or current_config.schema,
                "dbtype": current_config.dbtype,
            },
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/connection/status", methods=["GET"])
def get_connection_status():
    """Trả về trạng thái kết nối và cấu hình hiện tại (schema, source_schema)"""
    global db_service, current_config, _schema_config_by_context
    
    if not db_service or not current_config:
        return jsonify({
            "success": True,
            "connected": False,
            "config": None,
        })
    
    return jsonify({
        "success": True,
        "connected": True,
        "config": {
            "schema": current_config.schema,
            "source_schema": current_config.source_schema or current_config.schema,
            "dbtype": current_config.dbtype,
            "host": current_config.host,
            "port": current_config.port,
            "database": current_config.database,
            "user": current_config.user,
        },
        "configs": dict(_schema_config_by_context),
    })


@app.route("/api/schemas", methods=["GET"])
def get_schemas():
    """Lấy danh sách schema từ DB (để chọn đích đầu ra / nguồn)"""
    if not db_service:
        return jsonify({"success": False, "error": "Chưa kết nối database"}), 400
    
    try:
        schemas = db_service.list_schemas()
        return jsonify({"success": True, "schemas": schemas})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


def _get_config_for_context(context: str | None) -> dict:
    """Lấy schema/source_schema cho context; fallback current_config nếu không có."""
    if context and context in _schema_config_by_context:
        return _schema_config_by_context[context]
    if current_config:
        return {
            "schema": current_config.schema or "",
            "source_schema": current_config.source_schema or current_config.schema or "",
        }
    return {"schema": "", "source_schema": ""}


@app.route("/api/connection/output-config", methods=["GET"])
def get_output_config():
    """Lấy schema config theo context (staging|dimension|fact)."""
    global current_config, _schema_config_by_context
    if not current_config:
        return jsonify({"config": {}, "configs": {}}), 200
    context = (request.args.get("context") or "").strip()
    if context:
        cfg = _get_config_for_context(context)
        return jsonify({"config": cfg, "configs": dict(_schema_config_by_context)})
    # Trả tất cả configs + default từ current_config
    configs = dict(_schema_config_by_context)
    default = {"schema": current_config.schema or "", "source_schema": current_config.source_schema or current_config.schema or ""}
    return jsonify({"config": default, "configs": configs})


@app.route("/api/connection/output-config", methods=["PATCH"])
def update_output_config():
    """Cập nhật schema đích và schema nguồn — theo context (staging|dimension|fact) hoặc global."""
    global db_service, current_config, _schema_config_by_context

    if not current_config:
        return jsonify({"success": False, "error": "Chưa kết nối database"}), 400

    data = request.json or {}
    schema = data.get("schema")
    source_schema = data.get("source_schema")
    context = (data.get("context") or "").strip()

    if context:
        # Lưu theo context
        if context not in _schema_config_by_context:
            _schema_config_by_context[context] = {}
        if schema is not None:
            _schema_config_by_context[context]["schema"] = str(schema)
        if source_schema is not None:
            _schema_config_by_context[context]["source_schema"] = str(source_schema).strip() if str(source_schema).strip() else ""
    else:
        # Global (giữ tương thích)
        if schema is not None:
            current_config.schema = str(schema)
        if source_schema is not None:
            current_config.source_schema = str(source_schema).strip() if str(source_schema).strip() else None

    try:
        _invalidate_schema_cache()
    except Exception:
        pass

    # Khi không có context: Postgres search_path
    if not context and db_service and current_config.dbtype == "postgres" and schema:
        if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", str(schema)):
            try:
                db_service._execute(f"SET search_path TO {schema}")
            except Exception:
                pass

    cfg = _get_config_for_context(context) if context else {"schema": current_config.schema or "", "source_schema": current_config.source_schema or current_config.schema or ""}
    table_count = 0
    if db_service and cfg.get("source_schema"):
        try:
            tables = db_service.list_tables(schema_override=cfg["source_schema"])
            table_count = len(tables)
        except Exception:
            pass

    return jsonify({
        "success": True,
        "config": cfg,
        "configs": dict(_schema_config_by_context),
        "table_count": table_count,
    })


def _current_db_type() -> str:
    """Return the database dialect from the active connection config."""
    return (current_config.dbtype if current_config else "postgres")


def _apply_output_config_from_request(data: dict) -> None:
    """Áp dụng schema/source_schema từ request vào current_config (dùng cho mọi thao tác)."""
    global current_config, db_service
    if not data or not current_config:
        return
    prev_schema = current_config.schema
    prev_source_schema = current_config.source_schema
    schema = data.get("schema")
    source_schema = data.get("source_schema")
    if schema is not None and str(schema).strip():
        current_config.schema = str(schema).strip()
    if source_schema is not None:
        current_config.source_schema = str(source_schema).strip() or None
    if current_config.schema != prev_schema or current_config.source_schema != prev_source_schema:
        try:
            _invalidate_schema_cache()
        except Exception:
            pass
    if db_service and current_config.dbtype == "postgres" and schema:
        if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", current_config.schema or ""):
            try:
                db_service._execute(f"SET search_path TO {current_config.schema}")
            except Exception:
                pass


@app.route("/api/tables", methods=["GET"])
def get_tables():
    """Get list of all tables. ?context=staging|dimension|fact dùng schema nguồn của context đó."""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400

    try:
        req_schema = request.args.get("schema")
        context = (request.args.get("context") or "").strip()
        include_target = request.args.get("include_target") == "1"

        if req_schema:
            tables = db_service.list_tables(schema_override=req_schema)
        elif context:
            cfg = _get_config_for_context(context)
            src = cfg.get("source_schema") or cfg.get("schema")
            if context == "fact":
                # Fact builder: chỉ đọc metadata từ schema nguồn; schema đích chỉ để ghi model.
                tables = db_service.list_tables(schema_override=src) if src else db_service.list_tables()
            else:
                tables = db_service.list_tables(schema_override=src) if src else db_service.list_tables()
                if include_target:
                    tgt = cfg.get("schema")
                    if tgt and tgt != src:
                        try:
                            target_tables = db_service.list_tables(schema_override=tgt)
                            tables = list(sorted(set(tables + target_tables)))
                        except Exception:
                            pass
        else:
            tables = db_service.list_tables()
            if include_target and current_config and current_config.schema and current_config.source_schema and current_config.schema != current_config.source_schema:
                try:
                    target_tables = db_service.list_tables(schema_override=current_config.schema)
                    tables = list(sorted(set(tables + target_tables)))
                except Exception:
                    pass
        return jsonify({"success": True, "tables": tables})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/tables/<table_name>/columns", methods=["GET"])
def get_table_columns(table_name):
    """Get columns for a specific table. ?context=staging|dimension|fact dùng source_schema của context."""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400
    
    try:
        context = (request.args.get("context") or "").strip()
        schema_override = _schema_override_for_context_table(context, table_name) if context else None
        columns = db_service.list_columns(table_name, schema_override=schema_override)
        return jsonify({
            "success": True,
            "table": table_name,
            "columns": [{"name": col[0], "type": col[1]} for col in columns],
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/tables/<table_name>/pk", methods=["GET"])
def get_table_pk(table_name):
    """Get primary key columns for a table. ?context=staging|dimension|fact dùng source_schema của context."""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400
    
    try:
        context = (request.args.get("context") or "").strip()
        schema_override = _schema_override_for_context_table(context, table_name) if context else None
        pk_columns = db_service.get_pk_columns(table_name, schema_override=schema_override)
        return jsonify({
            "success": True,
            "table": table_name,
            "pk_columns": pk_columns,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/tables/<table_name>/fk", methods=["GET"])
def get_table_fk(table_name):
    """Get foreign key columns for a table. ?context=staging|dimension|fact dùng source_schema."""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400
    try:
        context = (request.args.get("context") or "").strip()
        schema_override = _schema_override_for_context_table(context, table_name) if context else None
        fk_columns = db_service.get_fk_columns(table_name, schema_override=schema_override)
        return jsonify({"success": True, "table": table_name, "fk_columns": fk_columns})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Simple TTL schema cache ──────────────────────────────────────────────────
_schema_cache: dict[str, tuple[float, list]] = {}
_SCHEMA_CACHE_TTL = 30  # seconds

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

def _cached_list_columns(table_name: str, schema_override: str | None = None) -> list:
    """Return list_columns result with TTL caching."""
    schema_key = (schema_override or "").strip()
    key = f"cols:{schema_key}:{table_name}"
    entry = _schema_cache.get(key)
    if entry and (_agent_time.time() - entry[0]) < _SCHEMA_CACHE_TTL:
        return entry[1]
    result = db_service.list_columns(table_name, schema_override=schema_override)  # type: ignore[union-attr]
    _schema_cache[key] = (_agent_time.time(), result)
    return result

def _invalidate_schema_cache():
    _schema_cache.clear()


def _safe_ident(name: str) -> str:
    """Validate SQL identifier to prevent injection in dynamic SQL snippets."""
    if not name or not _SAFE_IDENT_RE.match(name):
        raise ValueError(f"Invalid identifier: {name}")
    return name


def _quoted_ident(name: str) -> str:
    """Return safely quoted identifier for current database dialect."""
    safe = _safe_ident(name)
    if _current_db_type() == "mysql":
        return f"`{safe}`"
    return f'"{safe}"'


def _safe_rel_name(table_name: str, schema_override: str | None = None) -> str:
    """Build safe relation name (schema.table or table)."""
    t = _quoted_ident(table_name)
    if schema_override and schema_override.strip():
        s = _quoted_ident(schema_override.strip())
        return f"{s}.{t}"
    return t


def _schema_override_for_context_table(context: str, table_name: str) -> str | None:
    """
    Resolve schema by UI context + table prefix.
    Fact builder can read both stg_* and dim_* as source inputs.
    """
    ctx = (context or "").strip()
    t = (table_name or "").strip().lower()
    if not ctx:
        return None
    cfg = _get_config_for_context(ctx)
    src = (cfg.get("source_schema") or cfg.get("schema") or "").strip() or None
    tgt = (cfg.get("schema") or "").strip() or None

    if ctx == "fact":
        # Fact builder đọc source từ schema nguồn; đích chỉ chứa kết quả fact.
        if t.startswith("fact_"):
            return tgt or src
        return src or tgt

    if t.startswith(("dim_", "fact_")):
        return tgt or src
    return src or tgt


def _safe_sql_literal(value: str) -> str:
    """Escape SQL literal for LIKE/filter use cases (PostgreSQL & MySQL safe)."""
    return (value or "").replace("\\", "\\\\").replace("'", "''")


def _cast_text_expr(col_name: str) -> str:
    """Return DB-specific expression to cast a column to text."""
    c = _quoted_ident(col_name)
    db_type = _current_db_type()
    if db_type == "mysql":
        return f"CAST({c} AS CHAR)"
    if db_type == "sqlserver":
        return f"CAST({c} AS NVARCHAR(MAX))"
    return f"CAST({c} AS TEXT)"


def _random_order_expr() -> str:
    """Return DB-specific random ordering function."""
    db_type = _current_db_type()
    if db_type == "mysql":
        return "RAND()"
    if db_type == "sqlserver":
        return "NEWID()"
    return "RANDOM()"


def _is_numeric_dtype(dtype: str) -> bool:
    d = (dtype or "").lower()
    return any(k in d for k in ("int", "numeric", "decimal", "float", "double", "real", "number"))


@app.route("/api/tables/<table_name>/sample", methods=["GET"])
def get_table_sample(table_name):
    """Return sample rows with optional filter/sort/search/pagination (§4.2 enhanced)."""
    if not db_service:
        return jsonify({"error": "Not connected"}), 400
    try:
        limit = min(max(int(request.args.get("limit", 10)), 1), 200)
        offset = max(int(request.args.get("offset", 0)), 0)
        search = (request.args.get("search") or "").strip()
        filter_col = (request.args.get("filter_col") or "").strip()
        filter_val = request.args.get("filter_val")
        sort_col = (request.args.get("sort_col") or "").strip()
        sort_dir = (request.args.get("sort_dir") or "asc").strip().lower()
        sample_mode = (request.args.get("sample") or "").strip().lower()  # random|empty
        selected_cols_arg = (request.args.get("columns") or "").strip()

        schema_override = (request.args.get("schema") or "").strip() or _resolve_table_schema(table_name)
        rel = _safe_rel_name(table_name, schema_override)
        cols_raw = _cached_list_columns(table_name, schema_override)
        col_names = [c[0] for c in cols_raw]

        # Projection (column sampling)
        if selected_cols_arg:
            requested = [c.strip() for c in selected_cols_arg.split(",") if c.strip()]
            selected_cols = [c for c in requested if c in col_names]
            if not selected_cols:
                selected_cols = col_names
        else:
            selected_cols = col_names

        where_clauses: list[str] = []

        # Single-column filter
        if filter_col and filter_col in col_names and filter_val is not None:
            lit = _safe_sql_literal(str(filter_val))
            where_clauses.append(f"{_cast_text_expr(filter_col)} LIKE '%{lit}%'")

        # Global search across selected columns
        if search:
            lit = _safe_sql_literal(search)
            search_exprs = [f"{_cast_text_expr(c)} LIKE '%{lit}%'" for c in selected_cols]
            where_clauses.append("(" + " OR ".join(search_exprs) + ")")

        where_sql = f" WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        # Sort / random sample
        order_sql = ""
        if sample_mode == "random":
            order_sql = f" ORDER BY {_random_order_expr()}"
        elif sort_col and sort_col in col_names:
            direction = "DESC" if sort_dir == "desc" else "ASC"
            order_sql = f" ORDER BY {_quoted_ident(sort_col)} {direction}"

        select_list = ", ".join(_quoted_ident(c) for c in selected_cols)
        query = f"SELECT {select_list} FROM {rel}{where_sql}{order_sql} LIMIT {limit} OFFSET {offset}"
        rows = db_service._execute(query)

        filtered_count = db_service._execute(f"SELECT COUNT(*) FROM {rel}{where_sql}")[0][0]

        return jsonify({
            "success": True,
            "table": table_name,
            "columns": selected_cols,
            "rows": [list(r) for r in rows],
            "limit": limit,
            "offset": offset,
            "returned": len(rows),
            "filtered_count": filtered_count,
            "total_columns": len(col_names),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/tables/<table_name>/profile", methods=["GET"])
def get_table_profile(table_name):
    """Return richer per-column profiling (§3.2 enhanced).

    Includes:
    - null_pct, distinct_count, sample_values
    - min/max for numeric columns
    - approximate histogram and outlier estimate (sample-based)
    """
    if not db_service:
        return jsonify({"error": "Not connected"}), 400
    try:
        schema_override = (request.args.get("schema") or "").strip() or _resolve_table_schema(table_name)
        rel = _safe_rel_name(table_name, schema_override)
        cols_raw = _cached_list_columns(table_name, schema_override)

        # Total row count
        total_rows = db_service._execute(f"SELECT COUNT(*) FROM {rel}")[0][0]
        profile = []
        for col_name, col_type in cols_raw:
            try:
                col_sql = _quoted_ident(col_name)
                null_count = db_service._execute(
                    f"SELECT COUNT(*) FROM {rel} WHERE {col_sql} IS NULL"
                )[0][0]
                distinct_count = db_service._execute(
                    f"SELECT COUNT(DISTINCT {col_sql}) FROM {rel}"
                )[0][0]
                sample_rows = db_service._execute(
                    f"SELECT DISTINCT {col_sql} FROM {rel} WHERE {col_sql} IS NOT NULL LIMIT 5"
                )
                sample_vals = [str(r[0]) for r in sample_rows]
                null_pct = round(100 * null_count / total_rows, 1) if total_rows else 0

                col_data: dict[str, object] = {
                    "column": col_name,
                    "type": col_type,
                    "null_pct": null_pct,
                    "distinct_count": distinct_count,
                    "sample_values": sample_vals,
                    "min_value": None,
                    "max_value": None,
                    "outlier_count": None,
                    "outlier_pct": None,
                    "histogram": [],
                    "quantiles": {"p50": None, "p95": None, "p99": None},
                    "skewness": None,
                    "distribution_shape": None,
                }

                if _is_numeric_dtype(col_type):
                    # Exact min/max for numeric columns
                    min_max = db_service._execute(
                        f"SELECT MIN({col_sql}), MAX({col_sql}) FROM {rel} WHERE {col_sql} IS NOT NULL"
                    )[0]
                    min_v = min_max[0]
                    max_v = min_max[1]
                    col_data["min_value"] = min_v
                    col_data["max_value"] = max_v

                    # Sample-based distribution/outlier estimation (DB-agnostic, lightweight)
                    sample_numeric_rows = db_service._execute(
                        f"SELECT {col_sql} FROM {rel} WHERE {col_sql} IS NOT NULL LIMIT 2000"
                    )
                    vals: list[float] = []
                    for rr in sample_numeric_rows:
                        try:
                            vals.append(float(rr[0]))
                        except Exception:
                            continue

                    if vals:
                        vals_sorted = sorted(vals)
                        n = len(vals_sorted)

                        def _q(p: float) -> float:
                            if n == 1:
                                return vals_sorted[0]
                            idx = int(round((n - 1) * p))
                            idx = max(0, min(idx, n - 1))
                            return vals_sorted[idx]

                        q1 = _q(0.25)
                        q3 = _q(0.75)
                        p50 = _q(0.50)
                        p95 = _q(0.95)
                        p99 = _q(0.99)
                        iqr = q3 - q1
                        lo = q1 - 1.5 * iqr
                        hi = q3 + 1.5 * iqr
                        outliers = [v for v in vals_sorted if v < lo or v > hi]
                        outlier_cnt = len(outliers)
                        outlier_pct = round((outlier_cnt / n) * 100, 2) if n else 0

                        col_data["outlier_count"] = outlier_cnt
                        col_data["outlier_pct"] = outlier_pct
                        col_data["quantiles"] = {
                            "p50": round(p50, 6),
                            "p95": round(p95, 6),
                            "p99": round(p99, 6),
                        }

                        # Sample skewness (Fisher-Pearson moment coefficient, population form)
                        mean_v = sum(vals_sorted) / n
                        variance = sum((v - mean_v) ** 2 for v in vals_sorted) / n
                        std_v = variance ** 0.5
                        if std_v > 0:
                            skew = sum(((v - mean_v) / std_v) ** 3 for v in vals_sorted) / n
                            col_data["skewness"] = round(skew, 6)
                            if skew > 1:
                                col_data["distribution_shape"] = "right_skewed"
                            elif skew < -1:
                                col_data["distribution_shape"] = "left_skewed"
                            else:
                                col_data["distribution_shape"] = "approximately_symmetric"
                        else:
                            col_data["skewness"] = 0.0
                            col_data["distribution_shape"] = "constant"

                        # Histogram (10 bins)
                        vmin = vals_sorted[0]
                        vmax = vals_sorted[-1]
                        bins = 10
                        histogram = []
                        if vmax == vmin:
                            histogram.append({"bin_start": vmin, "bin_end": vmax, "count": n})
                        else:
                            width = (vmax - vmin) / bins
                            bucket_counts = [0] * bins
                            for v in vals_sorted:
                                b = int((v - vmin) / width)
                                if b >= bins:
                                    b = bins - 1
                                if b < 0:
                                    b = 0
                                bucket_counts[b] += 1
                            for i, cnt in enumerate(bucket_counts):
                                b_start = vmin + i * width
                                b_end = vmin + (i + 1) * width
                                histogram.append({
                                    "bin_start": round(b_start, 6),
                                    "bin_end": round(b_end, 6),
                                    "count": cnt,
                                })
                        col_data["histogram"] = histogram

                profile.append({
                    **col_data,
                })
            except Exception:
                profile.append({
                    "column": col_name,
                    "type": col_type,
                    "null_pct": None,
                    "distinct_count": None,
                    "sample_values": [],
                    "min_value": None,
                    "max_value": None,
                    "outlier_count": None,
                    "outlier_pct": None,
                    "histogram": [],
                    "quantiles": {"p50": None, "p95": None, "p99": None},
                    "skewness": None,
                    "distribution_shape": None,
                })
        return jsonify({"success": True, "table": table_name, "row_count": total_rows, "profile": profile})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# (Removed) Schema snapshot / drift / incremental preview endpoints


@app.route("/api/staging/models", methods=["GET"])
def get_staging_models():
    """List generated staging model names (stem only) for cross-builder suggestions."""
    staging_dir = MODELS_DIR / "staging"
    models = sorted([f.stem for f in staging_dir.iterdir() if f.suffix == ".sql"]) if staging_dir.exists() else []
    return jsonify({"success": True, "models": models})


# ── Project file save/load ────────────────────────────────────────────────────
_PROJECT_FILE = PROJECT_ROOT / "config" / "dimfact_project.json"

@app.route("/api/project/save", methods=["POST"])
def save_project():
    """Save full project config + metadata graph (§5.2, §3.1, §3.2)."""
    try:
        data = request.get_json() or {}
        graph = _build_model_graph()
        payload = {
            **data,
            "_meta": {
                **(data.get("_meta") or {}),
                "saved_at": _agent_time.strftime("%Y-%m-%d %H:%M:%S", _agent_time.localtime()),
                "model_graph": graph,
                "model_registry": _load_model_registry(),
                # (Removed) schema snapshot / drift feature
            },
        }
        _PROJECT_FILE.parent.mkdir(parents=True, exist_ok=True)
        _PROJECT_FILE.write_text(_agent_json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return jsonify({
            "success": True,
            "path": str(_PROJECT_FILE),
            "meta": {
                "node_count": graph.get("summary", {}).get("node_count", 0),
                "edge_count": graph.get("summary", {}).get("edge_count", 0),
            },
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/project/load", methods=["GET"])
def load_project():
    """Load project config from dimfact_project.json."""
    try:
        if not _PROJECT_FILE.exists():
            return jsonify({"success": False, "project": None})
        data = _agent_json.loads(_PROJECT_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return jsonify({"success": False, "project": None, "error": "Invalid project file"}), 400

        # Backward + forward compatibility:
        # - project: full payload
        # - top-level keys (staging/dimension/fact) for older UI code
        return jsonify({"success": True, "project": data, **data})
    except Exception as e:
        return jsonify({"error": str(e)}), 500




@app.route("/api/staging/preview", methods=["POST"])
def preview_staging():
    """Preview staging SQL – uses DWGen StagingGenerator"""
    if db_service is None:
        return jsonify({"error": "Not connected to database"}), 400

    try:
        data = request.get_json() or {}
        _apply_output_config_from_request(data)
        table_name = data.get("table_name")

        if not table_name:
            return jsonify({"error": "table_name is required"}), 400

        # Dùng schema nguồn cố định cho toàn bộ request (tránh bị request khác ghi đè current_config khi gọi song song)
        _source_schema = (
            data.get("source_schema")
            or (getattr(current_config, "source_schema", None) if current_config else None)
            or (current_config.schema if current_config else None)
            or ""
        )

        # Get columns for the table (truyền schema_override để luôn đúng schema)
        columns = db_service.list_columns(table_name, schema_override=_source_schema or None)
        if not columns:
            return jsonify({
                "error": f"Không tìm thấy cột cho bảng '{table_name}'. Kiểm tra bảng tồn tại trong schema nguồn ({_source_schema or '?'})."
            }), 400

        source_name = data.get("source_name") or _source_schema or "raw"

        pk_columns = data.get("pk_columns") or db_service.get_pk_columns(table_name, schema_override=_source_schema or None)
        fk_columns = data.get("fk_columns") or db_service.get_fk_columns(table_name, schema_override=_source_schema or None)

        exclude_columns = set(data.get("exclude_columns", []))
        rename_map = data.get("rename_map") or {}
        exclude_system_cols = bool(data.get("exclude_system_cols", True))
        cdc_soft_delete = bool(data.get("cdc_soft_delete", True))
        materialization = data.get("materialization", "view")
        business_rules = data.get("business_rules") or []
        grain_columns = data.get("grain_columns") or []
        regexp_clean_columns = data.get("regexp_clean_columns") or []
        staging_watermark_model = (data.get("staging_watermark_model") or "").strip()
        staging_ingestion_dedup = bool(data.get("staging_ingestion_dedup", True))
        staging_row_semantics = (data.get("staging_row_semantics") or "current_state").strip().lower()
        pipeline_state_name = (data.get("pipeline_state_name") or "").strip() or None

        available_cols = [str(col_name) for (col_name, _dtype) in columns]
        available_cols_lower = {c.lower() for c in available_cols}
        mandatory_airbyte = [
            "_ab_cdc_cursor",
            "_ab_cdc_log_file",
            "_ab_cdc_log_pos",
            "_ab_cdc_updated_at",
            "_ab_cdc_deleted_at",
            "_airbyte_extracted_at",
        ]
        required_airbyte = [c for c in mandatory_airbyte if c.lower() in available_cols_lower]

        # Guard-rail: cột dedup bắt buộc phải nằm trong output staging (không bị exclude).
        required_output_cols = [str(c).strip() for c in (grain_columns or pk_columns or []) if str(c).strip()]
        required_output_cols.extend(required_airbyte)
        required_output_cols = [c for c in required_output_cols if c]
        if required_output_cols:
            excluded_lower = {str(c).strip().lower() for c in exclude_columns}
            missing_required = [c for c in required_output_cols if c.lower() in excluded_lower]
            if missing_required:
                return jsonify({
                    "error": (
                        "Thiếu cột bắt buộc trong output staging (PK dedup/grain): "
                        + ", ".join(missing_required)
                        + ". Vui lòng giữ các cột này để dedup đúng."
                    )
                }), 400

        # Generate SQL using a request-local generator instance to avoid
        # shared mutable Jinja filter state across concurrent preview requests.
        preview_generator = StagingGenerator()
        result = preview_generator.generate_from_raw(
            table_name=table_name,
            columns=columns,
            pk_columns=pk_columns,
            source_name=source_name,
            exclude_columns=exclude_columns,
            rename_map=rename_map,
            exclude_system_cols=exclude_system_cols,
            cdc_soft_delete=cdc_soft_delete,
            db_type=_current_db_type(),
            fk_columns=fk_columns,
            materialization=materialization,
            business_rules=business_rules,
            grain_columns=grain_columns,
            regexp_clean_columns=regexp_clean_columns,
            staging_watermark_model=staging_watermark_model,
            staging_ingestion_dedup=staging_ingestion_dedup,
            staging_row_semantics=staging_row_semantics,
            pipeline_state_name=pipeline_state_name,
        )

        sql_latest = result.get("sql_latest", "")

        return jsonify({
            "success": True,
            "table": table_name,
            "sql": sql_latest,
            # Backward-compatible keys now point to the same single staging template.
            "sql_full_history": sql_latest,
            "sql_latest_dedup": sql_latest,
            "column_count": len(columns),
            "pk_columns": pk_columns,
            "fk_columns": fk_columns,
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


@app.route("/api/tables/<table_name>/system-columns", methods=["GET"])
def get_system_columns(table_name):
    """Return which columns in the table match known system column patterns. ?context=staging|dimension|fact."""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400

    try:
        context = (request.args.get("context") or "").strip()
        schema_override = _schema_override_for_context_table(context, table_name) if context else None
        columns = db_service.list_columns(table_name, schema_override=schema_override)
        col_names = {col[0] for col in columns}
        system_cols = sorted(col_names & SYSTEM_COLUMN_PATTERNS)
        return jsonify({
            "success": True,
            "table": table_name,
            "system_columns": system_cols,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/dimension/preview", methods=["POST"])
def preview_dimension():
    """Preview dimension SQL – uses DWGen DimensionGenerator with validation"""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400

    try:
        data = request.json or {}
        _apply_output_config_from_request(data)
        dim_name = data.get("name", "")
        source_tables = data.get("source_tables", [])
        selected_columns = data.get("selected_columns", [])
        join_columns = data.get("join_columns", [])
        join_conditions = data.get("join_conditions", [])
        hash_columns = data.get("hash_columns", [])
        scd_type = int(data.get("scd_type", 1))
        natural_key = data.get("natural_key", "")
        natural_keys = data.get("natural_keys", []) or []
        # Dimension build luôn cần đọc từ staging (stg_*), không phải raw.stg_*.
        # Nếu UI không truyền source_name, fallback theo output-config của context="dimension".
        # Trường hợp context chưa set source_schema thì dùng fallback "staging".
        dim_ctx_cfg = _get_config_for_context("dimension")
        dim_source_schema = (dim_ctx_cfg.get("source_schema") or dim_ctx_cfg.get("schema") or "").strip()
        source_name = (data.get("source_name") or dim_source_schema or "staging").strip()
        change_timestamp_column = data.get("change_timestamp_column", "")
        materialization = data.get("materialization", "table")
        # SCD 0/3/6 params
        scd0_columns = data.get("scd0_columns", [])
        scd3_columns = data.get("scd3_columns", [])
        audit_columns = bool(data.get("audit_columns", False))

        if not dim_name:
            return jsonify({"error": "Tên Dimension là bắt buộc"}), 400
        if not source_tables:
            return jsonify({"error": "Phải chọn ít nhất 1 bảng nguồn"}), 400

        source_ref_map: dict[str, str] = {}
        for src_table in source_tables:
            raw_alias = _raw_table_name(src_table, source_name)
            if raw_alias:
                source_ref_map[raw_alias] = src_table

        def _schema_override_for_table(table_name: str) -> str | None:
            """Resolve schema override for a table in dimension context.

            - dim_/fact_ live in target schema
            - stg_/raw/source tables live in source schema
            """
            if not current_config:
                return None
            # For dimension builder, source tables should be read from source_schema.
            if (table_name or "").lower().startswith(("dim_", "fact_")):
                return (current_config.schema or "").strip() or None
            return (current_config.source_schema or current_config.schema or "").strip() or None

        def resolve_col_name(table_name: str, col_name: str) -> str:
            """Trả về tên cột đúng như trong DB (tránh lỗi case Postgres)."""
            if not table_name or not col_name:
                return col_name
            table_cols = db_service.list_columns(table_name, schema_override=_schema_override_for_table(table_name))
            for (db_col, _) in table_cols:
                if db_col.lower() == col_name.lower():
                    return db_col
            return col_name

        # Resolve column list + types. Dùng tên cột thật từ DB (resolve case cho Postgres)
        unique_columns = []
        column_sources = []
        if selected_columns:
            name_first_table = {}  # output name: first table that had it
            for col_info in selected_columns:
                name, table = col_info.get("name"), col_info.get("table", "")
                actual_col = resolve_col_name(table, name)
                table_cols = db_service.list_columns(table, schema_override=_schema_override_for_table(table)) if table else []
                col_type = next((dtype for n, dtype in table_cols if n.lower() == actual_col.lower()), "VARCHAR")
                unique_columns.append((actual_col, col_type))
                if actual_col not in name_first_table:
                    name_first_table[actual_col] = table
                    output_name = actual_col
                else:
                    raw_t = table[4:] if table.startswith("stg_") else table
                    output_name = f"{raw_t}_{actual_col}"
                column_sources.append((output_name, _raw_table_name(table, source_name) if table else "", actual_col))
        else:
            name_first_table = {}
            unique_columns = []
            for table in source_tables:
                raw_t = _raw_table_name(table, source_name)
                for col, dtype in db_service.list_columns(table, schema_override=_schema_override_for_table(table)):
                    unique_columns.append((col, dtype))
                    if col not in name_first_table:
                        name_first_table[col] = raw_t
                        column_sources.append((col, raw_t, col))
                    else:
                        column_sources.append((f"{raw_t}_{col}", raw_t, col))

        # Composite Natural Keys: cho phép >=2 NK
        raw_nks = [str(x).strip() for x in natural_keys if str(x).strip()]
        if not raw_nks and str(natural_key or "").strip():
            raw_nks = [str(natural_key).strip()]
        natural_keys_resolved: list[str] = []
        for nk in raw_nks:
            natural_table: str | None = None
            natural_key_resolved = nk
            dtype_from_db: str | None = None
            nk_lower = natural_key_resolved.lower()

            # Best-effort: tìm tên cột đúng (case) trong unique_columns hoặc DB
            for col_name, col_dtype in unique_columns:
                if col_name.lower() == nk_lower:
                    natural_key_resolved = col_name
                    dtype_from_db = col_dtype
                    break
            else:
                for tbl in source_tables:
                    try:
                        for db_col, db_dtype in db_service.list_columns(
                            tbl, schema_override=_schema_override_for_table(tbl)
                        ):
                            if db_col.lower() == nk_lower:
                                natural_key_resolved = db_col
                                dtype_from_db = db_dtype
                                natural_table = tbl
                                break
                    except Exception:
                        pass
                    if natural_table and natural_key_resolved.lower() == nk_lower:
                        break

            if not natural_table:
                for _out_name, raw_table, src_col in column_sources:
                    if src_col.lower() == nk_lower:
                        natural_table = source_ref_map.get(raw_table, raw_table)
                        break
            if not natural_table and source_tables:
                natural_table = source_tables[0]

            # Luôn inject từng natural_key vào column_sources và unique_columns nếu thiếu
            if natural_table:
                out_names = {x[0] for x in column_sources}
                if natural_key_resolved not in out_names:
                    raw_t = _raw_table_name(natural_table, source_name)
                    column_sources.insert(0, (natural_key_resolved, raw_t, natural_key_resolved))
                if natural_key_resolved not in {c[0] for c in unique_columns}:
                    dtype = dtype_from_db or next(
                        (dt for name, dt in unique_columns if name == natural_key_resolved),
                        "VARCHAR",
                    )
                    unique_columns.insert(0, (natural_key_resolved, dtype))
            if natural_key_resolved not in natural_keys_resolved:
                natural_keys_resolved.append(natural_key_resolved)

        if scd_type == 2:
            if not natural_keys_resolved:
                return jsonify({"error": "Dimension SCD2 bắt buộc phải chọn ít nhất 1 Natural Key."}), 400
            if not str(change_timestamp_column or "").strip():
                return jsonify({"error": "Dimension SCD2 bắt buộc phải có Change Timestamp column."}), 400

        # Guard-rail SCD2: nếu có is_deleted/deleted_at trong source thì bắt buộc giữ trong output.
        if scd_type == 2:
            output_cols_lower = {str(name).lower() for (name, _dtype) in unique_columns}
            available_cols_lower: set[str] = set()
            for tbl in source_tables:
                try:
                    for col_name, _dtype in db_service.list_columns(
                        tbl, schema_override=_schema_override_for_table(tbl)
                    ):
                        available_cols_lower.add(str(col_name).lower())
                except Exception:
                    continue
            required_tracking = [c for c in ("is_deleted", "deleted_at") if c in available_cols_lower]
            missing_tracking = [c for c in required_tracking if c not in output_cols_lower]
            if missing_tracking:
                return jsonify({
                    "error": (
                        "Thiếu cột bắt buộc cho Dimension SCD2: "
                        + ", ".join(missing_tracking)
                        + ". Vui lòng giữ các cột theo dõi xóa mềm trong output."
                    )
                }), 400

        # Generate using DWGen DimensionGenerator
        sql, validation_results = _dim_generator.generate_from_raw(
            dim_name=dim_name,
            source_tables=source_tables,
            all_columns=unique_columns,
            column_sources=column_sources if column_sources else None,
            natural_key=(natural_keys_resolved[0] if natural_keys_resolved else ""),
            natural_keys=natural_keys_resolved,
            scd_type=scd_type,
            source_name=source_name,
            join_columns=join_columns,
            join_conditions=join_conditions,
            change_timestamp_column=change_timestamp_column,
            hash_columns=hash_columns if hash_columns else None,
            surrogate_key_strategy=(data.get("surrogate_key_strategy") or "hash"),
            source_ref_map=source_ref_map,
            db_type=_current_db_type(),
            materialization=materialization,
            scd0_columns=scd0_columns if scd0_columns else None,
            scd3_columns=scd3_columns if scd3_columns else None,
            audit_columns=audit_columns,
        )

        # Serialize validation results for frontend
        validation = [
            {
                "severity": r.severity.value,
                "rule": r.rule_name,
                "message": r.message,
                "suggestion": r.suggestion,
            }
            for r in validation_results
        ]
        has_fatal = ValidationEngine.has_fatal(validation_results)

        return jsonify({
            "success": True,
            "sql": sql,
            "column_count": len(column_sources) if column_sources else len(unique_columns),
            "validation": validation,
            "blocked": has_fatal,
        })

    except Exception as e:
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


@app.route("/api/fact/preview", methods=["POST"])
def preview_fact():
    """Preview fact SQL – uses DWGen FactGenerator with validation"""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400

    try:
        data = request.json or {}
        _apply_output_config_from_request(data)
        fact_name = data.get("name", "")
        source_tables = data.get("source_tables", [])
        measure_columns = data.get("measure_columns", [])
        join_columns = data.get("join_columns", [])
        join_conditions = data.get("join_conditions", [])
        grain = data.get("grain", "")
        grain_columns = data.get("grain_columns", [])
        degenerate_dims = data.get("degenerate_dims", [])
        dimension_mappings = data.get("dimension_mappings", [])
        event_date_column = data.get("event_date_column", "")
        incremental = bool(data.get("incremental", False))
        staging_snapshot_pipeline = data.get("staging_snapshot_pipeline", True)
        if isinstance(staging_snapshot_pipeline, str):
            staging_snapshot_pipeline = staging_snapshot_pipeline.strip().lower() not in ("0", "false", "no", "off")
        else:
            staging_snapshot_pipeline = bool(staging_snapshot_pipeline)
        # RULES.md §5: KHÔNG dùng event_date cho incremental. Default: _loaded_at
        incremental_column = data.get("incremental_column", "") or ("_loaded_at" if incremental else "")
        incremental_strategy = (data.get("incremental_strategy") or "append").strip()
        if staging_snapshot_pipeline and incremental and incremental_strategy in ("append", ""):
            incremental_strategy = "delete+insert"
        fact_type = data.get("fact_type", "transaction")
        measure_additivity = data.get("measure_additivity", {})
        materialization = data.get("materialization", "table")
        # New fact type flags
        is_factless = bool(data.get("is_factless", False))
        is_late_arriving = bool(data.get("is_late_arriving", False))
        hash_diff = bool(data.get("hash_diff", False))
        staging_latest_mode = (data.get("staging_latest_mode") or "use_latest_models").strip()
        snapshot_period = data.get("snapshot_period", "daily")
        snapshot_measures = data.get("snapshot_measures", [])
        milestone_dates = data.get("milestone_dates", [])
        source_name = data.get("source_name") or (getattr(current_config, "source_schema", None) or current_config.schema if current_config else None) or "raw"

        if not fact_name:
            return jsonify({"error": "Tên Fact là bắt buộc"}), 400
        if not source_tables:
            return jsonify({"error": "Phải chọn ít nhất 1 bảng nguồn"}), 400

        source_ref_map: dict[str, str] = {}
        for src_table in source_tables:
            raw_alias = _raw_table_name(src_table, source_name)
            if raw_alias:
                source_ref_map[raw_alias] = src_table

        # Normalize column casing (Postgres quoted identifiers are case-sensitive)
        # and validate join/mapping inputs against actual table schemas.
        fact_cfg = _get_config_for_context("fact")
        fact_source_schema = (fact_cfg.get("source_schema") or fact_cfg.get("schema") or "").strip() or None
        fact_target_schema = (fact_cfg.get("schema") or "").strip() or None
        raw_to_actual = {_raw_table_name(t, source_name).lower(): t for t in source_tables}
        actual_lower = {str(t).lower(): t for t in source_tables}
        table_cols_cache: dict[str, dict[str, str]] = {}
        table_types_cache: dict[str, dict[str, str]] = {}

        def _resolve_fact_table(name: str) -> str:
            if not name:
                return ""
            n = str(name).strip()
            if not n:
                return ""
            return actual_lower.get(n.lower()) or raw_to_actual.get(_raw_table_name(n, source_name).lower()) or n

        def _schema_for_table(tbl: str) -> str | None:
            t = (tbl or "").lower()
            if t.startswith("fact_"):
                return fact_target_schema
            return fact_source_schema

        def _col_lookup(table_name: str) -> dict[str, str]:
            tbl = _resolve_fact_table(table_name)
            if not tbl:
                return {}
            if tbl not in table_cols_cache:
                cols = db_service.list_columns(tbl, schema_override=_schema_for_table(tbl))
                table_cols_cache[tbl] = {c[0].lower(): c[0] for c in cols}
                table_types_cache[tbl] = {c[0].lower(): str(c[1] or "") for c in cols}
            return table_cols_cache[tbl]

        def _type_lookup(table_name: str) -> dict[str, str]:
            tbl = _resolve_fact_table(table_name)
            if not tbl:
                return {}
            if tbl not in table_types_cache:
                _col_lookup(tbl)
            return table_types_cache.get(tbl, {})

        def _resolve_col(table_name: str, col_name: str) -> str:
            col = (col_name or "").strip()
            if not col:
                return col
            lookup = _col_lookup(table_name)
            return lookup.get(col.lower(), col)

        def _resolve_col_any(col_name: str) -> tuple[str, str]:
            col_in = (col_name or "").strip()
            if not col_in:
                return "", ""
            key = col_in.lower()
            for tbl in (source_tables or []):
                lookup = _col_lookup(tbl)
                if key in lookup:
                    return lookup[key], tbl
            fallback_col = _resolve_col(base_tbl, col_in) if base_tbl else col_in
            return fallback_col, (base_tbl or "")

        def _is_numeric_dtype(dt: str) -> bool:
            t = (dt or "").lower()
            return any(k in t for k in (
                "int", "numeric", "decimal", "real", "double", "float", "money",
                "number", "smallserial", "bigserial", "serial"
            ))

        # Normalize grain / measure / dim / event / incremental column names
        base_tbl = _resolve_fact_table(source_tables[0]) if source_tables else ""
        measure_source_map: dict[str, str] = {}
        measure_numeric_map: dict[str, bool] = {}
        additional_column_source_map: dict[str, str] = {}
        additional_column_expr_map: dict[str, str] = {}
        fact_column_source_map: dict[str, str] = {}
        if base_tbl:
            resolved_grain: list[str] = []
            for c in (grain_columns or []):
                rc, rt = _resolve_col_any(c)
                if rc:
                    resolved_grain.append(rc)
                    if rt:
                        fact_column_source_map[rc] = _raw_table_name(rt, source_name)
            grain_columns = resolved_grain
            resolved_deg: list[str] = []
            for c in (degenerate_dims or []):
                rc, rt = _resolve_col_any(c)
                if rc:
                    resolved_deg.append(rc)
                    if rt:
                        fact_column_source_map[rc] = _raw_table_name(rt, source_name)
            degenerate_dims = resolved_deg
            if event_date_column:
                event_date_column, edt = _resolve_col_any(event_date_column)
                if event_date_column and edt:
                    fact_column_source_map[event_date_column] = _raw_table_name(edt, source_name)
            if incremental_column:
                base_cols = _col_lookup(base_tbl)
                if incremental_column.lower() not in base_cols:
                    fallback_inc = next(
                        (base_cols[c] for c in ("_loaded_at", "cdc_updated_at", "updated_at", "loaded_at") if c in base_cols),
                        "",
                    )
                    incremental_column = fallback_inc
                if incremental_column:
                    incremental_column, ict = _resolve_col_any(incremental_column)
                    if incremental_column and ict:
                        fact_column_source_map[incremental_column] = _raw_table_name(ict, source_name)

        # Resolve measure columns by searching selected source tables (not always source_tables[0]).
        resolved_measures: list[str] = []
        for m in (measure_columns or []):
            col_in = (m or "").strip()
            if not col_in:
                continue
            matches: list[tuple[str, str, str]] = []
            for tbl in (source_tables or []):
                lookup = _col_lookup(tbl)
                key = col_in.lower()
                if key in lookup:
                    actual_col = lookup[key]
                    dtype = _type_lookup(tbl).get(key, "")
                    matches.append((tbl, actual_col, dtype))
            if matches:
                # If multiple matches, keep first in source order (stable behavior),
                # but no longer force table 1 when column is absent there.
                chosen_tbl, actual_col, dtype = matches[0]
                resolved_measures.append(actual_col)
                measure_source_map[actual_col] = _raw_table_name(chosen_tbl, source_name)
                fact_column_source_map[actual_col] = _raw_table_name(chosen_tbl, source_name)
                measure_numeric_map[actual_col] = _is_numeric_dtype(dtype)
            else:
                # Fallback: preserve user input; generator can still infer source table.
                fallback_col = _resolve_col(base_tbl, col_in) if base_tbl else col_in
                resolved_measures.append(fallback_col)
        measure_columns = resolved_measures

        # Additional columns (non-measure output columns) from joined sources.
        raw_additional = data.get("additional_columns", []) or []
        col_freq: dict[str, int] = {}
        for tbl in (source_tables or []):
            for col_name, _dtype in db_service.list_columns(tbl, schema_override=fact_source_schema):
                key = str(col_name).lower()
                col_freq[key] = col_freq.get(key, 0) + 1
        resolved_additional_aliases: list[str] = []
        for i, item in enumerate(raw_additional, start=1):
            if not isinstance(item, dict):
                continue
            src_tbl_in = (item.get("source_table") or "").strip()
            src_col_in = (item.get("source_column") or "").strip()
            alias_in = (item.get("alias") or "").strip()
            if not src_tbl_in or not src_col_in:
                continue
            src_tbl = _resolve_fact_table(src_tbl_in)
            if not src_tbl:
                return jsonify({"error": f"Additional column #{i}: Bảng nguồn không hợp lệ."}), 400
            src_col = _resolve_col(src_tbl, src_col_in)
            if not src_col:
                return jsonify({"error": f"Additional column #{i}: Cột nguồn không hợp lệ."}), 400
            alias = alias_in or src_col
            # Nếu có >=2 cột trùng tên giữa các bảng nguồn, tự gắn tiền tố bảng để rõ nghĩa.
            if not alias_in and col_freq.get(str(src_col).lower(), 0) >= 2:
                table_prefix = _raw_table_name(src_tbl, source_name) or "tbl"
                safe_prefix = re.sub(r"[^A-Za-z0-9_]", "_", table_prefix)
                safe_col = re.sub(r"[^A-Za-z0-9_]", "_", src_col)
                alias = f"{safe_prefix}_{safe_col}"
            # Auto-resolve duplicate aliases when user leaves alias empty:
            # prefer <table>_<column>, then append numeric suffix if needed.
            if alias in resolved_additional_aliases and not alias_in:
                table_prefix = _raw_table_name(src_tbl, source_name) or "col"
                safe_prefix = re.sub(r"[^A-Za-z0-9_]", "_", table_prefix)
                safe_col = re.sub(r"[^A-Za-z0-9_]", "_", src_col)
                candidate = f"{safe_prefix}_{safe_col}"
                if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", candidate):
                    candidate = f"col_{safe_col}"
                alias = candidate
                suffix = 2
                while alias in resolved_additional_aliases:
                    alias = f"{candidate}_{suffix}"
                    suffix += 1
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", alias):
                return jsonify({"error": f"Additional column #{i}: Alias '{alias}' không hợp lệ."}), 400
            if alias in resolved_additional_aliases:
                return jsonify({"error": f"Additional column #{i}: Alias '{alias}' bị trùng."}), 400
            resolved_additional_aliases.append(alias)
            additional_column_source_map[alias] = _raw_table_name(src_tbl, source_name)
            additional_column_expr_map[alias] = src_col
            fact_column_source_map[alias] = _raw_table_name(src_tbl, source_name)
        if resolved_additional_aliases:
            exist = set(degenerate_dims or [])
            for col in resolved_additional_aliases:
                if col not in exist:
                    degenerate_dims.append(col)
                    exist.add(col)

        # Normalize join conditions columns by each table to avoid case mismatch (e.g., sUKIENId -> suKienId)
        normalized_join_conditions = []
        for jc in (join_conditions or []):
            if not isinstance(jc, dict):
                continue
            row = dict(jc)
            lt = _resolve_fact_table(str(row.get("left_table") or ""))
            rt = _resolve_fact_table(str(row.get("right_table") or ""))
            row["left_table"], row["right_table"] = lt, rt
            conds = row.get("conditions")
            if isinstance(conds, list):
                new_conds = []
                for sc in conds:
                    if not isinstance(sc, dict):
                        continue
                    s = dict(sc)
                    stype = s.get("type")
                    if stype == "column":
                        lc = _resolve_col(lt, str(s.get("left_column") or ""))
                        rc = _resolve_col(rt, str(s.get("right_column") or ""))
                        if lc and rc:
                            s["left_column"], s["right_column"] = lc, rc
                            new_conds.append(s)
                    elif stype == "constant":
                        ctbl = _resolve_fact_table(str(s.get("table") or lt or ""))
                        ccol = _resolve_col(ctbl, str(s.get("column") or ""))
                        val = s.get("value")
                        # Ignore empty constants; they create invalid SQL like = ''
                        if ccol and val is not None and str(val).strip() != "":
                            s["table"], s["column"] = ctbl, ccol
                            new_conds.append(s)
                row["conditions"] = new_conds
            else:
                lc = _resolve_col(lt, str(row.get("left_column") or ""))
                rc = _resolve_col(rt, str(row.get("right_column") or ""))
                if lc:
                    row["left_column"] = lc
                if rc:
                    row["right_column"] = rc
            normalized_join_conditions.append(row)
        join_conditions = normalized_join_conditions

        # Validate Dimension Mappings FK source selection early (fail-fast, clearer than dbt runtime errors)
        for i, dm in enumerate(dimension_mappings or [], start=1):
            if not isinstance(dm, dict):
                continue
            src_col = (dm.get("fact_column") or dm.get("source_column") or "").strip()
            src_tbl_in = (dm.get("source_table") or "").strip()
            if not src_col:
                continue
            actual_tbl = None
            if src_tbl_in:
                k = src_tbl_in.lower()
                actual_tbl = actual_lower.get(k) or raw_to_actual.get(_raw_table_name(src_tbl_in, source_name).lower())
            # If table not explicitly chosen (single-source), use the first source table.
            if not actual_tbl and len(source_tables) == 1:
                actual_tbl = source_tables[0]
            if not actual_tbl:
                return jsonify({
                    "error": (
                        f"Dimension mapping #{i}: Bảng chứa FK '{src_tbl_in}' không thuộc danh sách bảng nguồn đã chọn."
                    )
                }), 400
            cols = db_service.list_columns(actual_tbl, schema_override=fact_source_schema)
            col_names = {c[0].lower() for c in cols}
            if src_col.lower() not in col_names:
                return jsonify({
                    "error": (
                        f"Dimension mapping #{i}: Cột FK '{src_col}' không tồn tại trong bảng '{actual_tbl}'."
                    )
                }), 400
            # Canonicalize mapping fields for generator/template
            dm["source_table"] = actual_tbl
            actual_src = next((c[0] for c in cols if c[0].lower() == src_col.lower()), src_col)
            dm["fact_column"] = actual_src
            dm["source_column"] = actual_src
            if not (dm.get("dim_lookup_column") or "").strip():
                bk_cand = (
                    dm.get("dim_bk_column")
                    or dm.get("business_key")
                    or dm.get("natural_key")
                    or ""
                ).strip()
                if bk_cand:
                    dm["dim_lookup_column"] = bk_cand if bk_cand.endswith("_nk") else f"{bk_cand}_nk"
                    if not (dm.get("natural_key") or "").strip():
                        dm["natural_key"] = bk_cand[:-3] if bk_cand.endswith("_nk") else bk_cand
            # Auto-detect Dimension SK strategy from live target dim schema when omitted
            if not (dm.get("sk_strategy") or "").strip():
                dim_tbl_name = (dm.get("dim_table") or dm.get("dim_name") or "").strip()
                dim_sk_name = (dm.get("dim_sk_column") or dm.get("surrogate_key") or "").strip()
                dim_lookup_schema = (
                    (_schema_config_by_context.get("dimension") or {}).get("schema")
                    or fact_target_schema
                    or fact_source_schema
                )
                if dim_tbl_name and dim_sk_name and dim_lookup_schema:
                    try:
                        dim_cols = db_service.list_columns(dim_tbl_name, schema_override=dim_lookup_schema)
                        sk_dtype = next(
                            (str(dt or "").lower() for cn, dt in dim_cols if cn.lower() == dim_sk_name.lower()),
                            "",
                        )
                        if any(k in sk_dtype for k in ("bigint", "int", "serial", "numeric")):
                            dm["sk_strategy"] = "sequence"
                        elif "uuid" in sk_dtype:
                            dm["sk_strategy"] = "uuid"
                    except Exception:
                        pass

        # Generate using DWGen FactGenerator
        dim_ctx_schema = (
            (_schema_config_by_context.get("dimension") or {}).get("schema")
            or fact_target_schema
            or fact_source_schema
        )
        sql, validation_results = _fact_generator.generate_from_raw(
            fact_name=fact_name,
            source_tables=source_tables,
            grain_columns=grain_columns,
            grain_description=grain,
            measure_columns=measure_columns,
            degenerate_dims=degenerate_dims,
            dimension_mappings=dimension_mappings,
            source_name=source_name,
            schema=(fact_target_schema or (current_config.schema if current_config else "public")),
            join_columns=join_columns,
            join_conditions=join_conditions,
            event_date_column=event_date_column,
            incremental=incremental,
            incremental_column=incremental_column,
            incremental_strategy=incremental_strategy,
            fact_type=fact_type,
            measure_additivity=measure_additivity,
            snapshot_period=snapshot_period,
            snapshot_measures=snapshot_measures,
            milestone_dates=milestone_dates,
            source_ref_map=source_ref_map,
            dimension_schema=dim_ctx_schema,
            source_schema=fact_source_schema,
            measure_source_map=measure_source_map,
            measure_numeric_map=measure_numeric_map,
            fact_column_source_map=fact_column_source_map,
            additional_column_source_map=additional_column_source_map,
            additional_column_expr_map=additional_column_expr_map,
            db_type=_current_db_type(),
            materialization=materialization,
            is_factless=is_factless,
            is_late_arriving=is_late_arriving,
            hash_diff=hash_diff,
            staging_latest_mode=staging_latest_mode,
            staging_snapshot_pipeline=staging_snapshot_pipeline,
        )

        # Serialize validation results
        validation = [
            {
                "severity": r.severity.value,
                "rule": r.rule_name,
                "message": r.message,
                "suggestion": r.suggestion,
            }
            for r in validation_results
        ]
        has_fatal = ValidationEngine.has_fatal(validation_results)

        return jsonify({
            "success": True,
            "sql": sql,
            "measure_count": len(measure_columns),
            "validation": validation,
            "blocked": has_fatal,
        })

    except Exception as e:
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


@app.route("/api/dimension/date/preview", methods=["POST"])
def preview_date_dimension():
    """Preview date dimension SQL"""
    try:
        data = request.get_json() or {}
        dim_name = data.get("name", "dim_date")
        start_date = data.get("start_date", "2020-01-01")
        end_date = data.get("end_date", "2030-12-31")
        holidays = data.get("holidays", [])
        locale = (data.get("locale") or "vi").lower() if data.get("locale") else "vi"
        if locale not in ("vi", "en"):
            locale = "vi"

        sql = _dim_generator.generate_date_dim(
            dim_name=dim_name,
            start_date=start_date,
            end_date=end_date,
            holidays=holidays,
            db_type=_current_db_type(),
            materialization=data.get("materialization", "table"),
            locale=locale,
        )

        return jsonify({"success": True, "sql": sql, "name": dim_name})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


@app.route("/api/dimension/junk/preview", methods=["POST"])
def preview_junk_dimension():
    """Preview junk dimension SQL"""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400
    try:
        data = request.get_json() or {}
        dim_name = data.get("name", "dim_junk")
        source_table = data.get("source_table", "")
        junk_columns = data.get("junk_columns", [])

        if not source_table or not junk_columns:
            return jsonify({"error": "source_table and junk_columns are required"}), 400

        sql = _dim_generator.generate_junk_dim(
            dim_name=dim_name,
            source_table=source_table,
            junk_columns=junk_columns,
            db_type=_current_db_type(),
            materialization=data.get("materialization", "table"),
        )

        return jsonify({"success": True, "sql": sql, "name": dim_name})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


@app.route("/api/fact/snapshot/preview", methods=["POST"])
def preview_snapshot_fact():
    """Preview periodic snapshot fact SQL"""
    try:
        data = request.get_json() or {}
        _apply_output_config_from_request(data)

        fact_name = data.get("name", "fact_snapshot")
        source_table = data.get("source_table", "")
        snapshot_date_column = data.get("snapshot_date_column", "")
        snapshot_period = data.get("snapshot_period", "daily")
        dimension_keys = data.get("dimension_keys", [])
        measures = data.get("measures", [])
        grain_description = data.get("grain_description", "")

        if not source_table or not snapshot_date_column:
            return jsonify({"error": "source_table and snapshot_date_column are required"}), 400

        sql, _ = _fact_generator.generate_snapshot(
            fact_name=fact_name,
            source_table=source_table,
            snapshot_date_column=snapshot_date_column,
            snapshot_period=snapshot_period,
            dimension_keys=dimension_keys,
            measures=measures,
            grain_description=grain_description,
            db_type=_current_db_type(),
        )

        return jsonify({"success": True, "sql": sql, "name": fact_name})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


@app.route("/api/config/save", methods=["POST"])
def save_config():
    """Save current connection config to a YAML file for reuse on other machines"""
    global current_config
    if not current_config:
        return jsonify({"error": "No active connection config to save"}), 400

    try:
        import yaml

        data = request.get_json() or {}
        filename = str(data.get("filename", "db_config.yml") or "").strip()
        if not re.match(r"^[A-Za-z0-9_.-]+\.ya?ml$", filename) or ".." in filename:
            return jsonify({"error": "Invalid config filename (expected <name>.yml inside config/)"}), 400

        config_data = {
            "database": {
                "dbtype": current_config.dbtype,
                "host": current_config.host,
                "port": current_config.port,
                "user": current_config.user,
                "password": current_config.password,
                "database": current_config.database,
                "schema": current_config.schema,
            }
        }
        if current_config.source_schema:
            config_data["database"]["source_schema"] = current_config.source_schema

        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        save_path = (CONFIG_DIR / filename).resolve()
        try:
            save_path.relative_to(CONFIG_DIR.resolve())
        except ValueError:
            return jsonify({"error": "Config path must stay inside config/"}), 400
        save_path.write_text(
            yaml.dump(config_data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        return jsonify({
            "success": True,
            "message": f"Config saved to {save_path}",
            "path": str(save_path),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/common-columns", methods=["POST"])
def get_common_columns():
    """Get common columns between multiple tables"""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400
    
    try:
        data = request.json
        tables = data.get("tables", [])
        
        if len(tables) < 2:
            return jsonify({"common_columns": []})
        
        # Get columns for each table
        table_columns = {}
        for table in tables:
            cols = db_service.list_columns(table)
            table_columns[table] = {col_name for col_name, col_type in cols}
        
        # Find intersection
        common = set.intersection(*table_columns.values())
        
        return jsonify({
            "success": True,
            "common_columns": sorted(list(common)),
        })
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/polymorphic/discover", methods=["POST"])
def discover_polymorphic_joins():
    """Discover potential polymorphic joins between tables"""
    if not db_service:
        return jsonify({"error": "Not connected to database"}), 400
    
    try:
        data = request.json
        tables = data.get("tables", [])
        
        if len(tables) < 2:
            return jsonify({"candidates": []})
        
        from dimfact_service import find_polymorphic_join_candidates
        candidates = find_polymorphic_join_candidates(db_service, tables)
        
        return jsonify({
            "success": True,
            "candidates": candidates
        })
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/export", methods=["POST"])
def export_models():
    """Export dimensions/facts.

    Default behavior: generate artifacts in-memory (no server file writes).
    Set `persist_files=true` in payload to actually write into models/.
    """
    payload = request.get_json(silent=True) or {}
    _apply_output_config_from_request(payload)
    persist_files = bool(payload.get("persist_files", False))
    dims = payload.get("dimensions") or []
    facts_payload = payload.get("facts") or []

    if not dims and not facts_payload:
        return jsonify({"error": "No models provided to export"}), 400

    try:
        from dimfact_service import (
            generate_dbt_schema_yml,
            generate_dbt_sources_yml,
            generate_lineage_mermaid,
            dict_to_dim_model,
            dict_to_fact_model,
        )
        from dwgen.export import export_models as _do_export

        # ------------------------------------------------------------------
        # Mode A: Persist to server files (explicit opt-in)
        # ------------------------------------------------------------------
        if persist_files:
            exported = _do_export(
                dims,
                facts_payload,
                MODELS_DIR,
                dict_to_dim=dict_to_dim_model,
                dict_to_fact=dict_to_fact_model,
                generate_schema_yml=generate_dbt_schema_yml,
                generate_sources_yml=generate_dbt_sources_yml,
                generate_lineage_mermaid=generate_lineage_mermaid,
                db_service=db_service,
                staging_generator=_staging_generator,
                generate_staging_from_source_tables=False,
                db_type=_current_db_type(),
            )

            total_files = (
                len(exported["dimensions"])
                + len(exported["facts"])
                + len(exported["staging"])
                + (1 if exported["schema"] else 0)
                + (1 if exported["sources"] else 0)
                + (1 if exported["lineage"] else 0)
            )

            return jsonify(
                {
                    "success": True,
                    "persisted": True,
                    "message": f"Đã export và lưu {total_files} file vào server.",
                    "exported": exported,
                }
            )

        # ------------------------------------------------------------------
        # Mode B: In-memory export only (default, no server writes)
        # ------------------------------------------------------------------
        dim_models = [dict_to_dim_model(d) for d in dims]
        fact_models = [dict_to_fact_model(f) for f in facts_payload]

        schema_yml = generate_dbt_schema_yml(dim_models, fact_models)
        lineage_md = generate_lineage_mermaid(dim_models, fact_models)
        sources_yml = None
        if db_service and db_service.config:
            cfg = db_service.config
            sources_yml = generate_dbt_sources_yml(
                dim_models,
                fact_models,
                schema_name=cfg.schema,
                database_name=cfg.database,
                db_type=cfg.dbtype,
                source_schema=getattr(cfg, "source_schema", None),
            )

        artifacts = {
            "dimensions": [
                {"name": f"{d.get('name')}.sql", "content": d.get("sql", "")}
                for d in dims
                if d.get("name") and d.get("sql") is not None
            ],
            "facts": [
                {"name": f"{f.get('name')}.sql", "content": f.get("sql", "")}
                for f in facts_payload
                if f.get("name") and f.get("sql") is not None
            ],
            "schema": {"name": "schema.yml", "content": schema_yml},
            "sources": {"name": "sources.yml", "content": sources_yml} if sources_yml else None,
            "lineage": {"name": "lineage.md", "content": lineage_md},
        }

        total_files = (
            len(artifacts["dimensions"])
            + len(artifacts["facts"])
            + 1  # schema
            + (1 if artifacts["sources"] else 0)
            + 1  # lineage
        )

        return jsonify(
            {
                "success": True,
                "persisted": False,
                "message": f"Đã generate {total_files} file trong bộ nhớ (không lưu server).",
                "artifacts": artifacts,
            }
        )

    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ============================================================================
# Execution Engine
# ============================================================================

@app.route("/api/execution/files", methods=["GET"])
def get_execution_files():
    """Get list of SQL files in models directory for execution"""
    model_dir = Path("models")
    staging_dir = model_dir / "staging"
    dim_dir = model_dir / "dimensions"
    fact_dir = model_dir / "facts"

    # Ensure directories exist
    staging_dir.mkdir(parents=True, exist_ok=True)
    dim_dir.mkdir(parents=True, exist_ok=True)
    fact_dir.mkdir(parents=True, exist_ok=True)

    def get_sql_files(directory):
        if not directory.exists():
            return []
        return sorted([f.name for f in directory.iterdir() if f.is_file() and f.suffix == ".sql"])

    return jsonify({
        "success": True,
        "staging": get_sql_files(staging_dir),
        "dimensions": get_sql_files(dim_dir),
        "facts": get_sql_files(fact_dir)
    })


@app.route("/api/dbt/existing-files", methods=["GET"])
def get_dbt_existing_files():
    """List existing dbt model files grouped by topic with parsed dimfact_model name."""
    if not db_service:
        return jsonify({"success": False, "error": "Database not connected"}), 400

    topic_dirs: list[tuple[str, Path]] = [
        ("staging", MODELS_DIR / "staging"),
        ("dimension", DIM_DIR),
        ("fact", FACT_DIR),
    ]

    model_pat = re.compile(r"(?im)^\s*--\s*dimfact_model:\s*([A-Za-z0-9_]+)\s*$")

    def _collect(directory: Path, topic: str) -> list[dict]:
        out: list[dict] = []
        if not directory.exists():
            return out
        for fp in sorted(directory.glob("*.sql"), key=lambda p: p.name.lower()):
            txt = ""
            try:
                txt = fp.read_text(encoding="utf-8")
            except Exception:
                txt = ""
            m = model_pat.search(txt)
            model_name = m.group(1) if m else fp.stem
            out.append({
                "filename": fp.name,
                "path": str(fp.relative_to(PROJECT_ROOT)),
                "model_name": model_name,
                "topic": topic,
            })
        return out

    payload = {topic: _collect(d, topic) for topic, d in topic_dirs}
    return jsonify({"success": True, **payload})

@app.route("/api/execution/run", methods=["POST"])
def run_execution_file():
    """Execute a single SQL file or raw SQL against the connected database"""
    if not db_service or not db_service.conn:
        return jsonify({"success": False, "error": "Database not connected. Please connect first."}), 400
        
    data = request.json
    filepath = data.get("filepath")
    raw_sql = data.get("raw_sql")
    
    if not filepath and not raw_sql:
        return jsonify({"success": False, "error": "Missing filepath or raw_sql parameter"}), 400
        
    import time
    start_time = time.time()
    
    try:
        if raw_sql:
            # Execute raw SQL directly
            sql_content = raw_sql
            exec_target = "Custom SQL"
        else:
            # Execute from file (strictly confined inside MODELS_DIR)
            models_root = MODELS_DIR.resolve()
            full_path = (MODELS_DIR / str(filepath)).resolve()
            try:
                full_path.relative_to(models_root)
            except ValueError:
                return jsonify({"success": False, "error": "Invalid filepath outside models/"}), 400
            if not full_path.is_file() or full_path.suffix != ".sql":
                return jsonify({"success": False, "error": f"File not found: {filepath}"}), 404

            sql_content = full_path.read_text(encoding="utf-8")
            exec_target = str(filepath)
            
        if not sql_content.strip():
            return jsonify({"success": False, "error": "SQL content is empty"}), 400
            
        db_service.execute_script(sql_content)
        
        execution_time = round((time.time() - start_time) * 1000)
        
        return jsonify({
            "success": True, 
            "message": f"Successfully executed {exec_target} in {execution_time}ms",
            "execution_time_ms": execution_time
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


def _ensure_dbt_profile() -> None:
    """
    Tự động tạo ~/.dbt/profiles.yml dựa trên cấu hình DB hiện tại (current_config),
    để tránh phải cấu hình tay trên mỗi máy.
    dbt-mysql dùng key khác (server, username) so với dbt-postgres (host, user, dbname).
    """
    from pathlib import Path as _P
    import yaml as _yaml

    global current_config
    if current_config is None:
        return

    home = _P.home()
    dbt_dir = home / ".dbt"
    dbt_dir.mkdir(parents=True, exist_ok=True)
    profiles_path = dbt_dir / "profiles.yml"

    dbtype = current_config.dbtype

    if dbtype == "mysql":
        dev_config = {
            "type": "mysql",
            "server": current_config.host,
            "port": current_config.port,
            "username": current_config.user,
            "password": current_config.password,
            "schema": current_config.schema or current_config.database,
            "threads": 1,  # 1 thread để tránh concurrent DDL lock trên MySQL
        }
    elif dbtype == "postgres":
        dev_config = {
            "type": "postgres",
            "host": current_config.host,
            "port": current_config.port,
            "user": current_config.user,
            "password": current_config.password,
            "dbname": current_config.database,
            "schema": current_config.schema,
            "threads": 4,
        }
    else:
        dev_config = {
            "type": dbtype,
            "host": current_config.host,
            "port": current_config.port,
            "user": current_config.user,
            "password": current_config.password,
            "dbname": current_config.database,
            "schema": current_config.schema,
            "threads": 4,
        }

    profile = {
        "dimfact_profile": {
            "target": "dev",
            "outputs": {"dev": dev_config},
        }
    }
    profiles_path.write_text(_yaml.dump(profile, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _ensure_dbt_sources_complete() -> None:
    """
    Đảm bảo models/sources.yml chứa đầy đủ tất cả các cặp source() đang được dùng trong models/*.sql.
    Điều này giúp tránh lỗi 'source not found' khi chạy dbt.
    """
    import re
    import yaml

    sources_path = MODELS_DIR / "sources.yml"
    sources_data = {"version": 2, "sources": []}
    if sources_path.exists():
        try:
            sources_data = yaml.safe_load(sources_path.read_text(encoding="utf-8")) or sources_data
        except Exception:
            pass

    if "sources" not in sources_data or sources_data["sources"] is None:
        sources_data["sources"] = []

    # Build index: (name -> entry), (name,table) -> bool
    source_index = {s.get("name"): s for s in sources_data["sources"] if isinstance(s, dict)}
    existing_pairs = set()

    # MySQL adapter yêu cầu database == schema. Chuẩn hoá toàn bộ sources hiện có.
    if current_config is not None and current_config.dbtype == "mysql":
        for s in sources_data["sources"]:
            if not isinstance(s, dict):
                continue
            schema_name = str(s.get("schema") or "").strip()
            database_name = str(s.get("database") or "").strip()

            if schema_name and database_name != schema_name:
                s["database"] = schema_name
            elif database_name and not schema_name:
                s["schema"] = database_name
                s["database"] = database_name
    for s in sources_data["sources"]:
        if not isinstance(s, dict):
            continue
        name = s.get("name")
        for t in s.get("tables", []) or []:
            existing_pairs.add((name, t.get("name")))

    # Regex để tìm source('src','table')
    pattern = re.compile(r"source\(\s*'([^']+)'\s*,\s*'([^']+)'\s*\)")

    found_pairs = set()
    for sql_file in MODELS_DIR.rglob("*.sql"):
        try:
            text = sql_file.read_text(encoding="utf-8")
        except Exception:
            continue
        for src_name, tbl_name in pattern.findall(text):
            found_pairs.add((src_name, tbl_name))

    # Thêm các cặp mới
    for src_name, tbl_name in sorted(found_pairs):
        if (src_name, tbl_name) in existing_pairs:
            continue
        src_entry = source_index.get(src_name)
        if not src_entry:
            # Tạo source mới với database/schema từ DB hiện tại nếu có
            db = current_config
            if db and db.dbtype == "mysql":
                # MySQL: dbt-mysql dùng 'schema' = tên MySQL database (không có database-above-schema)
                # và yêu cầu database == schema.
                src_schema = getattr(db, "source_schema", None) or db.schema or db.database
                src_database = src_schema
            else:
                src_schema = getattr(db, "source_schema", None) or getattr(db, "schema", None)
                src_database = getattr(db, "database", None)
            src_entry = {
                "name": src_name,
                "database": src_database,
                "schema": src_schema,
                "description": f"Source data from {getattr(db, 'dbtype', 'db')}" if db else "",
                "tables": [],
            }
            sources_data["sources"].append(src_entry)
            source_index[src_name] = src_entry
        if src_entry.get("tables") is None:
            src_entry["tables"] = []
        src_entry["tables"].append(
            {
                "name": tbl_name,
                "description": f"Raw source table: {tbl_name}",
            }
        )
        existing_pairs.add((src_name, tbl_name))

    # Cập nhật schema: raw khi chạy staging (đọc raw), staging khi chạy dim/fact (đọc staging)
    # _current_run_kind được set trước gọi từ dbt write-and-run
    run_kind = globals().get("_current_run_kind", "")
    if current_config and getattr(current_config, "source_schema", None):
        src_schema = current_config.source_schema
        for s in sources_data.get("sources") or []:
            if not isinstance(s, dict):
                continue
            if run_kind == "staging" and s.get("name") == "raw":
                s["schema"] = src_schema
            elif run_kind in ("dimension", "fact") and s.get("name") == "staging":
                s["schema"] = src_schema

    # Ghi lại file nếu có thay đổi
    sources_path.write_text(yaml.dump(sources_data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _ensure_dbt_ref_models() -> None:
    """
    Đảm bảo các ref('...') cơ bản có model tương ứng trong models/.

        Lưu ý: KHÔNG auto-create staging models tại đây.
        Staging phải được quản lý độc lập và lấy từ DB/source('staging', ...).
    """
    import re

    # Tìm tất cả ref('name') trong models/**/*.sql
    pattern = re.compile(r"ref\(\s*'([^']+)'\s*\)")
    ref_names: set[str] = set()

    for sql_file in MODELS_DIR.rglob("*.sql"):
        try:
            text = sql_file.read_text(encoding="utf-8")
        except Exception:
            continue
        for name in pattern.findall(text):
            ref_names.add(name)

    # Với mỗi ref name, nếu chưa có file model tương ứng thì tạo stub (theo pattern)
    for ref_name in sorted(ref_names):
        # Pattern: dim_* → stub dimension (Kimball unknown record -1)
        if ref_name.startswith("dim_"):
            model_path = MODELS_DIR / "dimensions" / f"{ref_name}.sql"
            if not model_path.exists():
                sk_col = f"sk_{ref_name[4:]}"  # dim_hoc_vien → sk_hoc_vien
                stub = [
                    "{{ config(materialized='view') }}",
                    "-- STUB: Dimension chưa tạo. Trả về Unknown record (Kimball -1).",
                    "select",
                    f"    -1 as {sk_col},",
                    '    cast(-1 as bigint) as "userId_nk",',
                    "    cast('1900-01-01' as timestamp) as effective_date,",
                    "    cast('9999-12-31' as timestamp) as expiry_date",
                ]
                model_path.parent.mkdir(parents=True, exist_ok=True)
                model_path.write_text("\n".join(stub), encoding="utf-8")

        # NOTE: do not auto-create stg_* models in this helper.


def _ensure_dbt_packages() -> None:
    """
    Đảm bảo packages.yml có dbt_utils và đã chạy dbt deps.
    Điều này giúp tránh lỗi 'dbt_utils is undefined' trên mọi máy.
    """
    import yaml

    packages_path = PROJECT_ROOT / "packages.yml"
    packages_data = {}
    if packages_path.exists():
        try:
            packages_data = yaml.safe_load(packages_path.read_text(encoding="utf-8")) or {}
        except Exception:
            packages_data = {}

    if "packages" not in packages_data or packages_data["packages"] is None:
        packages_data["packages"] = []

    # Không tự động thêm dbt_utils (gây lỗi version với dbt-mysql 1.7.x)
    # Chỉ chạy dbt deps nếu packages.yml có entries thực sự

    # Chạy dbt deps để tải packages (an toàn gọi nhiều lần)
    try:
        run(
            ["dbt", "deps", "--project-dir", str(PROJECT_ROOT)],
            stdout=PIPE,
            stderr=PIPE,
            text=True,
        )
    except FileNotFoundError:
        # Nếu không có dbt, lỗi sẽ được báo khi chạy dbt run
        return


_ANSI_ESC = re.compile(r'\x1b\[[0-9;]*[a-zA-Z]|\x1b\[\?[0-9;]*[a-zA-Z]|\x1b[()][AB012]')


def _strip_ansi(text: str) -> str:
    """Xoá toàn bộ ANSI escape sequences (màu terminal) khỏi chuỗi."""
    return _ANSI_ESC.sub('', text)


_NOISE_KEYWORDS = ("RequestsDependencyWarning", "urllib3", "chardet", "InsecureRequestWarning")


def _dbt_error_from_output(stdout: str, stderr: str, exit_code: int) -> str:
    """Rút đoạn lỗi hữu ích từ stdout/stderr của dbt khi exit_code != 0.

    Ưu tiên:
    1. Context block ngay sau 'Encountered an error' trong stdout
    2. Dòng chứa Compilation/Runtime/Database Error
    3. Stderr thực sự (bỏ qua noise)
    4. Bất kỳ dòng stdout chứa từ khoá lỗi
    """
    def clean(lines: list) -> list:
        return [
            _strip_ansi(ln).strip()
            for ln in lines
            if not any(k in ln for k in _NOISE_KEYWORDS)
        ]

    out_lines = clean((stdout or "").splitlines())
    err_lines = clean((stderr or "").splitlines())

    # 1. Context sau 'Encountered an error'
    for i, ln in enumerate(out_lines):
        if 'encountered an error' in ln.lower():
            context = [l for l in out_lines[i:i + 8] if l]
            return '\n'.join(context)

    # 2. Dòng Compilation/Runtime/Database Error
    for ln in out_lines:
        low = ln.lower()
        if any(k in low for k in ('compilation error', 'runtime error', 'database error', 'parsing error')):
            return ln

    # 3. Stderr thực sự
    real_err = [ln for ln in err_lines if ln]
    if real_err:
        return '\n'.join(real_err[:6])

    # 4. Fallback stdout
    for ln in out_lines:
        if any(k in ln.lower() for k in ('error', 'fail', 'exception', 'syntax')):
            return ln
    if out_lines:
        return out_lines[-1]
    return f"dbt run thất bại (exit_code={exit_code}). Xem log bên dưới."


_DBT_ERROR_HEADER_RE = re.compile(
    r"(?P<etype>Compilation|Runtime|Database|Parsing)\s+Error(?:\s+in\s+(?P<rtype>model|test|seed|snapshot)\s+(?P<model>[A-Za-z0-9_\.]+))?(?:\s+\((?P<file>[^\)]+)\))?",
    re.IGNORECASE,
)
_DBT_LINE_HINT_RE = re.compile(r"\bline\s+(?P<line>\d+)\b", re.IGNORECASE)
_DBT_COL_HINT_RE = re.compile(r"\bcolumn\s+(?P<col>\d+)\b", re.IGNORECASE)


def _parse_dbt_diagnostics(output: str, max_items: int = 20) -> list[dict]:
    """Parse dbt stderr/stdout into structured diagnostics for UI highlighting."""
    lines = [_strip_ansi(ln).rstrip() for ln in (output or "").splitlines()]
    diagnostics: list[dict] = []
    seen: set[tuple] = set()

    i = 0
    while i < len(lines) and len(diagnostics) < max_items:
        raw = lines[i]
        ln = raw.strip()
        if not ln:
            i += 1
            continue

        header = _DBT_ERROR_HEADER_RE.search(ln)
        if header:
            err_type = (header.group("etype") or "unknown").lower()
            resource_type = (header.group("rtype") or "").lower() or None
            model_name = header.group("model")
            file_hint = header.group("file")

            detail_lines: list[str] = []
            j = i + 1
            while j < len(lines) and len(detail_lines) < 6:
                nxt = lines[j].strip()
                if not nxt:
                    if detail_lines:
                        break
                    j += 1
                    continue
                if _DBT_ERROR_HEADER_RE.search(nxt):
                    break
                if nxt.lower().startswith("finished running") or nxt.lower().startswith("done."):
                    break
                detail_lines.append(nxt)
                j += 1

            search_blob = " ".join([ln] + detail_lines)
            line_no = None
            col_no = None

            lm = _DBT_LINE_HINT_RE.search(search_blob)
            if lm:
                try:
                    line_no = int(lm.group("line"))
                except Exception:
                    line_no = None

            cm = _DBT_COL_HINT_RE.search(search_blob)
            if cm:
                try:
                    col_no = int(cm.group("col"))
                except Exception:
                    col_no = None

            if not file_hint:
                fm = re.search(r"([A-Za-z0-9_./\\-]+\.(?:sql|yml|yaml))", search_blob)
                if fm:
                    file_hint = fm.group(1)

            message = detail_lines[0] if detail_lines else ln
            snippet = "\n".join(detail_lines[:4]) if detail_lines else None
            diag = {
                "severity": "error",
                "error_type": err_type,
                "resource_type": resource_type,
                "model": model_name,
                "file": file_hint,
                "line": line_no,
                "column": col_no,
                "message": message,
                "snippet": snippet,
            }
            key = (
                diag.get("error_type"),
                diag.get("model"),
                diag.get("file"),
                diag.get("line"),
                diag.get("message"),
            )
            if key not in seen:
                seen.add(key)
                diagnostics.append(diag)

            i = j if j > i else i + 1
            continue

        low = ln.lower()
        if (
            "encountered an error" in low
            or ("jinja" in low and "error" in low)
            or " is undefined" in low
        ):
            line_no = None
            col_no = None
            lm = _DBT_LINE_HINT_RE.search(ln)
            if lm:
                try:
                    line_no = int(lm.group("line"))
                except Exception:
                    line_no = None
            cm = _DBT_COL_HINT_RE.search(ln)
            if cm:
                try:
                    col_no = int(cm.group("col"))
                except Exception:
                    col_no = None

            diag = {
                "severity": "error",
                "error_type": "compilation" if "jinja" in low or "undefined" in low else "unknown",
                "resource_type": None,
                "model": None,
                "file": None,
                "line": line_no,
                "column": col_no,
                "message": ln,
                "snippet": None,
            }
            key = (
                diag.get("error_type"),
                diag.get("line"),
                diag.get("column"),
                diag.get("message"),
            )
            if key not in seen:
                seen.add(key)
                diagnostics.append(diag)

        i += 1

    return diagnostics


def _preview_text_artifact(path: Path, max_chars: int = 40000) -> dict | None:
    """Read artifact file for UI preview with safe truncation."""
    if not path.exists() or not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None

    truncated = False
    if len(text) > max_chars:
        truncated = True
        text = text[:max_chars] + "\n-- [truncated]"

    try:
        rel_path = str(path.relative_to(PROJECT_ROOT))
    except Exception:
        rel_path = str(path)

    return {
        "path": rel_path,
        "content": text,
        "truncated": truncated,
    }


def _collect_compiled_sql_artifacts(select_expr: str | None, max_files: int = 6) -> list[dict]:
    """Collect compiled SQL artifacts after `dbt compile` for template debug preview."""
    compiled_root = PROJECT_ROOT / "target" / "compiled"
    if not compiled_root.exists():
        return []

    selectors: set[str] = set()
    for token in re.split(r"[\s,]+", (select_expr or "").strip()):
        tok = token.strip()
        if not tok:
            continue
        tok = tok.lstrip("+@")
        if ":" in tok:
            tok = tok.split(":", 1)[1]
        tok = tok.replace("*", "").split(".")[-1]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", tok):
            selectors.add(tok.lower())

    try:
        candidates = sorted(
            compiled_root.rglob("*.sql"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
    except Exception:
        candidates = list(compiled_root.rglob("*.sql"))

    artifacts: list[dict] = []
    for p in candidates:
        stem = p.stem.lower()
        if selectors and stem not in selectors:
            continue
        preview = _preview_text_artifact(p, max_chars=60000)
        if not preview:
            continue
        artifacts.append({"name": p.stem, **preview})
        if len(artifacts) >= max_files:
            break

    if not artifacts and selectors:
        for p in candidates:
            stem = p.stem.lower()
            if not any(sel in stem for sel in selectors):
                continue
            preview = _preview_text_artifact(p, max_chars=60000)
            if not preview:
                continue
            artifacts.append({"name": p.stem, **preview})
            if len(artifacts) >= max_files:
                break

    return artifacts


def _dbt_project_model_stems(project_root: Path) -> set[str]:
    """dbt node name = stem of models/**/*.sql (excludes .runtime/)."""
    out: set[str] = set()
    models = project_root / "models"
    if not models.is_dir():
        return out
    for path in models.rglob("*.sql"):
        if ".runtime" in path.parts:
            continue
        stem = path.stem
        if stem:
            out.add(stem)
    return out


def _resolve_dbt_runner_select_name(requested: str, project_root: Path) -> tuple[str, str | None]:
    """
    Align --select with Airflow/CLI: argument must be the model name (SQL file stem).
    If the user passes a raw landing table name but the repo has stg_<name>.sql, select that model.
    """
    name = (requested or "").strip()
    if not name:
        return name, None
    stems = _dbt_project_model_stems(project_root)
    if name in stems:
        return name, None
    cand = f"stg_{name}"
    if cand in stems:
        return cand, (
            f"Chọn model '{cand}' thay cho '{name}'. "
            "dbt --select phải là tên model (stem file trong models/), không phải tên bảng raw trong macro."
        )
    nlo = name.lower()
    for stem in stems:
        if stem.lower() == f"stg_{nlo}":
            return stem, (
                f"Chọn model '{stem}' thay cho '{name}' (file staging trong project)."
            )
    return name, None


@app.route("/api/dbt/run", methods=["POST"])
def dbt_run_model():
    """
    Chạy dbt run cho một model (vd: dim_khach, fact_xxx) sử dụng project Dimfact hiện tại.
    Dùng profile tạm thời và đồng bộ sources.yml theo cấu hình hiện tại trong phạm vi 1 lần chạy.
    Không giữ thay đổi sources.yml trên server sau khi chạy xong.
    """
    data = request.get_json() or {}
    # Accept both legacy keys (schema/source_schema) and UI keys (output_schema/input_schema).
    req_schema = (data.get("schema") or data.get("output_schema") or "").strip() or None
    req_source_schema = (data.get("source_schema") or data.get("input_schema") or "").strip() or None
    if not req_source_schema or not req_schema:
        return jsonify({
            "success": False,
            "error": "Thiếu schema nguồn/đích. Vui lòng chọn đầy đủ input_schema và output_schema trên UI.",
        }), 200
    allow_project_mutation = bool(data.get("allow_project_mutation", False))
    model_requested = (data.get("model") or "").strip()
    if not model_requested:
        return jsonify({"success": False, "error": "Thiếu tên model (vd: dim_khach)"}), 400
    model, resolve_note = _resolve_dbt_runner_select_name(model_requested, PROJECT_ROOT)

    sources_backup: tuple[bool, str] | None = None
    temp_profile_dir: tempfile.TemporaryDirectory | None = None

    # Always sync sources.yml for this run, then restore it in finally.
    # Optional project mutation mode controls extra helpers (refs/packages).
    try:
        sources_backup = _backup_text_file(MODELS_DIR / "sources.yml")
        _ensure_dbt_sources_complete()
        if allow_project_mutation:
            _ensure_dbt_ref_models()
            _ensure_dbt_packages()
    except Exception as e:
        print("Failed to auto-configure dbt project:", e)

    # Always prefer temporary profile dir to avoid persistent ~/.dbt writes.
    try:
        if current_config is not None:
            temp_profile_dir = _build_temp_profile_dir()
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Không thể tạo profile dbt tạm thời: {e}",
        }), 200

    try:
        env = {**os.environ, "PYTHONWARNINGS": "ignore"}
        if temp_profile_dir is not None:
            env["DBT_PROFILES_DIR"] = temp_profile_dir.name
        # UI runner chạy đúng model user chọn, schema đọc/ghi lấy từ input/output trên UI.
        select_arg = model
        # Batch-scoped id for idempotent CDC processing inside dbt templates.
        # In this app, each /api/dbt/run request represents one "batch".
        batch_id = uuid4().hex[:8]
        run_id = batch_id
        vars_json = "{}"
        if current_config:
            kind = (
                "staging"
                if model.startswith("stg_")
                else "fact"
                if model.startswith("fact_")
                else "dimension"
            )
            vars_json = _agent_json.dumps(
                _build_dbt_vars(
                    kind,
                    cfg={},
                    req_schema=req_schema,
                    req_source_schema=req_source_schema,
                    batch_id=batch_id,
                    run_id=run_id,
                )
            )
        cmd = ["dbt", "run", "--project-dir", str(PROJECT_ROOT), "--select", select_arg, "--vars", vars_json]
        proc = run(
            cmd,
            stdout=PIPE,
            stderr=PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        success = proc.returncode == 0
        error_msg = None if success else _dbt_error_from_output(
            proc.stdout or "", proc.stderr or "", proc.returncode
        )

        # Strip ANSI trước khi trả về cho frontend
        clean_stdout = _strip_ansi(proc.stdout or "")
        clean_stderr = _strip_ansi(proc.stderr or "")
        if resolve_note:
            clean_stdout = f"[dimfact] {resolve_note}\n" + clean_stdout
        body = {
            "success": success,
            "exit_code": proc.returncode,
            "stdout": clean_stdout,
            "stderr": clean_stderr,
            "select": model,
            "input_schema": req_source_schema,
            "output_schema": req_schema,
        }
        if model_requested != model:
            body["model_requested"] = model_requested
        if resolve_note:
            body["resolve_note"] = resolve_note
        if error_msg:
            body["error"] = _strip_ansi(error_msg)

        # Luôn trả 200: dbt lỗi = business-logic failure, không phải server error.
        # Trả 400 khiến apiCall ném exception và frontend mất toàn bộ stdout/stderr.
        return jsonify(body), 200
    except FileNotFoundError:
        return jsonify(
            {
                "success": False,
                "error": "Không tìm thấy lệnh 'dbt'. Hãy cài đặt dbt-core (vd: pip install 'dbt-core[postgres]') trong môi trường server.",
            }
        ), 200
    finally:
        if temp_profile_dir is not None:
            try:
                temp_profile_dir.cleanup()
            except Exception:
                pass
        if sources_backup is not None:
            _restore_text_file(MODELS_DIR / "sources.yml", sources_backup[0], sources_backup[1])


def _resolve_metadata_schema() -> str:
    """Resolve metadata_schema consistently with _build_dbt_vars (dbt_project.yml -> current_config -> fallback)."""
    schemas = _load_project_schema_vars()
    proj_meta = schemas.get("metadata_schema")
    if isinstance(proj_meta, str) and proj_meta.strip():
        return proj_meta.strip()
    if current_config and getattr(current_config, "metadata_schema", None):
        return str(current_config.metadata_schema).strip()
    base = (current_config.schema if current_config and current_config.schema else "dimfact").strip()
    return f"{base}_meta"


@app.route("/api/test-lab/watermark-debug", methods=["GET"])
def api_test_lab_watermark_debug():
    """
    Test Lab: Debug pipeline watermarks (pipeline_state).

    Query params:
      - pipeline_name (optional)
      - limit (optional, default=50)
    """
    global db_service, current_config
    if not db_service or not current_config:
        return jsonify({"success": False, "error": "Chưa kết nối database"}), 400

    try:
        pipeline_name = (request.args.get("pipeline_name") or "").strip()
        limit = int(request.args.get("limit") or 50)
        limit = max(1, min(500, limit))

        md_schema = _resolve_metadata_schema()
        if not md_schema or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", md_schema):
            return jsonify({"success": False, "error": "metadata_schema không hợp lệ"}), 400

        if pipeline_name and not re.match(r"^[A-Za-z0-9_.-]+$", pipeline_name):
            return jsonify({"success": False, "error": "pipeline_name không hợp lệ"}), 400

        result = _test_lab_fetch_pipeline_state_rows(md_schema, pipeline_name, limit)
        return jsonify({"success": True, "rows": result, "metadata_schema": md_schema})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


def _test_lab_fetch_pipeline_state_rows(md_schema: str, pipeline_name: str = "", limit: int = 500) -> list[dict]:
    """Read pipeline_state rows for Test Lab endpoints."""
    if not db_service:
        return []
    if not md_schema or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", md_schema):
        raise ValueError("metadata_schema không hợp lệ")
    lim = max(1, min(5000, int(limit or 500)))
    if pipeline_name and not re.match(r"^[A-Za-z0-9_.-]+$", pipeline_name):
        raise ValueError("pipeline_name không hợp lệ")
    try:
        if pipeline_name:
            rows = db_service._execute(
                f"SELECT pipeline_name, last_log_file, last_log_pos, updated_at "
                f"FROM {md_schema}.pipeline_state WHERE pipeline_name = '{pipeline_name}' "
                f"LIMIT {lim}"
            )
        else:
            rows = db_service._execute(
                f"SELECT pipeline_name, last_log_file, last_log_pos, updated_at "
                f"FROM {md_schema}.pipeline_state ORDER BY pipeline_name LIMIT {lim}"
            )
    except Exception as exc:
        msg = str(exc).lower()
        if "does not exist" in msg or "doesn't exist" in msg or "undefinedtable" in msg:
            return []
        raise
    out: list[dict] = []
    for r in rows or []:
        out.append({
            "pipeline_name": r[0],
            "last_log_file": str(r[1]).strip() if r[1] is not None else "",
            "last_log_pos": int(r[2]) if r[2] is not None else 0,
            "updated_at": str(r[3]) if r[3] is not None else None,
        })
    return out


@app.route("/api/test-lab/replay-range", methods=["POST"])
def api_test_lab_replay_range():
    """
    Test Lab: Replay một khoảng CDC bằng (replay_from_log_file,pos) -> (replay_to_log_file,pos).

    Body (JSON):
      - models: ["stg_x", "dim_y", ...] (optional nếu có `select`)
      - select: "stg_x dim_y" (optional)
      - from_log_file: bigint (required)
      - from_log_pos: bigint (required)
      - to_log_file: bigint (required)
      - to_log_pos: bigint (required)
      - run_tests: bool (optional)
      - allow_project_mutation: bool (optional)
      - context: "staging"|"dimension"|"fact" (optional; nếu thiếu sẽ tự infer từ models)
    """
    data = request.get_json() or {}
    _apply_output_config_from_request(data)
    allow_project_mutation = bool(data.get("allow_project_mutation", False))

    models = data.get("models") or []
    if isinstance(models, str):
        models = [models]
    select_expr = (data.get("select") or "").strip()
    if not select_expr and models:
        select_expr = " ".join([(m or "").strip() for m in models if (m or "").strip()])
    select_expr = select_expr.strip()
    if not select_expr:
        return jsonify({"success": False, "error": "Thiếu select/models"}), 400

    from_log_file = data.get("from_log_file")
    from_log_pos = data.get("from_log_pos")
    to_log_file = data.get("to_log_file")
    to_log_pos = data.get("to_log_pos")
    if from_log_file is None or from_log_pos is None or to_log_file is None or to_log_pos is None:
        return jsonify({"success": False, "error": "Thiếu replay_from/replay_to (from_log_file/from_log_pos/to_log_file/to_log_pos)"}), 400

    try:
        # normalize to int where possible
        from_log_file = int(from_log_file)
        from_log_pos = int(from_log_pos)
        to_log_file = int(to_log_file)
        to_log_pos = int(to_log_pos)
    except Exception:
        return jsonify({"success": False, "error": "from/to_log_file/pos phải là số nguyên"}), 400

    # Infer context if not provided
    context = (data.get("context") or "").strip().lower()
    if not context:
        first = (models[0] if models else select_expr.split()[0]).strip()
        if first.startswith("stg_"):
            context = "staging"
        elif first.startswith("dim_"):
            context = "dimension"
        elif first.startswith("fact_"):
            context = "fact"
        else:
            context = "dimension"

    if context not in ("staging", "dimension", "fact"):
        return jsonify({"success": False, "error": "context không hợp lệ"}), 400

    sources_backup: tuple[bool, str] | None = None
    temp_profile_dir: tempfile.TemporaryDirectory | None = None

    # Always sync sources.yml for this run, then restore it in finally.
    try:
        sources_backup = _backup_text_file(MODELS_DIR / "sources.yml")
        _ensure_dbt_sources_complete()
        if allow_project_mutation:
            _ensure_dbt_ref_models()
            _ensure_dbt_packages()
    except Exception as e:
        print("Failed to auto-configure dbt project for replay:", e)

    try:
        if current_config is not None:
            temp_profile_dir = _build_temp_profile_dir()
    except Exception as e:
        return jsonify({"success": False, "error": f"Không thể tạo profile dbt tạm thời: {e}"}), 200

    try:
        env = {**os.environ, "PYTHONWARNINGS": "ignore"}
        if temp_profile_dir is not None:
            env["DBT_PROFILES_DIR"] = temp_profile_dir.name

        batch_id = uuid4().hex[:8]
        run_id = batch_id

        cfg = _get_config_for_context(context)
        vars_json = _agent_json.dumps(
            _build_dbt_vars(
                context,
                cfg=cfg,
                batch_id=batch_id,
                run_id=run_id,
                extra={
                    # replay cursor overrides used by staging_latest incremental filter
                    "replay_from_log_file": from_log_file,
                    "replay_from_log_pos": from_log_pos,
                    "replay_to_log_file": to_log_file,
                    "replay_to_log_pos": to_log_pos,
                },
            )
        )

        select_tokens = shlex.split(select_expr) if select_expr else []
        cmd = ["dbt", "run", "--project-dir", str(PROJECT_ROOT), "--select", *select_tokens, "--vars", vars_json]
        proc = run(
            cmd,
            stdout=PIPE,
            stderr=PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

        success = proc.returncode == 0
        error_msg = None if success else _dbt_error_from_output(proc.stdout or "", proc.stderr or "", proc.returncode)

        clean_stdout = _strip_ansi(proc.stdout or "")
        clean_stderr = _strip_ansi(proc.stderr or "")
        body = {
            "success": success,
            "exit_code": proc.returncode,
            "stdout": clean_stdout,
            "stderr": clean_stderr,
            "replay": {
                "from_log_file": from_log_file,
                "from_log_pos": from_log_pos,
                "to_log_file": to_log_file,
                "to_log_pos": to_log_pos,
            },
            "batch_id": batch_id,
            "run_id": run_id,
        }
        if error_msg:
            body["error"] = _strip_ansi(error_msg)

        run_tests = bool(data.get("run_tests", False))
        if success and run_tests:
            cmd2 = ["dbt", "test", "--project-dir", str(PROJECT_ROOT), "--select", *select_tokens, "--vars", vars_json]
            proc2 = run(cmd2, stdout=PIPE, stderr=PIPE, text=True, encoding="utf-8", errors="replace", env=env)
            # Don’t fail hard on tests: return extra info.
            body["test"] = {
                "success": proc2.returncode == 0,
                "exit_code": proc2.returncode,
                "stdout": _strip_ansi(proc2.stdout or ""),
                "stderr": _strip_ansi(proc2.stderr or ""),
            }

        return jsonify(body), 200
    except FileNotFoundError:
        return jsonify({"success": False, "error": "Không tìm thấy lệnh 'dbt'. Cài dbt-core trong môi trường server."}), 200
    finally:
        if temp_profile_dir is not None:
            try:
                temp_profile_dir.cleanup()
            except Exception:
                pass
        if sources_backup is not None:
            _restore_text_file(MODELS_DIR / "sources.yml", sources_backup[0], sources_backup[1])


@app.route("/api/test-lab/state-diff", methods=["POST"])
def api_test_lab_state_diff():
    """
    Compare pipeline_state snapshot from client with current DB snapshot.

    Body:
      - baseline_rows: [{ pipeline_name, last_log_file, last_log_pos }]
      - pipeline_name: optional filter
      - limit: optional
    """
    global db_service, current_config
    if not db_service or not current_config:
        return jsonify({"success": False, "error": "Chưa kết nối database"}), 400

    try:
        data = request.get_json() or {}
        pipeline_name = (data.get("pipeline_name") or "").strip()
        limit = int(data.get("limit") or 500)
        baseline_rows = data.get("baseline_rows") or []
        if not isinstance(baseline_rows, list):
            return jsonify({"success": False, "error": "baseline_rows phải là array"}), 400
        if pipeline_name and not re.match(r"^[A-Za-z0-9_.-]+$", pipeline_name):
            return jsonify({"success": False, "error": "pipeline_name không hợp lệ"}), 400

        md_schema = _resolve_metadata_schema()
        current_rows = _test_lab_fetch_pipeline_state_rows(md_schema, pipeline_name, limit)

        before_map: dict[str, dict] = {}
        for r in baseline_rows:
            if not isinstance(r, dict):
                continue
            pn = str(r.get("pipeline_name") or "").strip()
            if not pn:
                continue
            try:
                lf = r.get("last_log_file")
                before_map[pn] = {
                    "pipeline_name": pn,
                    "last_log_file": str(lf).strip() if lf is not None and str(lf).strip() != "" else "",
                    "last_log_pos": int(r.get("last_log_pos") or 0),
                }
            except Exception:
                continue

        after_map = {r["pipeline_name"]: r for r in current_rows}
        changed = []
        added = []
        removed = []

        for pn, after in after_map.items():
            before = before_map.get(pn)
            if not before:
                added.append({"pipeline_name": pn, "after": after})
                continue
            if str(before.get("last_log_file") or "") != str(after.get("last_log_file") or "") or int(before.get("last_log_pos") or 0) != int(after.get("last_log_pos") or 0):
                changed.append({"pipeline_name": pn, "before": before, "after": after})

        for pn, before in before_map.items():
            if pn not in after_map:
                removed.append({"pipeline_name": pn, "before": before})

        return jsonify({
            "success": True,
            "metadata_schema": md_schema,
            "counts": {
                "baseline": len(before_map),
                "current": len(after_map),
                "changed": len(changed),
                "added": len(added),
                "removed": len(removed),
            },
            "changed": changed,
            "added": added,
            "removed": removed,
            "current_rows": current_rows,
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/test-lab/idempotency-check", methods=["POST"])
def api_test_lab_idempotency_check():
    """
    Run dbt twice with same select + vars, compare pipeline_state snapshots.
    If state after run #1 == after run #2 then idempotent (state-level).
    """
    global db_service, current_config
    if not db_service or not current_config:
        return jsonify({"success": False, "error": "Chưa kết nối database"}), 400

    data = request.get_json() or {}
    _apply_output_config_from_request(data)
    allow_project_mutation = bool(data.get("allow_project_mutation", False))
    run_tests = bool(data.get("run_tests", False))
    context = (data.get("context") or "dimension").strip().lower()
    if context not in ("staging", "dimension", "fact"):
        return jsonify({"success": False, "error": "context không hợp lệ"}), 400

    models = data.get("models") or []
    if isinstance(models, str):
        models = [models]
    select_expr = (data.get("select") or "").strip()
    if not select_expr and models:
        select_expr = " ".join([(m or "").strip() for m in models if (m or "").strip()])
    if not select_expr:
        return jsonify({"success": False, "error": "Thiếu select/models"}), 400

    md_schema = _resolve_metadata_schema()
    pipeline_name = (data.get("pipeline_name") or "").strip()
    if pipeline_name and not re.match(r"^[A-Za-z0-9_.-]+$", pipeline_name):
        return jsonify({"success": False, "error": "pipeline_name không hợp lệ"}), 400
    try:
        limit = int(data.get("limit") or 500)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "limit không hợp lệ"}), 400

    from_log_file = data.get("from_log_file")
    from_log_pos = data.get("from_log_pos")
    to_log_file = data.get("to_log_file")
    to_log_pos = data.get("to_log_pos")
    try:
        if from_log_file is not None:
            from_log_file = int(from_log_file)
        if from_log_pos is not None:
            from_log_pos = int(from_log_pos)
        if to_log_file is not None:
            to_log_file = int(to_log_file)
        if to_log_pos is not None:
            to_log_pos = int(to_log_pos)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "from/to log_file và log_pos phải là số nguyên"}), 400

    sources_backup: tuple[bool, str] | None = None
    temp_profile_dir: tempfile.TemporaryDirectory | None = None

    try:
        sources_backup = _backup_text_file(MODELS_DIR / "sources.yml")
        _ensure_dbt_sources_complete()
        if allow_project_mutation:
            _ensure_dbt_ref_models()
            _ensure_dbt_packages()
    except Exception as e:
        print("Failed to auto-configure dbt project for idempotency check:", e)

    try:
        if current_config is not None:
            temp_profile_dir = _build_temp_profile_dir()
    except Exception as e:
        return jsonify({"success": False, "error": f"Không thể tạo profile dbt tạm thời: {e}"}), 200

    try:
        env = {**os.environ, "PYTHONWARNINGS": "ignore"}
        if temp_profile_dir is not None:
            env["DBT_PROFILES_DIR"] = temp_profile_dir.name

        cfg = _get_config_for_context(context)

        replay_vars: dict[str, int] = {}
        if from_log_file is not None and from_log_pos is not None:
            replay_vars["replay_from_log_file"] = int(from_log_file)
            replay_vars["replay_from_log_pos"] = int(from_log_pos)
        if to_log_file is not None and to_log_pos is not None:
            replay_vars["replay_to_log_file"] = int(to_log_file)
            replay_vars["replay_to_log_pos"] = int(to_log_pos)

        before = _test_lab_fetch_pipeline_state_rows(md_schema, pipeline_name, limit)

        def _run_once(tag: str) -> dict:
            run_batch_id = uuid4().hex[:8]
            vars_json = _agent_json.dumps(
                _build_dbt_vars(
                    context,
                    cfg=cfg,
                    batch_id=run_batch_id,
                    run_id=run_batch_id,
                    extra={
                        "metadata_schema": md_schema,
                        **replay_vars,
                    },
                )
            )
            select_tokens = shlex.split(select_expr) if select_expr else []
            cmd = ["dbt", "run", "--project-dir", str(PROJECT_ROOT), "--select", *select_tokens, "--vars", vars_json]
            proc = run(cmd, stdout=PIPE, stderr=PIPE, text=True, encoding="utf-8", errors="replace", env=env)
            run_result = {
                "tag": tag,
                "success": proc.returncode == 0,
                "exit_code": proc.returncode,
                "stdout": _strip_ansi(proc.stdout or ""),
                "stderr": _strip_ansi(proc.stderr or ""),
                "batch_id": run_batch_id,
            }
            if run_tests and proc.returncode == 0:
                tproc = run(
                    ["dbt", "test", "--project-dir", str(PROJECT_ROOT), "--select", *select_tokens, "--vars", vars_json],
                    stdout=PIPE,
                    stderr=PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                )
                run_result["test"] = {
                    "success": tproc.returncode == 0,
                    "exit_code": tproc.returncode,
                    "stdout": _strip_ansi(tproc.stdout or ""),
                    "stderr": _strip_ansi(tproc.stderr or ""),
                }
            return run_result

        run1 = _run_once("run_1")
        after_run1 = _test_lab_fetch_pipeline_state_rows(md_schema, pipeline_name, limit)
        if not run1["success"]:
            return jsonify({
                "success": False,
                "idempotent": False,
                "error": "Run #1 failed",
                "run_1": run1,
                "before_rows": before,
                "after_run_1_rows": after_run1,
            }), 200

        run2 = _run_once("run_2")
        after_run2 = _test_lab_fetch_pipeline_state_rows(md_schema, pipeline_name, limit)

        if not run2["success"]:
            return jsonify({
                "success": False,
                "idempotent": False,
                "error": "Run #2 failed",
                "run_1": run1,
                "run_2": run2,
                "after_run_1_rows": after_run1,
                "after_run_2_rows": after_run2,
            }), 200

        map1 = {r["pipeline_name"]: (str(r.get("last_log_file") or ""), int(r.get("last_log_pos") or 0)) for r in after_run1}
        map2 = {r["pipeline_name"]: (str(r.get("last_log_file") or ""), int(r.get("last_log_pos") or 0)) for r in after_run2}
        delta = []
        for pn in sorted(set(map1.keys()) | set(map2.keys())):
            v1 = map1.get(pn)
            v2 = map2.get(pn)
            if v1 != v2:
                delta.append({"pipeline_name": pn, "after_run_1": v1, "after_run_2": v2})

        return jsonify({
            "success": True,
            "idempotent": len(delta) == 0,
            "metadata_schema": md_schema,
            "select": select_expr,
            "pipeline_name": pipeline_name or None,
            "run_1": run1,
            "run_2": run2,
            "delta": delta,
            "before_rows": before,
            "after_run_1_rows": after_run1,
            "after_run_2_rows": after_run2,
        })
    except FileNotFoundError:
        return jsonify({"success": False, "error": "Không tìm thấy lệnh 'dbt'. Cài dbt-core trong môi trường server."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
    finally:
        if temp_profile_dir is not None:
            try:
                temp_profile_dir.cleanup()
            except Exception:
                pass
        if sources_backup is not None:
            _restore_text_file(MODELS_DIR / "sources.yml", sources_backup[0], sources_backup[1])


@app.route("/api/dbt/test", methods=["POST"])
def dbt_test_model():
    """
    Chạy dbt test cho một model/select cụ thể hoặc toàn project.

    Body:
      - model: "dim_x" (optional)
      - select: "dim_x fact_y" (optional, ưu tiên hơn model)
      - allow_project_mutation: bool (optional)
    """
    data = request.get_json() or {}
    _apply_output_config_from_request(data)
    allow_project_mutation = bool(data.get("allow_project_mutation", False))
    model = (data.get("model") or "").strip()
    select_expr = (data.get("select") or model).strip()

    sources_backup: tuple[bool, str] | None = None
    temp_profile_dir: tempfile.TemporaryDirectory | None = None

    try:
        sources_backup = _backup_text_file(MODELS_DIR / "sources.yml")
        _ensure_dbt_sources_complete()
        if allow_project_mutation:
            _ensure_dbt_ref_models()
            _ensure_dbt_packages()
    except Exception as e:
        print("Failed to auto-configure dbt project for test:", e)

    try:
        if current_config is not None:
            temp_profile_dir = _build_temp_profile_dir()
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Không thể tạo profile dbt tạm thời: {e}",
        }), 200

    try:
        env = {**os.environ, "PYTHONWARNINGS": "ignore"}
        if temp_profile_dir is not None:
            env["DBT_PROFILES_DIR"] = temp_profile_dir.name

        cmd = ["dbt", "test", "--project-dir", str(PROJECT_ROOT)]
        if select_expr:
            cmd += ["--select", *shlex.split(select_expr)]
        if current_config:
            select_hint = (select_expr or "").strip().lower()
            context = "staging" if select_hint.startswith("stg_") else "fact" if select_hint.startswith("fact_") else "dimension"
            cfg = _get_config_for_context(context)
            cmd += ["--vars", _agent_json.dumps(_build_dbt_vars(context, cfg=cfg))]

        proc = run(cmd, stdout=PIPE, stderr=PIPE, text=True, encoding="utf-8", errors="replace", env=env)
        success = proc.returncode == 0

        clean_stdout = _strip_ansi(proc.stdout or "")
        clean_stderr = _strip_ansi(proc.stderr or "")
        combined = (clean_stdout + ("\n" + clean_stderr if clean_stderr else "")).strip()

        failed_models = _extract_failed_models(combined)
        failed_count = len(re.findall(r"\bERROR\b|\bFAIL\b", combined, re.IGNORECASE))
        passed_count = len(re.findall(r"\bPASS\b", combined, re.IGNORECASE))
        diagnostics = _parse_dbt_diagnostics(combined)

        body = {
            "success": success,
            "exit_code": proc.returncode,
            "select": select_expr or None,
            "stdout": clean_stdout,
            "stderr": clean_stderr,
            "models_passed": passed_count,
            "models_failed": max(failed_count, len(failed_models)),
            "failed_models": failed_models,
            "diagnostics": diagnostics,
            "error_excerpt": _extract_error_excerpt(combined),
        }

        if not success:
            body["error"] = _strip_ansi(
                _dbt_error_from_output(clean_stdout, clean_stderr, proc.returncode)
            )

        return jsonify(body), 200
    except FileNotFoundError:
        return jsonify({
            "success": False,
            "error": "Không tìm thấy lệnh 'dbt'. Hãy cài đặt dbt-core trong môi trường server.",
        }), 200
    finally:
        if temp_profile_dir is not None:
            try:
                temp_profile_dir.cleanup()
            except Exception:
                pass
        if sources_backup is not None:
            _restore_text_file(MODELS_DIR / "sources.yml", sources_backup[0], sources_backup[1])


@app.route("/api/dbt/compile", methods=["POST"])
def dbt_compile_model():
    """
    Chạy dbt compile để debug template/Jinja và trả preview artifacts.

    Body:
      - model: "dim_x" (optional)
      - select: "dim_x" (optional, ưu tiên hơn model)
        - kind: "staging"|"dimension"|"fact" (optional, dùng cùng sql/name)
        - name: "dim_x" (optional, tên model business khi compile runtime)
        - sql: "select ..." (optional, compile trực tiếp từ SQL preview runtime)
      - allow_project_mutation: bool (optional)
    """
    data = request.get_json() or {}
    _apply_output_config_from_request(data)
    allow_project_mutation = bool(data.get("allow_project_mutation", False))
    model = (data.get("model") or "").strip()
    select_expr = (data.get("select") or model).strip()
    kind = (data.get("kind") or "").strip().lower()
    name = (data.get("name") or "").strip()
    sql_text = data.get("sql")

    sources_backup: tuple[bool, str] | None = None
    temp_profile_dir: tempfile.TemporaryDirectory | None = None
    runtime_scope: Path | None = None
    runtime_model_name: str | None = None

    if isinstance(sql_text, str) and sql_text.strip() and kind in ("dimension", "fact", "staging") and name:
        run_id = uuid4().hex[:8]
        subdir = "dimensions" if kind == "dimension" else "facts" if kind == "fact" else "staging"
        runtime_scope = MODELS_DIR / ".runtime" / f"compile_{run_id}"
        out_dir = runtime_scope / subdir
        out_dir.mkdir(parents=True, exist_ok=True)

        # Runtime compile: use official model name to avoid rt_* identifiers in dbt graph/output.
        runtime_model_name = _slug_model_name(name)
        runtime_sql = _with_alias_config(sql_text, runtime_model_name)
        (out_dir / f"{runtime_model_name}.sql").write_text(runtime_sql, encoding="utf-8")

        if not select_expr:
            select_expr = runtime_model_name

    try:
        sources_backup = _backup_text_file(MODELS_DIR / "sources.yml")
        _ensure_dbt_sources_complete()
        if allow_project_mutation:
            _ensure_dbt_ref_models()
            _ensure_dbt_packages()
    except Exception as e:
        print("Failed to auto-configure dbt project for compile:", e)

    try:
        if current_config is not None:
            temp_profile_dir = _build_temp_profile_dir()
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Không thể tạo profile dbt tạm thời: {e}",
        }), 200

    try:
        env = {**os.environ, "PYTHONWARNINGS": "ignore"}
        if temp_profile_dir is not None:
            env["DBT_PROFILES_DIR"] = temp_profile_dir.name

        cmd = ["dbt", "compile", "--project-dir", str(PROJECT_ROOT)]
        if select_expr:
            cmd += ["--select", *shlex.split(select_expr)]
        if current_config:
            select_hint = (select_expr or "").strip().lower()
            context = "staging" if select_hint.startswith("stg_") else "fact" if select_hint.startswith("fact_") else "dimension"
            cfg = _get_config_for_context(context)
            cmd += ["--vars", _agent_json.dumps(_build_dbt_vars(context, cfg=cfg))]

        proc = run(cmd, stdout=PIPE, stderr=PIPE, text=True, encoding="utf-8", errors="replace", env=env)
        success = proc.returncode == 0

        clean_stdout = _strip_ansi(proc.stdout or "")
        clean_stderr = _strip_ansi(proc.stderr or "")
        combined = (clean_stdout + ("\n" + clean_stderr if clean_stderr else "")).strip()

        diagnostics = _parse_dbt_diagnostics(combined)
        compiled_sql = _collect_compiled_sql_artifacts(select_expr)
        compiled_sql_map = {
            str(item.get("name")): str(item.get("content") or "")
            for item in compiled_sql
            if item.get("name")
        }
        yaml_preview = {
            "schema": _preview_text_artifact(MODELS_DIR / "schema.yml"),
            "sources": _preview_text_artifact(MODELS_DIR / "sources.yml"),
        }

        body = {
            "success": success,
            "exit_code": proc.returncode,
            "select": select_expr or None,
            "stdout": clean_stdout,
            "stderr": clean_stderr,
            "compiled_sql": compiled_sql,
            "compiled_sql_map": compiled_sql_map,
            "yaml_preview": yaml_preview,
            "diagnostics": diagnostics,
            "error_excerpt": _extract_error_excerpt(combined),
            "effective_model": name or runtime_model_name or model or None,
        }
        if not success:
            body["error"] = _strip_ansi(
                _dbt_error_from_output(clean_stdout, clean_stderr, proc.returncode)
            )

        return jsonify(body), 200
    except FileNotFoundError:
        return jsonify({
            "success": False,
            "error": "Không tìm thấy lệnh 'dbt'. Hãy cài đặt dbt-core trong môi trường server.",
        }), 200
    finally:
        if temp_profile_dir is not None:
            try:
                temp_profile_dir.cleanup()
            except Exception:
                pass
        if runtime_scope is not None and runtime_scope.exists():
            try:
                shutil.rmtree(runtime_scope)
            except Exception:
                pass
        if sources_backup is not None:
            _restore_text_file(MODELS_DIR / "sources.yml", sources_backup[0], sources_backup[1])


@app.route("/api/dbt/write-and-run", methods=["POST"])
def dbt_write_and_run():
    """
    Chạy dbt từ SQL preview.

    Mặc định ghi file vào models/staging|dimensions|facts/ (`persist_models=true`).
    Gửi `persist_models=false` chỉ khi cần chạy qua thư mục models/.runtime/ (tương thích nội bộ).

    Nếu file đích đã tồn tại và không gửi `overwrite_models=true`, trả 409 và `conflicts`.

    `skip_existing=true` (persist): bỏ qua model đã có file `.sql` — không ghi, không `dbt run` cho các model đó.
    Nếu mọi model đều đã có → 200, `skipped_existing=true`, `models_run=[]`.

    Body: { "kind": "dimension"|"fact"|"staging", "name": "dim_x", "sql": "..." }
    Hoặc staging nhiều model: { "kind": "staging", "models": [ {"name": "stg_xxx", "sql": "..."}, ... ] }
    """
    data = request.get_json() or {}
    _apply_output_config_from_request(data)
    persist_models = bool(data.get("persist_models", True))
    allow_project_mutation = bool(data.get("allow_project_mutation", False))
    overwrite_models = bool(data.get("overwrite_models", False))
    requested_batch_id = (data.get("batch_id") or "").strip() or None
    requested_run_id = (data.get("run_id") or "").strip() or None
    batch_id = requested_batch_id or uuid4().hex[:8]
    dbt_run_id = requested_run_id or batch_id
    kind = (data.get("kind") or "").strip().lower()
    if kind not in ("dimension", "fact", "staging"):
        return jsonify({"success": False, "error": "Thiếu hoặc sai 'kind' (dimension|fact|staging)"}), 400

    # If user runs dim/fact separately (not in a single dbt run),
    # reuse the latest successful staging batch_id so dim/fact filters on etl_batch_id match.
    if kind in ("dimension", "fact") and not requested_batch_id and db_service is not None:
        try:
            meta_schema = _resolve_metadata_schema()
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", meta_schema):
                latest = db_service._execute(
                    f"select batch_id from {meta_schema}.etl_batch_history where status = 'SUCCESS' order by updated_at desc limit 1"
                )
                if latest and latest[0] and latest[0][0]:
                    batch_id = str(latest[0][0]).strip()
                    dbt_run_id = batch_id
        except Exception:
            # Fallback to generated batch_id if metadata lookup fails.
            pass

    models_to_run = []
    if kind == "staging" and "models" in data:
        for m in data["models"]:
            name = (m.get("name") or "").strip()
            sql = m.get("sql")
            if not name or sql is None:
                continue
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
                return jsonify({"success": False, "error": f"Tên model không hợp lệ: {name!r}"}), 400
            models_to_run.append((name, sql))
    else:
        name = (data.get("name") or "").strip()
        sql = data.get("sql")
        if not name or sql is None:
            return jsonify({"success": False, "error": "Thiếu 'name' hoặc 'sql'"}), 400
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            return jsonify({"success": False, "error": f"Tên model không hợp lệ: {name!r}"}), 400
        models_to_run.append((name, sql))

    if not models_to_run:
        return jsonify({"success": False, "error": "Không có model nào để ghi/chạy"}), 400

    subdir = "dimensions" if kind == "dimension" else "facts" if kind == "fact" else "staging"

    skip_existing = bool(data.get("skip_existing", False))
    skipped_existing_models: list[dict[str, str]] = []
    if persist_models and skip_existing and not overwrite_models:
        out_skip = MODELS_DIR / subdir
        still_run: list[tuple[str, str]] = []
        for name, sql in models_to_run:
            pth = out_skip / f"{name}.sql"
            if pth.exists():
                rel = f"models/{subdir}/{name}.sql"
                skipped_existing_models.append({"name": str(name), "relative_path": rel, "kind": kind})
            else:
                still_run.append((name, sql))
        models_to_run = still_run

    if not models_to_run:
        if skipped_existing_models:
            return jsonify({
                "success": True,
                "skipped_existing": True,
                "message": (
                    f"Đã bỏ qua {len(skipped_existing_models)} model đã tồn tại (skip_existing). "
                    "Không ghi file, không chạy dbt."
                ),
                "skipped_models": skipped_existing_models,
                "models_run": [],
                "stdout": "",
                "stderr": "",
                "batch_id": batch_id,
                "run_id": dbt_run_id,
                "persisted": True,
                "exit_code": 0,
            }), 200
        return jsonify({"success": False, "error": "Không có model nào để ghi/chạy"}), 400

    model_names: list[str] = []
    runtime_alias_by_model: dict[str, str] = {}
    runtime_scope: Path | None = None
    temp_profile_dir: tempfile.TemporaryDirectory | None = None
    sources_backup: tuple[bool, str] | None = None

    if persist_models and not overwrite_models:
        out_dir = MODELS_DIR / subdir
        conflicts: list[dict[str, str]] = []
        for name, _sql in models_to_run:
            rel = f"models/{subdir}/{name}.sql"
            path = MODELS_DIR / subdir / f"{name}.sql"
            if path.exists():
                conflicts.append({"name": str(name), "relative_path": rel, "kind": kind})
        if conflicts:
            return jsonify({
                "success": False,
                "error": "Một hoặc nhiều file model đã tồn tại. Chọn ghi đè (overwrite_models) hoặc đổi tên model.",
                "conflicts": conflicts,
            }), 409

    if persist_models:
        out_dir = MODELS_DIR / subdir
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, sql in models_to_run:
            path = out_dir / f"{name}.sql"
            path.write_text(sql, encoding="utf-8")
            model_names.append(name)
    else:
        # Defensive cleanup: remove stale runtime models from previous interrupted runs.
        runtime_root = MODELS_DIR / ".runtime"
        if runtime_root.exists():
            try:
                shutil.rmtree(runtime_root)
            except Exception:
                pass

        run_id = uuid4().hex[:8]
        runtime_scope = MODELS_DIR / ".runtime" / run_id
        out_dir = runtime_scope / subdir
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, sql in models_to_run:
            # Runtime mode (persist_models=false): use official model name to avoid rt_* relation names.
            runtime_name = _slug_model_name(name)
            runtime_sql = _with_alias_config(sql, runtime_name)
            path = out_dir / f"{runtime_name}.sql"
            path.write_text(runtime_sql, encoding="utf-8")
            model_names.append(runtime_name)
            runtime_alias_by_model[runtime_name] = runtime_name

    # Sync sources.yml for this run. In runtime mode: restore file after run.
    global _current_run_kind
    _current_run_kind = kind
    try:
        if (not persist_models) or allow_project_mutation:
            sources_backup = _backup_text_file(MODELS_DIR / "sources.yml")
            _ensure_dbt_sources_complete()
        if allow_project_mutation:
            _ensure_dbt_ref_models()
            _ensure_dbt_packages()
    except Exception as e:
        print("dbt write-and-run: auto-config failed:", e)

    # Use temporary DBT profile dir to avoid persistent ~/.dbt writes.
    try:
        if current_config is not None:
            temp_profile_dir = _build_temp_profile_dir()
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Không thể tạo profile dbt tạm thời: {e}",
        }), 200

    try:
        env = {**os.environ, "PYTHONWARNINGS": "ignore"}
        if temp_profile_dir is not None:
            env["DBT_PROFILES_DIR"] = temp_profile_dir.name
        # Keep order but remove accidental duplicates.
        model_names = list(dict.fromkeys(model_names))
        select_expr = " ".join(model_names)
        # Batch-scoped id for idempotent CDC processing inside dbt templates.
        # - In runtime mode, we already generate a run_id for runtime models.
        # - In persist_models mode, generate one per request.
        vars_json = "{}"
        if current_config:
            cfg_k = _get_config_for_context(kind)
            vars_json = _agent_json.dumps(_build_dbt_vars(kind, cfg=cfg_k))
        # Runtime mode: disable incremental branch in SCD2 templates (avoid referencing {{ this }} when relation doesn't exist yet)
        try:
            vars_obj = _agent_json.loads(vars_json) if vars_json and vars_json != "{}" else {}
        except Exception:
            vars_obj = {}
        vars_obj["batch_id"] = batch_id
        vars_obj["run_id"] = dbt_run_id
        if not persist_models:
            vars_obj["dimfact_runtime_disable_incremental"] = True
        vars_json = _agent_json.dumps(vars_obj)

        select_tokens = shlex.split(select_expr) if select_expr else []
        cmd = ["dbt", "run", "--project-dir", str(PROJECT_ROOT), "--select", *select_tokens, "--vars", vars_json]
        proc = run(cmd, stdout=PIPE, stderr=PIPE, text=True, encoding="utf-8", errors="replace", env=env)
        success = proc.returncode == 0
        error_msg = None if success else _dbt_error_from_output(
            proc.stdout or "", proc.stderr or "", proc.returncode
        )

        clean_stdout = _strip_ansi(proc.stdout or "")
        clean_stderr = _strip_ansi(proc.stderr or "")
        body = {
            "success": success,
            "message": (
                f"Đã ghi {len(models_to_run)} file vào models/, dbt run {'thành công' if success else 'lỗi'}."
                if persist_models
                else f"Đã chạy dbt bằng runtime model tạm ({len(models_to_run)} model), không lưu file SQL trên server."
            ),
            "persisted": persist_models,
            "exit_code": proc.returncode,
            "stdout": clean_stdout,
            "stderr": clean_stderr,
            "models_run": model_names,
            "select": select_expr,
            "batch_id": batch_id,
            "run_id": dbt_run_id,
        }
        if skipped_existing_models:
            body["skipped_existing"] = True
            body["skipped_models"] = skipped_existing_models
        if runtime_alias_by_model:
            body["runtime_aliases"] = runtime_alias_by_model
        if error_msg:
            body["error"] = _strip_ansi(error_msg)

        return jsonify(body), 200
    except FileNotFoundError:
        return jsonify({
            "success": False,
            "error": "Không tìm thấy lệnh 'dbt'. Cài: pip install 'dbt-core[postgres]'",
        }), 200
    finally:
        if temp_profile_dir is not None:
            try:
                temp_profile_dir.cleanup()
            except Exception:
                pass
        if runtime_scope is not None and runtime_scope.exists():
            try:
                shutil.rmtree(runtime_scope)
            except Exception:
                pass
        if sources_backup is not None and ((not persist_models) or allow_project_mutation):
            _restore_text_file(MODELS_DIR / "sources.yml", sources_backup[0], sources_backup[1])



# ============================================================================
# Main
# ============================================================================

# ============================================================================
# API_CONTRACT Aliases — /api/db/* + /api/dashboard + /api/pipeline/*
# ============================================================================

@app.route("/api/db/test_connection", methods=["GET"])
def api_db_test_connection():
    """API_CONTRACT §2: GET /api/db/test_connection"""
    if not db_service:
        return jsonify({"status": "error", "message": "Not connected"})
    try:
        db_service.list_tables()  # lightweight check
        return jsonify({"status": "success", "message": "Connected"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)})


@app.route("/api/db/tables", methods=["GET"])
def api_db_tables():
    """API_CONTRACT §2: GET /api/db/tables"""
    if not db_service:
        return jsonify({"tables": []})
    try:
        tables = db_service.list_tables()
        return jsonify({"tables": tables})
    except Exception as e:
        return jsonify({"tables": [], "error": str(e)}), 500


@app.route("/api/db/schema", methods=["POST"])
def api_db_schema():
    """API_CONTRACT §2: POST /api/db/schema {table}"""
    if not db_service:
        return jsonify({"columns": [], "error": "Not connected"}), 400
    data = request.get_json() or {}
    table = data.get("table", "")
    if not table:
        return jsonify({"columns": [], "error": "Missing table name"}), 400
    try:
        cols = db_service.list_columns(table)
        pk_cols = set()
        try:
            pk_cols = set(db_service.get_primary_keys(table))
        except Exception:
            pass
        result = [{"name": c[0], "type": c[1], "is_primary": c[0] in pk_cols} for c in cols]
        return jsonify({"columns": result})
    except Exception as e:
        return jsonify({"columns": [], "error": str(e)}), 500


@app.route("/api/db/list-databases", methods=["POST"])
def api_db_list_databases():
    """
    Liệt kê database (hoặc schema MySQL) sau khi xác thực user/password.
    Không gán db_service toàn cục — chỉ kết nối tạm rồi đóng.
    Body: { type, host, port, user, password, admin_database? }
    """
    data = request.get_json() or {}
    missing: list[str] = []
    for k in ("type", "host", "user", "password"):
        v = data.get(k)
        if v is None or (isinstance(v, str) and not v.strip()):
            missing.append(k)
    if "port" not in data:
        missing.append("port")
    else:
        try:
            int(data["port"])
        except (TypeError, ValueError):
            missing.append("port")
    if missing:
        return jsonify({"success": False, "error": f"Thiếu hoặc sai trường: {', '.join(sorted(set(missing)))}"}), 400
    try:
        names = list_databases_remote(data)
        return jsonify({"success": True, "databases": names})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/db/schemas", methods=["GET"])
def api_db_schemas():
    """Alias for /api/schemas"""
    return get_schemas()


_MODEL_REGISTRY_FILE = PROJECT_ROOT / "config" / "model_registry.json"
_METRICS_REGISTRY_FILE = PROJECT_ROOT / "config" / "metrics_registry.json"
_METADATA_STORE_FILE = PROJECT_ROOT / "config" / "metadata_store.json"
_REF_RE = re.compile(r"ref\(\s*'([^']+)'\s*\)", re.IGNORECASE)
_SOURCE_RE = re.compile(r"source\(\s*'([^']+)'\s*,\s*'([^']+)'\s*\)", re.IGNORECASE)


def _load_model_registry() -> dict:
    if not _MODEL_REGISTRY_FILE.exists():
        return {"models": {}}
    try:
        data = _agent_json.loads(_MODEL_REGISTRY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"models": {}}


def _save_model_registry(payload: dict) -> None:
    _MODEL_REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    _MODEL_REGISTRY_FILE.write_text(
        _agent_json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _load_metrics_registry() -> dict:
    if not _METRICS_REGISTRY_FILE.exists():
        return {"metrics": []}
    try:
        data = _agent_json.loads(_METRICS_REGISTRY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"metrics": []}


def _save_metrics_registry(payload: dict) -> None:
    _METRICS_REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    _METRICS_REGISTRY_FILE.write_text(
        _agent_json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _load_model_schema_docs() -> dict:
    """Load model/column descriptions + tests from schema.yml files."""
    docs: dict[str, dict] = {}
    try:
        import yaml as _yaml
    except Exception:
        return docs

    for yml_file in MODELS_DIR.rglob("*.yml"):
        if yml_file.name.lower() not in ("schema.yml", "schemas.yml"):
            continue
        try:
            payload = _yaml.safe_load(yml_file.read_text(encoding="utf-8")) or {}
        except Exception:
            continue
        for m in payload.get("models", []) or []:
            name = m.get("name")
            if not name:
                continue
            model_entry = docs.setdefault(name, {"description": None, "columns": {}})
            if m.get("description"):
                model_entry["description"] = m.get("description")
            for c in m.get("columns", []) or []:
                c_name = c.get("name")
                if not c_name:
                    continue
                model_entry["columns"][c_name] = {
                    "description": c.get("description"),
                    "tests": c.get("tests", []) or [],
                }
    return docs


def _load_metadata_store() -> dict:
    if not _METADATA_STORE_FILE.exists():
        return {}
    try:
        return _agent_json.loads(_METADATA_STORE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_metadata_store(payload: dict) -> None:
    _METADATA_STORE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _METADATA_STORE_FILE.write_text(
        _agent_json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _build_metadata_store() -> dict:
    """Build consolidated metadata snapshot for models/columns/lineage/metrics/tests."""
    graph = _build_model_graph()
    registry_payload = _load_model_registry()
    registry = registry_payload.get("models") if isinstance(registry_payload, dict) else {}
    schema_docs = _load_model_schema_docs()

    models_meta = []
    for n in graph.get("nodes", []):
        kind = n.get("kind")
        if kind in ("source_table", "external_model"):
            continue
        name = n.get("id")
        cols = []
        tests_count = 0
        if db_service is not None and isinstance(name, str):
            try:
                for c in db_service.list_columns(name):
                    col_doc = (schema_docs.get(name, {}).get("columns", {}) or {}).get(c[0], {})
                    tests = col_doc.get("tests", []) or []
                    tests_count += len(tests)
                    cols.append({
                        "name": c[0],
                        "type": c[1],
                        "description": col_doc.get("description"),
                        "tests": tests,
                    })
            except Exception:
                cols = []

        reg_meta = (registry.get(name) if isinstance(registry, dict) and isinstance(name, str) else {}) or {}
        models_meta.append({
            "name": name,
            "kind": kind,
            "model_type": n.get("model_type", kind),
            "owner": n.get("owner") or reg_meta.get("owner"),
            "domain": n.get("domain") or reg_meta.get("domain"),
            "tags": n.get("tags") or reg_meta.get("tags", []),
            "description": n.get("description") or schema_docs.get(name, {}).get("description") or reg_meta.get("description"),
            "path": n.get("path"),
            "columns": cols,
            "tests_count": tests_count,
        })

    relationships = []
    for e in graph.get("edges", []):
        relationships.append({
            "from": e.get("from"),
            "to": e.get("to"),
            "type": e.get("type"),
        })

    payload = {
        "generated_at": _agent_time.strftime("%Y-%m-%d %H:%M:%S", _agent_time.localtime()),
        "models": models_meta,
        "relationships": relationships,
        "lineage": {
            "table_level": graph.get("edges", []),
            "cycles": graph.get("cycles", []),
            "summary": graph.get("summary", {}),
        },
        "metrics": _load_metrics_registry().get("metrics", []),
        "tests": {
            "total": sum(m.get("tests_count", 0) for m in models_meta),
            "by_model": {m.get("name"): m.get("tests_count", 0) for m in models_meta},
        },
    }
    return payload


def _generate_data_dictionary_markdown(metadata: dict) -> str:
    lines = ["# Data Dictionary", ""]
    lines.append(f"Generated at: {metadata.get('generated_at', '')}")
    lines.append("")
    for m in metadata.get("models", []):
        lines.append(f"## {m.get('name')} ({m.get('kind')})")
        if m.get("description"):
            lines.append(str(m.get("description")))
        lines.append("")
        cols = m.get("columns", []) or []
        if cols:
            lines.append("| Column | Type | Description | Tests |")
            lines.append("|---|---|---|---|")
            for c in cols:
                tests = ", ".join(str(t) for t in (c.get("tests") or []))
                lines.append(
                    f"| {c.get('name','')} | {c.get('type','')} | {c.get('description','') or ''} | {tests} |"
                )
            lines.append("")
    return "\n".join(lines)


def _generate_lineage_html(graph: dict) -> str:
    """Generate lightweight static HTML lineage report."""
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    rows = []
    for e in edges:
        rows.append(
            f"<tr><td><code>{e.get('from')}</code></td><td>→</td><td><code>{e.get('to')}</code></td><td>{e.get('type')}</td></tr>"
        )
    summary = graph.get("summary", {})
    return f"""
<!doctype html>
<html>
  <head>
    <meta charset=\"utf-8\" />
    <title>Dimfact Lineage Report</title>
    <style>
      body {{ font-family: Inter, Arial, sans-serif; margin: 24px; color: #1f2937; }}
      h1 {{ margin-bottom: 8px; }}
      .meta {{ color: #6b7280; margin-bottom: 16px; }}
      .chips {{ display: flex; gap: 8px; margin-bottom: 16px; }}
      .chip {{ border: 1px solid #d1d5db; border-radius: 999px; padding: 4px 10px; font-size: 12px; }}
      table {{ border-collapse: collapse; width: 100%; }}
      th, td {{ border-bottom: 1px solid #e5e7eb; padding: 8px; text-align: left; font-size: 13px; }}
      th {{ text-transform: uppercase; letter-spacing: .06em; font-size: 11px; color: #6b7280; }}
      code {{ background: #f3f4f6; padding: 1px 4px; border-radius: 4px; }}
    </style>
  </head>
  <body>
    <h1>Dimfact Lineage Report</h1>
    <div class=\"meta\">Generated at: {_agent_time.strftime('%Y-%m-%d %H:%M:%S', _agent_time.localtime())}</div>
    <div class=\"chips\">
      <span class=\"chip\">Nodes: {summary.get('node_count', len(nodes))}</span>
      <span class=\"chip\">Edges: {summary.get('edge_count', len(edges))}</span>
      <span class=\"chip\">Cycles: {summary.get('cycle_count', 0)}</span>
    </div>
    <table>
      <thead><tr><th>From</th><th></th><th>To</th><th>Type</th></tr></thead>
      <tbody>
        {''.join(rows)}
      </tbody>
    </table>
  </body>
</html>
"""


def _iter_model_files() -> list[dict]:
    entries = []
    for kind, d in (("staging", MODELS_DIR / "staging"), ("dimension", DIM_DIR), ("fact", FACT_DIR)):
        if not d.exists():
            continue
        for f in sorted(d.glob("*.sql")):
            entries.append({"name": f.stem, "path": str(f), "kind": kind, "file": f})
    return entries


def _infer_model_kind(model_name: str) -> str:
    n = (model_name or "").lower()
    if n.startswith("stg_"):
        return "staging"
    if n.startswith("dim_"):
        return "dimension"
    if n.startswith("fact_"):
        return "fact"
    return "model"


def _normalize_cycle_path(cycle: list[str]) -> tuple[str, ...]:
    """Normalize cycle representation to avoid duplicates (rotation-invariant)."""
    if not cycle:
        return tuple()
    # remove duplicated tail if present (A->B->A)
    if len(cycle) > 1 and cycle[0] == cycle[-1]:
        cycle = cycle[:-1]
    if not cycle:
        return tuple()
    rotations = [tuple(cycle[i:] + cycle[:i]) for i in range(len(cycle))]
    return min(rotations)


def _detect_graph_cycles(nodes: dict[str, dict], edges: list[dict]) -> list[list[str]]:
    """Detect directed cycles across model nodes (excluding source tables)."""
    model_nodes = {
        nid for nid, n in nodes.items()
        if (n.get("kind") not in ("source_table",) and not str(nid).startswith("source:"))
    }
    adj: dict[str, list[str]] = {nid: [] for nid in model_nodes}
    for e in edges:
        frm = e.get("from")
        to = e.get("to")
        if frm in model_nodes and to in model_nodes:
            adj.setdefault(frm, []).append(to)

    state: dict[str, int] = {nid: 0 for nid in model_nodes}  # 0=unvisited, 1=visiting, 2=done
    stack: list[str] = []
    stack_pos: dict[str, int] = {}
    found: set[tuple[str, ...]] = set()

    def _dfs(u: str) -> None:
        state[u] = 1
        stack_pos[u] = len(stack)
        stack.append(u)
        for v in adj.get(u, []):
            st = state.get(v, 0)
            if st == 0:
                _dfs(v)
            elif st == 1 and v in stack_pos:
                cyc = stack[stack_pos[v]:] + [v]
                norm = _normalize_cycle_path(cyc)
                if norm:
                    found.add(norm)
        stack.pop()
        stack_pos.pop(u, None)
        state[u] = 2

    for nid in sorted(model_nodes):
        if state[nid] == 0:
            _dfs(nid)

    return [list(c) for c in sorted(found)]


def _compute_model_impact(graph: dict, model_id: str) -> dict:
    """Compute upstream/downstream transitive impact for a model node."""
    nodes = {n.get("id"): n for n in graph.get("nodes", []) if n.get("id")}
    edges = graph.get("edges", [])
    if model_id not in nodes:
        return {"model_id": model_id, "exists": False, "upstream": [], "downstream": []}

    down: dict[str, set[str]] = {}
    up: dict[str, set[str]] = {}
    for e in edges:
        frm = e.get("from")
        to = e.get("to")
        if not frm or not to:
            continue
        down.setdefault(frm, set()).add(to)
        up.setdefault(to, set()).add(frm)

    def _walk(start: str, graph_map: dict[str, set[str]]) -> list[str]:
        seen: set[str] = set()
        q = [start]
        while q:
            cur = q.pop(0)
            for nxt in sorted(graph_map.get(cur, set())):
                if nxt not in seen and nxt != start:
                    seen.add(nxt)
                    q.append(nxt)
        return sorted(seen)

    upstream = _walk(model_id, up)
    downstream = _walk(model_id, down)
    return {
        "model_id": model_id,
        "exists": True,
        "upstream": upstream,
        "downstream": downstream,
        "upstream_count": len(upstream),
        "downstream_count": len(downstream),
    }


def _build_model_graph() -> dict:
    registry_payload = _load_model_registry()
    registry = registry_payload.get("models") or {}
    model_files = _iter_model_files()

    model_names = {m["name"] for m in model_files}
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    # Registry nodes first (authoritative metadata source when available)
    if isinstance(registry, dict):
        for model_name, meta_raw in registry.items():
            if not model_name:
                continue
            meta = meta_raw if isinstance(meta_raw, dict) else {}
            model_kind = meta.get("model_type") or meta.get("kind") or _infer_model_kind(model_name)
            nodes[model_name] = {
                "id": model_name,
                "label": model_name,
                "kind": model_kind,
                "model_type": model_kind,
                "path": meta.get("path"),
                "owner": meta.get("owner"),
                "description": meta.get("description"),
                "tags": meta.get("tags", []),
                "domain": meta.get("domain"),
                "authoritative": True,
            }

            deps = meta.get("depends_on") or meta.get("upstream") or meta.get("dependencies") or []
            if isinstance(deps, list):
                for dep in deps:
                    if not isinstance(dep, str) or not dep.strip():
                        continue
                    dep_id = dep.strip()
                    if dep_id.startswith("source:"):
                        src_label = dep_id.split("source:", 1)[1]
                        nodes.setdefault(dep_id, {
                            "id": dep_id,
                            "label": src_label,
                            "kind": "source_table",
                            "model_type": "source_table",
                            "path": None,
                        })
                    else:
                        nodes.setdefault(dep_id, {
                            "id": dep_id,
                            "label": dep_id,
                            "kind": _infer_model_kind(dep_id),
                            "model_type": _infer_model_kind(dep_id),
                            "path": None,
                        })
                    edges.append({"from": dep_id, "to": model_name, "type": "registry", "authoritative": True})

    # Model nodes
    for m in model_files:
        meta = registry.get(m["name"], {}) if isinstance(registry, dict) else {}
        base = nodes.get(m["name"], {})
        nodes[m["name"]] = {
            "id": m["name"],
            "label": m["name"],
            "kind": m["kind"],
            "model_type": m["kind"],
            "path": m["path"],
            "owner": meta.get("owner"),
            "description": meta.get("description"),
            "tags": meta.get("tags", []),
            "domain": meta.get("domain"),
            "authoritative": bool(base.get("authoritative", False)),
        }

    # Dependency edges from SQL
    for m in model_files:
        try:
            sql = m["file"].read_text(encoding="utf-8")
        except Exception:
            sql = ""

        refs = sorted(set(_REF_RE.findall(sql)))
        for r in refs:
            if r not in nodes:
                nodes[r] = {
                    "id": r,
                    "label": r,
                    "kind": "external_model" if r not in model_names else "model",
                    "model_type": "external_model" if r not in model_names else _infer_model_kind(r),
                    "path": None,
                }
            edges.append({"from": r, "to": m["name"], "type": "ref"})

        srcs = sorted(set(_SOURCE_RE.findall(sql)))
        for src_name, src_table in srcs:
            src_id = f"source:{src_name}.{src_table}"
            if src_id not in nodes:
                nodes[src_id] = {
                    "id": src_id,
                    "label": f"{src_name}.{src_table}",
                    "kind": "source_table",
                    "model_type": "source_table",
                    "path": None,
                }
            edges.append({"from": src_id, "to": m["name"], "type": "source"})

    # De-duplicate edges
    dedup = {}
    for e in edges:
        k = (e["from"], e["to"], e["type"])
        dedup[k] = e
    edges = list(dedup.values())

    cycles = _detect_graph_cycles(nodes, edges)

    return {
        "nodes": list(nodes.values()),
        "edges": edges,
        "cycles": cycles,
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "model_count": len(model_files),
            "registry_model_count": len(registry) if isinstance(registry, dict) else 0,
            "has_cycles": bool(cycles),
            "cycle_count": len(cycles),
            "canonical": True,
        },
    }


def _build_column_lineage(model_name: str, deep: bool = True, max_depth: int = 5) -> dict:
    """Best-effort column lineage.

    - mappings: direct output_col -> input cols for the target model
    - chains: transitive chains (model.col -> ... -> source/external) when deep=True
    """
    model_files = {m["name"]: m for m in _iter_model_files()}
    local_cache: dict[str, dict] = {}

    def _local_lineage(name: str) -> dict:
        if name in local_cache:
            return local_cache[name]
        if name not in model_files:
            miss = {"model": name, "mappings": [], "error": "Model not found"}
            local_cache[name] = miss
            return miss

        m = model_files[name]
        try:
            sql = m["file"].read_text(encoding="utf-8")
        except Exception:
            sql = ""

        alias_map: dict[str, str] = {}
        ref_alias_re = re.compile(r"(?:from|join)\s+\{\{\s*ref\('\s*([^']+)\s*'\)\s*\}\}\s+([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
        src_alias_re = re.compile(r"(?:from|join)\s+\{\{\s*source\('\s*([^']+)\s*'\s*,\s*'\s*([^']+)\s*'\)\s*\}\}\s+([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
        for up_model, alias in ref_alias_re.findall(sql):
            alias_map[alias] = up_model
        for src_name, src_table, alias in src_alias_re.findall(sql):
            alias_map[alias] = f"source:{src_name}.{src_table}"

        mappings = []
        seen_outputs: set[str] = set()
        sql_type_keywords = {
            "bigint", "integer", "int", "smallint", "varchar", "text", "char",
            "numeric", "decimal", "boolean", "bool", "timestamp", "date",
            "datetime", "uuid", "signed", "float", "double", "real",
        }
        expr_alias_re = re.compile(r"([^\n,]+?)\s+as\s+\"?([A-Za-z_][A-Za-z0-9_]*)\"?", re.IGNORECASE)
        src_col_re = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\.\"?([A-Za-z_][A-Za-z0-9_]*)\"?")

        for expr, out_col in expr_alias_re.findall(sql):
            expr_clean = " ".join((expr or "").split())
            # Ignore inner CAST(... AS <type>) fragments and duplicate CTE projections
            if out_col.lower() in sql_type_keywords:
                continue
            if expr_clean.count("(") != expr_clean.count(")"):
                continue
            if out_col in seen_outputs:
                continue
            refs = []
            for alias, col in src_col_re.findall(expr_clean):
                upstream = alias_map.get(alias, alias)
                refs.append({"upstream": upstream, "column": col})
            if refs:
                seen_outputs.add(out_col)
                mappings.append({
                    "output_column": out_col,
                    "expression": expr_clean,
                    "inputs": refs,
                })

        out = {"model": name, "kind": m["kind"], "mappings": mappings}
        local_cache[name] = out
        return out

    root = _local_lineage(model_name)
    if "error" in root:
        return root
    if not deep:
        return root

    chains: list[list[dict]] = []

    def _expand(curr_model: str, curr_col: str, depth: int, visited: set[tuple[str, str]], prefix: list[dict]) -> None:
        local = _local_lineage(curr_model)
        kind = local.get("kind")
        current_step = {"model": curr_model, "column": curr_col, "kind": kind}
        next_prefix = prefix + [current_step]

        map_by_out = {
            m.get("output_column"): m
            for m in local.get("mappings", [])
            if m.get("output_column")
        }
        mapping = map_by_out.get(curr_col)
        if not mapping:
            chains.append(next_prefix + [{"model": curr_model, "column": curr_col, "kind": kind, "terminal": "unresolved_expression"}])
            return

        inputs = mapping.get("inputs", []) or []
        if not inputs:
            chains.append(next_prefix + [{"model": curr_model, "column": curr_col, "kind": kind, "terminal": "no_inputs"}])
            return

        for inp in inputs:
            upstream = inp.get("upstream")
            up_col = inp.get("column")
            if not upstream:
                continue

            if str(upstream).startswith("source:"):
                chains.append(next_prefix + [{"model": upstream, "column": up_col, "kind": "source_table", "terminal": "source"}])
                continue

            if depth >= max_depth:
                chains.append(next_prefix + [{"model": upstream, "column": up_col, "kind": _infer_model_kind(str(upstream)), "terminal": "max_depth"}])
                continue

            if not isinstance(up_col, str) or not up_col:
                chains.append(next_prefix + [{"model": upstream, "column": up_col, "kind": _infer_model_kind(str(upstream)), "terminal": "missing_column"}])
                continue

            key = (str(upstream), up_col)
            if key in visited:
                chains.append(next_prefix + [{"model": upstream, "column": up_col, "kind": _infer_model_kind(str(upstream)), "terminal": "cycle_guard"}])
                continue

            if upstream in model_files:
                _expand(str(upstream), up_col, depth + 1, visited | {key}, next_prefix)
            else:
                chains.append(next_prefix + [{"model": upstream, "column": up_col, "kind": "external_model", "terminal": "external_or_missing_model"}])

    for m in root.get("mappings", []):
        out_col = m.get("output_column")
        if isinstance(out_col, str) and out_col:
            _expand(model_name, out_col, 0, {(model_name, out_col)}, [])

    # De-duplicate chains
    dedup: set[str] = set()
    unique_chains: list[list[dict]] = []
    for ch in chains:
        k = _agent_json.dumps(ch, sort_keys=True, ensure_ascii=False)
        if k in dedup:
            continue
        dedup.add(k)
        unique_chains.append(ch)

    return {**root, "deep": True, "max_depth": max_depth, "chains": unique_chains}


def _distinct_combo_expr(col_a: str, col_b: str) -> str:
    db_type = _current_db_type()
    if db_type == "mysql":
        return f"CONCAT_WS('||', CAST({col_a} AS CHAR), CAST({col_b} AS CHAR))"
    if db_type == "sqlserver":
        return f"CONCAT(CAST({col_a} AS NVARCHAR(MAX)), '||', CAST({col_b} AS NVARCHAR(MAX)))"
    return f"CONCAT_WS('||', CAST({col_a} AS TEXT), CAST({col_b} AS TEXT))"


def _normalize_token(s: str) -> str:
    x = (s or "").lower().replace("_", "")
    replacements = {
        "cust": "customer",
        "prod": "product",
        "curr": "currency",
        "ctry": "country",
    }
    for k, v in replacements.items():
        x = x.replace(k, v)
    return x


@app.route("/api/model-registry", methods=["GET", "POST"])
def api_model_registry():
    """Get/save model registry metadata (§2.5, §2.6, §3.1)."""
    if request.method == "GET":
        return jsonify({"success": True, "registry": _load_model_registry()})

    try:
        data = request.get_json(silent=True) or {}
        if "models" not in data:
            return jsonify({"error": "Payload must contain 'models'"}), 400
        _save_model_registry(data)
        return jsonify({"success": True, "path": str(_MODEL_REGISTRY_FILE)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/metrics/registry", methods=["GET", "POST"])
def api_metrics_registry():
    """Get/save global metrics registry (§2.4, §3.3)."""
    if request.method == "GET":
        return jsonify({"success": True, "registry": _load_metrics_registry()})

    try:
        data = request.get_json(silent=True) or {}
        metrics = data.get("metrics")
        if not isinstance(metrics, list):
            return jsonify({"error": "Payload must contain metrics[]"}), 400
        payload = {
            "metrics": metrics,
            "updated_at": _agent_time.strftime("%Y-%m-%d %H:%M:%S", _agent_time.localtime()),
        }
        _save_metrics_registry(payload)
        return jsonify({"success": True, "path": str(_METRICS_REGISTRY_FILE), "count": len(metrics)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/semantic/metrics", methods=["GET", "POST"])
def api_semantic_metrics():
    """Semantic layer metrics registry (alias + validation wrapper)."""
    if request.method == "GET":
        return jsonify({"success": True, "registry": _load_metrics_registry()})

    try:
        data = request.get_json(silent=True) or {}
        metrics = data.get("metrics")
        if not isinstance(metrics, list):
            return jsonify({"error": "metrics must be a list"}), 400

        normalized = []
        for m in metrics:
            if not isinstance(m, dict):
                continue
            name = (m.get("name") or "").strip()
            sql = (m.get("sql") or m.get("expression") or "").strip()
            if not name or not sql:
                continue
            normalized.append({
                "name": name,
                "sql": sql,
                "description": m.get("description"),
                "dimensions": m.get("dimensions") or m.get("dimension") or [],
                "owner": m.get("owner"),
                "tags": m.get("tags") or [],
            })

        payload = {
            "metrics": normalized,
            "updated_at": _agent_time.strftime("%Y-%m-%d %H:%M:%S", _agent_time.localtime()),
            "semantic_version": "v1",
        }
        _save_metrics_registry(payload)
        return jsonify({"success": True, "count": len(normalized), "path": str(_METRICS_REGISTRY_FILE)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/semantic/registry", methods=["GET"])
def api_semantic_registry():
    """Return semantic registry with dimensions, facts, and metrics."""
    try:
        graph = _build_model_graph()
        dims = []
        facts = []
        for n in graph.get("nodes", []):
            if n.get("kind") == "dimension":
                dims.append({"name": n.get("id"), "owner": n.get("owner"), "tags": n.get("tags", [])})
            elif n.get("kind") == "fact":
                facts.append({"name": n.get("id"), "owner": n.get("owner"), "tags": n.get("tags", [])})
        return jsonify({
            "success": True,
            "dimensions": sorted(dims, key=lambda x: x.get("name") or ""),
            "facts": sorted(facts, key=lambda x: x.get("name") or ""),
            "metrics": _load_metrics_registry().get("metrics", []),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/catalog", methods=["GET"])
def api_catalog():
    """Generate lightweight data catalog / dictionary (§2.6)."""
    try:
        registry = (_load_model_registry().get("models") or {}) if isinstance(_load_model_registry(), dict) else {}
        graph = _build_model_graph()
        schema_docs = _load_model_schema_docs()
        edge_map: dict[str, list[str]] = {}
        for e in graph.get("edges", []):
            edge_map.setdefault(e.get("to"), []).append(e.get("from"))

        catalog_models = []
        for n in graph.get("nodes", []):
            kind = n.get("kind")
            if kind not in ("staging", "dimension", "fact"):
                continue
            name = n.get("id")
            cols = []
            if db_service is not None:
                try:
                    for c in db_service.list_columns(name):
                        c_doc = (schema_docs.get(name, {}).get("columns", {}) or {}).get(c[0], {})
                        cols.append({
                            "name": c[0],
                            "type": c[1],
                            "description": c_doc.get("description"),
                            "tests": c_doc.get("tests", []),
                        })
                except Exception:
                    cols = []

            meta = registry.get(name, {}) if isinstance(registry, dict) else {}
            catalog_models.append({
                "name": name,
                "kind": kind,
                "model_type": n.get("model_type", kind),
                "owner": meta.get("owner"),
                "description": meta.get("description") or schema_docs.get(name, {}).get("description"),
                "tags": meta.get("tags", []),
                "domain": meta.get("domain"),
                "upstream": sorted(set(edge_map.get(name, []))),
                "columns": cols,
            })

        return jsonify({
            "success": True,
            "generated_at": _agent_time.strftime("%Y-%m-%d %H:%M:%S", _agent_time.localtime()),
            "models": catalog_models,
            "metrics": _load_metrics_registry().get("metrics", []),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/metadata", methods=["GET"])
def api_metadata_get():
    """Get consolidated metadata snapshot (models/columns/relationships/lineage/metrics/tests)."""
    try:
        metadata = _load_metadata_store()
        if not metadata:
            metadata = _build_metadata_store()
        return jsonify({"success": True, "metadata": metadata})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/metadata/refresh", methods=["POST"])
def api_metadata_refresh():
    """Rebuild and persist metadata snapshot."""
    try:
        metadata = _build_metadata_store()
        _save_metadata_store(metadata)
        return jsonify({
            "success": True,
            "path": str(_METADATA_STORE_FILE),
            "generated_at": metadata.get("generated_at"),
            "model_count": len(metadata.get("models", [])),
            "relationship_count": len(metadata.get("relationships", [])),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/docs/data-dictionary", methods=["GET"])
def api_docs_data_dictionary():
    """Generate data dictionary markdown (and persist to docs/)."""
    try:
        metadata = _build_metadata_store()
        md = _generate_data_dictionary_markdown(metadata)
        out_path = PROJECT_ROOT / "docs" / "data_dictionary.md"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        return jsonify({
            "success": True,
            "path": str(out_path),
            "markdown": md,
            "generated_at": metadata.get("generated_at"),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/docs/generate", methods=["POST"])
def api_docs_generate():
    """Generate documentation artifacts: dbt docs, lineage HTML, and data dictionary."""
    data = request.get_json(silent=True) or {}
    do_dbt = bool(data.get("dbt", True))
    do_lineage_html = bool(data.get("lineage_html", True))
    do_dictionary = bool(data.get("data_dictionary", True))

    artifacts: dict[str, dict] = {}
    tmp_profile: tempfile.TemporaryDirectory | None = None

    try:
        if do_dbt:
            try:
                env = {**os.environ, "PYTHONWARNINGS": "ignore"}
                if current_config is not None:
                    tmp_profile = _build_temp_profile_dir()
                    env["DBT_PROFILES_DIR"] = tmp_profile.name
                proc = run(
                    ["dbt", "docs", "generate", "--project-dir", str(PROJECT_ROOT)],
                    stdout=PIPE,
                    stderr=PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                )
                artifacts["dbt_docs"] = {
                    "success": proc.returncode == 0,
                    "exit_code": proc.returncode,
                    "target_index": str(PROJECT_ROOT / "target" / "index.html"),
                    "stdout": _strip_ansi(proc.stdout or ""),
                    "stderr": _strip_ansi(proc.stderr or ""),
                }
            except FileNotFoundError:
                artifacts["dbt_docs"] = {
                    "success": False,
                    "error": "dbt CLI not found",
                }

        graph = _build_model_graph()

        if do_lineage_html:
            lineage_html = _generate_lineage_html(graph)
            lineage_path = PROJECT_ROOT / "docs" / "lineage_report.html"
            lineage_path.parent.mkdir(parents=True, exist_ok=True)
            lineage_path.write_text(lineage_html, encoding="utf-8")
            artifacts["lineage_html"] = {
                "success": True,
                "path": str(lineage_path),
            }

        if do_dictionary:
            metadata = _build_metadata_store()
            dd_md = _generate_data_dictionary_markdown(metadata)
            dd_path = PROJECT_ROOT / "docs" / "data_dictionary.md"
            dd_path.parent.mkdir(parents=True, exist_ok=True)
            dd_path.write_text(dd_md, encoding="utf-8")
            artifacts["data_dictionary"] = {
                "success": True,
                "path": str(dd_path),
            }

        return jsonify({
            "success": True,
            "generated_at": _agent_time.strftime("%Y-%m-%d %H:%M:%S", _agent_time.localtime()),
            "artifacts": artifacts,
            "graph_summary": graph.get("summary", {}),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        if tmp_profile is not None:
            try:
                tmp_profile.cleanup()
            except Exception:
                pass


@app.route("/api/model-graph", methods=["GET"])
def api_model_graph():
    """Return dependency graph (nodes + edges) for models (§2.1, §3.2)."""
    try:
        graph = _build_model_graph()
        return jsonify({"success": True, **graph})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/model-impact/<model_id>", methods=["GET"])
def api_model_impact(model_id):
    """Return transitive upstream/downstream impact for one model node."""
    try:
        graph = _build_model_graph()
        impact = _compute_model_impact(graph, model_id)
        return jsonify({"success": True, **impact})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/airflow/export-dag", methods=["GET"])
def api_airflow_export_dag():
    """
    Kimchinam v7: export execution DAG artifact cho Airflow (Airflow chỉ execute SQL artifacts).

    Output:
      - ordered_models: list model_name in topological order
      - airflow_python: python source code (DAG) dùng BashOperator gọi `dbt run --select <model>`
    """
    try:
        dag_id = (request.args.get("dag_id") or "dimfact_generated").strip()
        graph = _build_model_graph()
        nodes = graph.get("nodes") or []
        edges = graph.get("edges") or []

        def _safe_task_id(s: str) -> str:
            t = re.sub(r"[^A-Za-z0-9_]+", "_", (s or "").strip())
            t = t[:80] if len(t) > 80 else t
            if not t:
                t = "model"
            if not t[0].isalpha():
                t = "m_" + t
            return t

        # Keep only SQL artifact nodes (exclude source/external placeholders).
        model_ids: set[str] = set()
        for n in nodes:
            nid = str(n.get("id") or "").strip()
            if not nid or nid.startswith("source:"):
                continue
            kind = str(n.get("kind") or "")
            if kind in ("source_table", "external_model"):
                continue
            model_ids.add(nid)

        # Topological sort using ref/registry edges between model nodes.
        indeg: dict[str, int] = {mid: 0 for mid in model_ids}
        adj: dict[str, set[str]] = {mid: set() for mid in model_ids}

        relevant_edges = []
        for e in edges:
            frm = str(e.get("from") or "").strip()
            to = str(e.get("to") or "").strip()
            et = str(e.get("type") or "")
            if frm in model_ids and to in model_ids and et in ("ref", "registry"):
                relevant_edges.append((frm, to))
                if to not in adj[frm]:
                    adj[frm].add(to)
                    indeg[to] += 1

        queue = sorted([mid for mid, d in indeg.items() if d == 0])
        ordered: list[str] = []
        while queue:
            cur = queue.pop(0)
            ordered.append(cur)
            for nxt in sorted(adj.get(cur, set())):
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
                    queue.sort()

        # If a cycle exists, keep remaining nodes (best-effort) to avoid hard failure.
        if len(ordered) != len(model_ids):
            for mid in sorted(model_ids):
                if mid not in ordered:
                    ordered.append(mid)

        # Airflow DAG python source
        project_root = str(PROJECT_ROOT)
        today_dt = datetime.utcnow().date()
        tvars: dict[str, str] = {}
        task_defs: list[str] = []
        for i, mid in enumerate(ordered):
            var = f"t{i}"
            tvars[mid] = var
            task_id = f"{i}_{_safe_task_id(mid)}"
            task_defs.append(
                f"{var} = BashOperator("
                f"task_id='{task_id}', "
                f"bash_command='cd {project_root} && dbt run --select {mid} --vars \"{{}}\"')"
            )

        dep_lines: list[str] = []
        for frm, to in relevant_edges:
            if frm in tvars and to in tvars:
                dep_lines.append(f"{tvars[frm]} >> {tvars[to]}")

        airflow_python = "\n".join([
            "from airflow import DAG",
            "from airflow.operators.bash import BashOperator",
            "from datetime import datetime",
            "",
            f"with DAG(dag_id='{dag_id}', start_date=datetime({today_dt.year}, {today_dt.month}, {today_dt.day}), schedule_interval=None, catchup=False) as dag:",
            "    # Auto-generated by Dimfact",
            *["    " + ln for ln in task_defs],
            *["    " + ln for ln in dep_lines],
            "",
        ])

        return jsonify({
            "success": True,
            "dag_id": dag_id,
            "ordered_models": ordered,
            "relevant_edge_count": len(relevant_edges),
            "airflow_python": airflow_python,
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/lineage/table-level", methods=["GET"])
def api_lineage_table_level():
    """Return table-level lineage edges (§2.2)."""
    try:
        graph = _build_model_graph()
        table_edges = [e for e in graph["edges"] if e["type"] in ("source", "ref")]
        return jsonify({"success": True, "edges": table_edges, "node_count": len(graph["nodes"])})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/lineage/column-level", methods=["GET"])
def api_lineage_column_level():
    """Return best-effort column-level lineage mapping for one model (§2.3)."""
    model = (request.args.get("model") or "").strip()
    if not model:
        return jsonify({"error": "model is required"}), 400
    try:
        deep = str(request.args.get("deep", "1")).lower() not in ("0", "false", "no")
        max_depth = max(1, min(int(request.args.get("max_depth", 5)), 12))
        data = _build_column_lineage(model, deep=deep, max_depth=max_depth)
        return jsonify({"success": True, **data})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/suggestions/fact-dim", methods=["GET"])
def api_suggest_fact_dim():
    """Suggest fact->dimension mappings using pattern + FK + stats (§1.1, §2.1)."""
    if not db_service:
        return jsonify({"error": "Not connected"}), 400
    try:
        table = (request.args.get("table") or "").strip()
        if not table:
            return jsonify({"error": "table is required"}), 400

        cols = db_service.list_columns(table)
        fk_raw = db_service.get_fk_columns(table) or []
        fk_cols: set[str] = set()
        if isinstance(fk_raw, list):
            for fk in fk_raw:
                if isinstance(fk, dict) and fk.get("column"):
                    fk_cols.add(str(fk.get("column")))
                elif isinstance(fk, str):
                    fk_cols.add(fk)
        row_count = db_service._execute(f"SELECT COUNT(*) FROM {_safe_rel_name(table)}")[0][0]

        dim_candidates = set()
        if DIM_DIR.exists():
            dim_candidates.update([f.stem for f in DIM_DIR.glob("dim_*.sql")])
        if current_config and current_config.schema:
            try:
                dim_candidates.update([t for t in db_service.list_tables(schema_override=current_config.schema) if t.startswith("dim_")])
            except Exception:
                pass

        lookup_like = re.compile(r"(status|code|type|flag|country|currency)", re.IGNORECASE)
        suggestions = []

        for col_name, col_type in cols:
            raw = col_name.lower()
            norm = _normalize_token(raw)
            best = None
            best_score = 0
            best_reasons: list[str] = []

            # column stats (cheap) for lookup-like dimensions
            cardinality_ratio = None
            if row_count and lookup_like.search(raw):
                try:
                    dcnt = db_service._execute(f"SELECT COUNT(DISTINCT {col_name}) FROM {_safe_rel_name(table)}")[0][0]
                    cardinality_ratio = (dcnt / row_count) if row_count else None
                except Exception:
                    cardinality_ratio = None

            for dim in sorted(dim_candidates):
                core = _normalize_token(dim.replace("dim_", ""))
                score = 0
                reasons = []

                if col_name in fk_cols:
                    score += 25
                    reasons.append("FK metadata")
                if raw.endswith(("_id", "_key", "_fk")):
                    score += 30
                    reasons.append("ID pattern")
                if core and (core in norm or norm in core):
                    score += 35
                    reasons.append("name match")
                if raw in ("country", "country_code") and "country" in core:
                    score += 25
                    reasons.append("geo semantic")
                if raw in ("currency", "currency_code") and "currency" in core:
                    score += 25
                    reasons.append("currency semantic")
                if cardinality_ratio is not None and cardinality_ratio < 0.35 and any(k in core for k in ("status", "lookup", "type", "currency", "country")):
                    score += 15
                    reasons.append("low-cardinality stats")

                if score > best_score:
                    best_score = score
                    best = dim
                    best_reasons = reasons

            if best and best_score >= 45:
                suggestions.append({
                    "fact_column": col_name,
                    "suggested_dim": best,
                    "confidence": min(95, best_score),
                    "reason": ", ".join(best_reasons) if best_reasons else "heuristic",
                })

        suggestions = sorted(suggestions, key=lambda x: x["confidence"], reverse=True)
        return jsonify({"success": True, "table": table, "suggestions": suggestions})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/suggestions/dim-fact", methods=["GET"])
def api_suggest_dim_fact():
    """Suggest fact models likely referencing a dimension (§1.1 reverse direction)."""
    dim_name = (request.args.get("dim_name") or "").strip()
    if not dim_name:
        return jsonify({"error": "dim_name is required"}), 400
    try:
        core = dim_name.replace("dim_", "").lower()
        facts = []
        if FACT_DIR.exists():
            for f in FACT_DIR.glob("fact_*.sql"):
                try:
                    text = f.read_text(encoding="utf-8").lower()
                except Exception:
                    text = ""
                if not text:
                    continue
                if dim_name.lower() in text or core in text:
                    hint_cols = sorted(set(re.findall(r"([a-zA-Z_][a-zA-Z0-9_]*(?:_id|_key|_fk))", text)))[:8]
                    facts.append({
                        "fact_model": f.stem,
                        "hint_columns": hint_cols,
                        "matched": True,
                    })
        return jsonify({"success": True, "dim_name": dim_name, "facts": facts})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/suggestions/grain", methods=["GET"])
def api_suggest_grain():
    """Suggest single/composite grain columns (§2.2)."""
    if not db_service:
        return jsonify({"error": "Not connected"}), 400
    try:
        table = (request.args.get("table") or "").strip()
        if not table:
            return jsonify({"error": "table is required"}), 400

        context = (request.args.get("context") or "").strip()
        schema_override = None
        if context:
            cfg = _get_config_for_context(context)
            if table.lower().startswith(("dim_", "fact_")):
                schema_override = (cfg.get("schema") or "").strip() or None
            else:
                schema_override = (cfg.get("source_schema") or cfg.get("schema") or "").strip() or None
        if not schema_override:
            schema_override = _resolve_table_schema(table)
        rel = _safe_rel_name(table, schema_override=schema_override)
        try:
            cols = db_service.list_columns(table, schema_override=schema_override)
        except Exception:
            return jsonify({"success": True, "table": table, "single": [], "composite": [], "row_count": 0})
        try:
            total = db_service._execute(f"SELECT COUNT(*) FROM {rel}")[0][0]
        except Exception:
            # Không truy cập được relation (vd. model dbt chưa materialize): trả rỗng để UI vẫn dùng heuristic fallback.
            return jsonify({"success": True, "table": table, "single": [], "composite": [], "row_count": 0})
        if not total:
            return jsonify({"success": True, "table": table, "single": [], "composite": []})

        pat = re.compile(r"(^id$|_id$|_key$|_fk$|line_id$|invoice_line_id$|_number$|_no$|transaction_)", re.IGNORECASE)
        candidates = [c[0] for c in cols if pat.search(c[0])][:8]

        single = []
        for c in candidates:
            try:
                qc = _pg_quote_ident(c)
                uniq = db_service._execute(f"SELECT COUNT(DISTINCT {qc}) FROM {rel}")[0][0]
                ratio = (uniq / total) if total else 0
                if ratio >= 0.95:
                    single.append({"columns": [c], "uniqueness_ratio": round(ratio, 4)})
            except Exception:
                continue

        composite = []
        for i in range(len(candidates)):
            for j in range(i + 1, len(candidates)):
                a = candidates[i]
                b = candidates[j]
                expr = _distinct_combo_expr(_pg_quote_ident(a), _pg_quote_ident(b))
                try:
                    uniq = db_service._execute(f"SELECT COUNT(DISTINCT {expr}) FROM {rel}")[0][0]
                    ratio = (uniq / total) if total else 0
                    if ratio >= 0.98:
                        composite.append({"columns": [a, b], "uniqueness_ratio": round(ratio, 4)})
                except Exception:
                    continue

        single = sorted(single, key=lambda x: x["uniqueness_ratio"], reverse=True)
        composite = sorted(composite, key=lambda x: x["uniqueness_ratio"], reverse=True)
        return jsonify({"success": True, "table": table, "single": single[:6], "composite": composite[:6], "row_count": total})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/dashboard", methods=["GET"])
def api_dashboard():
    """API_CONTRACT: Dashboard data — model counts + run history + trends."""
    staging_dir = MODELS_DIR / "staging"
    dim_dir = DIM_DIR
    fact_dir = FACT_DIR

    def count_sql(d):
        if not d.exists():
            return 0
        return len([f for f in d.iterdir() if f.suffix == ".sql"])

    # Count source tables from connected DB (if available)
    sources_count = 0
    try:
        if db_service is not None:
            tables = db_service.list_tables()
            sources_count = len(tables) if tables else 0
    except Exception:
        pass

    # Count dbt tests from schema.yml files
    tests_count = 0
    try:
        import yaml as _yaml
        for schema_file in MODELS_DIR.rglob("schema.yml"):
            try:
                data = _yaml.safe_load(schema_file.read_text())
                for model in (data or {}).get("models", []):
                    for col in model.get("columns", []):
                        tests_count += len(col.get("tests", []))
            except Exception:
                pass
    except ImportError:
        pass

    stats = {
        "staging": count_sql(staging_dir),
        "dimensions": count_sql(dim_dir),
        "facts": count_sql(fact_dir),
        "sources": sources_count,
        "tests_count": tests_count,
    }

    # Collect recent runs (newest first, max 20)
    all_runs = sorted(
        _pipeline_runs.values(),
        key=lambda r: r.get("started_at", ""),
        reverse=True,
    )
    run_history = all_runs[:20]

    duration_trend = [
        {
            "run_id": r.get("run_id"),
            "started_at": r.get("started_at"),
            "duration_s": r.get("duration_s"),
            "status": r.get("status"),
        }
        for r in reversed(run_history)
    ]

    error_logs = [
        {
            "run_id": r.get("run_id"),
            "status": r.get("status"),
            "error_excerpt": r.get("error_excerpt"),
            "failed_models": r.get("failed_models", []),
        }
        for r in run_history
        if r.get("status") == "error"
    ]

    try:
        graph_summary = _build_model_graph().get("summary", {})
    except Exception:
        graph_summary = {}

    return jsonify({
        "stats": stats,
        "run_history": run_history,
        "duration_trend": duration_trend,
        "error_logs": error_logs,
        "model_graph_summary": graph_summary,
    })


@app.route("/api/lineage", methods=["GET"])
def api_lineage():
    """Return lineage data (legacy + graph payload)."""
    staging_dir = MODELS_DIR / "staging"
    dim_dir = DIM_DIR
    fact_dir = FACT_DIR

    def list_sql_names(d):
        if not d.exists():
            return []
        return sorted([f.stem for f in d.iterdir() if f.suffix == ".sql"])

    table_count = 0
    try:
        if db_service is not None:
            stg_src_schema = (
                (_schema_config_by_context.get("staging") or {}).get("source_schema")
                or (current_config.source_schema if current_config else None)
                or None
            )
            tables = db_service.list_tables(schema_override=stg_src_schema) if stg_src_schema else db_service.list_tables()
            if not tables and hasattr(db_service, "list_schemas"):
                for cand_schema in db_service.list_schemas() or []:
                    s_low = str(cand_schema).lower()
                    if s_low in ("information_schema", "pg_catalog") or s_low.startswith("pg_"):
                        continue
                    cand_tables = db_service.list_tables(schema_override=cand_schema)
                    if cand_tables:
                        tables = cand_tables
                        break
            table_count = len(tables) if tables else 0
    except Exception:
        pass

    graph = _build_model_graph()
    return jsonify({
        "staging": list_sql_names(staging_dir),
        "dimensions": list_sql_names(dim_dir),
        "facts": list_sql_names(fact_dir),
        "table_count": table_count,
        "nodes": graph.get("nodes", []),
        "edges": graph.get("edges", []),
        "summary": graph.get("summary", {}),
    })


@app.route("/api/models/files", methods=["GET"])
def api_model_files():
    """List model SQL files grouped by topic (staging/dimension/fact)."""
    if db_service is None:
        return jsonify({"error": "Not connected to database"}), 400

    topic_dirs: list[tuple[str, str, Path]] = [
        ("staging", "Staging", MODELS_DIR / "staging"),
        ("dimension", "Dimension", DIM_DIR),
        ("fact", "Fact", FACT_DIR),
    ]
    topics: list[dict] = []
    for topic_id, label, base_dir in topic_dirs:
        files: list[dict] = []
        if base_dir.exists():
            for file_path in sorted(base_dir.glob("*.sql"), key=lambda p: p.name.lower()):
                rel_path = str(file_path.relative_to(PROJECT_ROOT))
                try:
                    modified_at = datetime.fromtimestamp(file_path.stat().st_mtime).isoformat()
                except Exception:
                    modified_at = None
                files.append({
                    "name": file_path.stem,
                    "filename": file_path.name,
                    "path": rel_path,
                    "topic": topic_id,
                    "modified_at": modified_at,
                })
        topics.append({
            "id": topic_id,
            "label": label,
            "count": len(files),
            "files": files,
        })
    return jsonify({"success": True, "topics": topics})


@app.route("/api/models/files/delete", methods=["POST"])
def api_delete_model_file():
    """Delete a model SQL file from models/{staging|dimensions|facts}."""
    if db_service is None:
        return jsonify({"error": "Not connected to database"}), 400

    data = request.get_json() or {}
    topic = str(data.get("topic") or "").strip().lower()
    filename = str(data.get("filename") or "").strip()
    if not topic or not filename:
        return jsonify({"error": "topic và filename là bắt buộc"}), 400
    if not re.match(r"^[A-Za-z0-9_\-]+\.sql$", filename):
        return jsonify({"error": "filename không hợp lệ"}), 400

    topic_dir_map: dict[str, Path] = {
        "staging": MODELS_DIR / "staging",
        "dimension": DIM_DIR,
        "fact": FACT_DIR,
    }
    base_dir = topic_dir_map.get(topic)
    if base_dir is None:
        return jsonify({"error": "topic không hợp lệ"}), 400

    file_path = (base_dir / filename).resolve()
    try:
        file_path.relative_to(base_dir.resolve())
    except Exception:
        return jsonify({"error": "Đường dẫn file không hợp lệ"}), 400

    if not file_path.exists():
        return jsonify({"error": "File không tồn tại"}), 404

    try:
        file_path.unlink()
    except Exception as e:
        return jsonify({"error": f"Không thể xóa file: {e}"}), 500

    return jsonify({"success": True, "deleted": str(file_path.relative_to(PROJECT_ROOT))})


def _extract_failed_models(output: str) -> list[str]:
    """Best-effort extraction of failed dbt model names from logs."""
    failed: set[str] = set()
    text = output or ""
    patterns = [
        re.compile(r"failure\s+in\s+model\s+([A-Za-z0-9_\.]+)", re.IGNORECASE),
        re.compile(r"error\s+in\s+model\s+([A-Za-z0-9_\.]+)", re.IGNORECASE),
        re.compile(r"model\s+([A-Za-z0-9_\.]+)\s+\.{3}.*?(error|fail)", re.IGNORECASE),
    ]
    for line in text.splitlines():
        ll = line.strip()
        for p in patterns:
            m = p.search(ll)
            if m:
                name = (m.group(1) or "").split(".")[-1]
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
                    failed.add(name)
    return sorted(failed)


def _extract_error_excerpt(output: str, max_lines: int = 8) -> str:
    lines = [ln.strip() for ln in (output or "").splitlines() if ln.strip()]
    bad = [ln for ln in lines if any(k in ln.lower() for k in ("error", "fail", "exception", "traceback"))]
    if bad:
        return "\n".join(bad[:max_lines])
    return "\n".join(lines[-max_lines:]) if lines else ""


def _guess_pipeline_command_type(command: str) -> str:
    c = (command or "").strip().lower()
    if re.search(r"\bdbt\s+compile\b", c):
        return "compile"
    if re.search(r"\bdbt\s+test\b", c):
        return "test"
    if re.search(r"\bdbt\s+run\b", c):
        return "run"
    return "custom"


def _normalize_pipeline_command(command: str) -> list[str]:
    """Parse and strictly allowlist dbt CLI commands for Pipeline Runner."""
    raw = (command or "").strip()
    if not raw:
        raise ValueError("Empty command")
    if any(ch in raw for ch in (";", "|", "&", "`", "$", "\n", "\r")) or ".." in raw:
        raise ValueError("Command contains forbidden shell/path characters")

    cmd_parts = shlex.split(raw)
    if not cmd_parts:
        raise ValueError("Empty command")
    if cmd_parts[0] != "dbt":
        cmd_parts = ["dbt"] + cmd_parts

    allowed_subcommands = {"run", "test", "compile", "build", "ls", "list"}
    if len(cmd_parts) < 2 or cmd_parts[1] not in allowed_subcommands:
        raise ValueError(f"Unsupported dbt subcommand: {cmd_parts[1] if len(cmd_parts) > 1 else ''!r}")

    allowed_value_flags = {"--select", "-s", "--exclude", "--vars", "--threads", "-t", "--target"}
    allowed_bool_flags = {"--full-refresh", "--fail-fast", "--store-failures", "--no-partial-parse"}
    selector_re = re.compile(r"^[+@]?[A-Za-z0-9_.:/*\-]+[+]?$")

    i = 2
    while i < len(cmd_parts):
        tok = cmd_parts[i]
        if tok in allowed_bool_flags:
            i += 1
            continue
        if tok in allowed_value_flags:
            if i + 1 >= len(cmd_parts):
                raise ValueError(f"Flag {tok} requires a value")
            val = cmd_parts[i + 1]
            if tok == "--vars":
                try:
                    parsed_vars = _agent_json.loads(val)
                    if not isinstance(parsed_vars, dict):
                        raise ValueError("--vars must be a JSON object")
                except Exception as exc:
                    raise ValueError(f"Invalid JSON in --vars: {exc}") from exc
                i += 2
            elif tok == "--threads":
                if not val.isdigit() or not (1 <= int(val) <= 16):
                    raise ValueError("--threads must be an integer between 1 and 16")
                i += 2
            elif tok in ("--select", "-s", "--exclude"):
                j = i + 1
                if j >= len(cmd_parts) or cmd_parts[j].startswith("-"):
                    raise ValueError(f"Flag {tok} requires at least one selector")
                while j < len(cmd_parts) and not cmd_parts[j].startswith("-"):
                    if not selector_re.match(cmd_parts[j]) or ".." in cmd_parts[j]:
                        raise ValueError(f"Invalid dbt selector: {cmd_parts[j]!r}")
                    j += 1
                i = j
            else:
                if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", val):
                    raise ValueError(f"Invalid value for {tok}: {val!r}")
                i += 2
            continue
        raise ValueError(f"Disallowed dbt argument/flag: {tok!r}")

    cmd_parts += ["--project-dir", str(PROJECT_ROOT)]
    return cmd_parts


def _append_pipeline_stdout(run_id: str, line: str) -> None:
    entry = _pipeline_runs.get(run_id)
    if not entry:
        return
    existing = entry.get("stdout", "") or ""
    new_out = existing + ("\n" if existing else "") + line
    # keep memory bounded for long logs
    if len(new_out) > 250000:
        new_out = new_out[-250000:]
    entry["stdout"] = new_out


def _run_command_live(cmd_parts: list[str], run_id: str, env: dict, timeout_s: int = 600, banner: str | None = None) -> tuple[int, str]:
    """Run command and stream stdout/stderr into pipeline log state."""
    out_lines: list[str] = []
    if banner:
        out_lines.append(banner)
        _append_pipeline_stdout(run_id, banner)

    try:
        proc = Popen(
            cmd_parts,
            stdout=PIPE,
            stderr=STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            bufsize=1,
        )
    except FileNotFoundError:
        msg = "Không tìm thấy lệnh 'dbt'. Hãy cài dbt-core trong môi trường server."
        out_lines.append(msg)
        _append_pipeline_stdout(run_id, msg)
        return 127, "\n".join(out_lines)

    started = _agent_time.time()
    while True:
        if proc.stdout is None:
            break

        line = proc.stdout.readline()
        if line:
            clean = _strip_ansi(line.rstrip("\n"))
            out_lines.append(clean)
            _append_pipeline_stdout(run_id, clean)
        elif proc.poll() is not None:
            break
        else:
            _agent_time.sleep(0.05)

        if timeout_s and (_agent_time.time() - started) > timeout_s:
            try:
                proc.kill()
            except Exception:
                pass
            timeout_msg = f"[dimfact] Command timeout sau {timeout_s}s"
            out_lines.append(timeout_msg)
            _append_pipeline_stdout(run_id, timeout_msg)
            return 124, "\n".join(out_lines)

    rc = proc.wait()
    return rc, "\n".join(out_lines)


def _start_pipeline_run_async(
    command: str,
    run_tests: bool = False,
    allow_project_mutation: bool = False,
    batch_id: str | None = None,
    dbt_run_id: str | None = None,
) -> str:
    import threading

    run_id = str(uuid4())
    # Batch-scoped id for CDC idempotency inside templates.
    # We keep it stable for the whole pipeline run (and for reruns) to avoid duplicate writes.
    batch_id = (batch_id or "").strip() or uuid4().hex[:8]
    dbt_run_id = (dbt_run_id or "").strip() or batch_id
    command_type = _guess_pipeline_command_type(command)
    _pipeline_runs[run_id] = {
        "run_id": run_id,
        "batch_id": batch_id,
        "status": "running",
        "stdout": "",
        "stderr": "",
        "models_passed": 0,
        "models_failed": 0,
        "failed_models": [],
        "error_excerpt": "",
        "started_at": _agent_time.strftime("%Y-%m-%d %H:%M:%S", _agent_time.localtime()),
        "duration_s": 0,
        "command": command,
        "command_type": command_type,
        "run_tests": bool(run_tests),
        "diagnostics": [],
    }

    def _run_bg():
        t0 = _agent_time.time()
        temp_profile_dir: tempfile.TemporaryDirectory | None = None
        sources_backup: tuple[bool, str] | None = None
        try:
            try:
                sources_backup = _backup_text_file(MODELS_DIR / "sources.yml")
                _ensure_dbt_sources_complete()
                if allow_project_mutation:
                    _ensure_dbt_ref_models()
                    _ensure_dbt_packages()
            except Exception as conf_err:
                _append_pipeline_stdout(run_id, f"[dimfact] Auto-config warning: {conf_err}")

            env = {**os.environ, "PYTHONWARNINGS": "ignore"}
            if current_config is not None:
                temp_profile_dir = _build_temp_profile_dir()
                env["DBT_PROFILES_DIR"] = temp_profile_dir.name

            cmd_parts = _normalize_pipeline_command(command)
            # Inject dbt vars (batch_id/run_id + schemas) so templates can enforce idempotency.
            # Only add if the command doesn't already provide --vars.
            try:
                if "--vars" not in cmd_parts:
                    if current_config:
                        vars_obj = _build_dbt_vars(
                            "staging",
                            cfg=_get_config_for_context("staging"),
                            batch_id=batch_id,
                            run_id=dbt_run_id,
                        )
                    else:
                        vars_obj = _build_dbt_vars(
                            "staging",
                            batch_id=batch_id,
                            run_id=dbt_run_id,
                        )
                    cmd_parts += ["--vars", _agent_json.dumps(vars_obj)]
            except Exception:
                # Vars injection must never break execution.
                pass
            main_rc, main_output = _run_command_live(
                cmd_parts,
                run_id=run_id,
                env=env,
                timeout_s=600,
            )

            combined = main_output

            test_rc = 0
            if run_tests and command_type == "run" and main_rc == 0:
                test_rc, test_output = _run_command_live(
                    ["dbt", "test", "--project-dir", str(PROJECT_ROOT)],
                    run_id=run_id,
                    env=env,
                    timeout_s=600,
                    banner="--- Tests ---",
                )
                combined = (combined + ("\n" + test_output if test_output else "")).strip()

            passed = len(re.findall(r"\bPASS\b", combined, re.IGNORECASE))
            failed_count = len(re.findall(r"\bERROR\b|\bFAIL\b", combined, re.IGNORECASE))
            failed_models = _extract_failed_models(combined)
            error_excerpt = _extract_error_excerpt(combined)
            diagnostics = _parse_dbt_diagnostics(combined)
            if not error_excerpt and diagnostics:
                error_excerpt = str(diagnostics[0].get("message") or "")

            final_ok = (main_rc == 0 and test_rc == 0)
            _pipeline_runs[run_id].update({
                "status": "done" if final_ok else "error",
                "stdout": _pipeline_runs[run_id].get("stdout", combined),
                "stderr": "",
                "models_passed": passed,
                "models_failed": max(failed_count, len(failed_models)),
                "failed_models": failed_models,
                "error_excerpt": error_excerpt,
                "diagnostics": diagnostics,
                "duration_s": round(_agent_time.time() - t0, 1),
            })
        except Exception as exc:
            _pipeline_runs[run_id].update({
                "status": "error",
                "stdout": (_pipeline_runs[run_id].get("stdout", "") + ("\n" if _pipeline_runs[run_id].get("stdout") else "") + str(exc)).strip(),
                "stderr": "",
                "error_excerpt": str(exc),
                "diagnostics": _parse_dbt_diagnostics(str(exc)),
                "duration_s": round(_agent_time.time() - t0, 1),
            })
        finally:
            if temp_profile_dir is not None:
                try:
                    temp_profile_dir.cleanup()
                except Exception:
                    pass
            if sources_backup is not None:
                _restore_text_file(MODELS_DIR / "sources.yml", sources_backup[0], sources_backup[1])

    threading.Thread(target=_run_bg, daemon=True).start()
    return run_id


@app.route("/api/dbt/run-sql", methods=["POST"])
def dbt_run_raw_sql():
    """
    Thực thi trực tiếp một khối SQL/dbt (dán tay hoặc từ file .sql) thông qua
    script sql_runner.py --dbt và trả lại đầy đủ stdout/stderr cho frontend.

    Body JSON:
      - sql_text: chuỗi SQL/dbt cần chạy (bắt buộc)
      - input_schema: override schema nguồn cho dbt vars (optional)
      - output_schema: override schema đích cho dbt vars (optional)
      - target_name: tên bảng/model đích trong DB (optional, alias)
      - relation_mode: safe | overwrite | append — cách xử lý khi alias trùng model trong project (optional, mặc định safe)
    """
    data = request.get_json() or {}
    sql_text = (data.get("sql_text") or "").strip()
    if not sql_text:
        return jsonify({"success": False, "error": "Thiếu 'sql_text' để thực thi."}), 400

    input_schema = (data.get("input_schema") or "").strip() or None
    output_schema = (data.get("output_schema") or "").strip() or None
    target_name = (data.get("target_name") or "").strip() or None
    for field_name, field_val in (
        ("input_schema", input_schema),
        ("output_schema", output_schema),
        ("target_name", target_name),
    ):
        if field_val and not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", field_val):
            return jsonify({"success": False, "error": f"{field_name} không hợp lệ: {field_val!r}"}), 400
    relation_mode = (data.get("relation_mode") or "safe").strip().lower() or "safe"
    if relation_mode not in ("safe", "overwrite", "append"):
        return jsonify({
            "success": False,
            "error": "relation_mode phải là một trong: safe, overwrite, append.",
        }), 400

    script_path = PROJECT_ROOT / "scripts" / "sql_runner.py"
    if not script_path.exists():
        return jsonify({
            "success": False,
            "error": f"Không tìm thấy script sql_runner.py tại {script_path}",
        }), 200

    env = {**os.environ, "PYTHONWARNINGS": "ignore"}
    temp_profile_dir: tempfile.TemporaryDirectory | None = None
    if current_config is not None:
        try:
            temp_profile_dir = _build_temp_profile_dir()
            env["DBT_PROFILES_DIR"] = temp_profile_dir.name
        except Exception:
            temp_profile_dir = None

    cmd: list[str] = [sys.executable, str(script_path), "--dbt"]
    if input_schema:
        cmd += ["--input-schema", input_schema]
    if output_schema:
        cmd += ["--output-schema", output_schema]
    if target_name:
        cmd += ["--table-name", target_name]
    if relation_mode != "safe":
        cmd += ["--relation-mode", relation_mode]
    cmd.append("-")

    try:
        proc = run(
            cmd,
            input=sql_text,
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=PIPE,
            stderr=PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    except FileNotFoundError:
        return jsonify({
            "success": False,
            "error": "Không tìm thấy Python hoặc không thể gọi sql_runner.py.",
        }), 200
    except TimeoutError:
        return jsonify({
            "success": False,
            "error": "Thực thi dbt SQL quá thời gian cho phép (timeout).",
        }), 200
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Lỗi nội bộ khi chạy sql_runner.py: {e}",
        }), 200
    finally:
        if temp_profile_dir is not None:
            try:
                temp_profile_dir.cleanup()
            except Exception:
                pass

    clean_stdout = _strip_ansi(proc.stdout or "")
    clean_stderr = _strip_ansi(proc.stderr or "")
    success = proc.returncode == 0

    body: dict[str, object] = {
        "success": success,
        "exit_code": proc.returncode,
        "stdout": clean_stdout,
        "stderr": clean_stderr,
    }
    if not success:
        body["error"] = _strip_ansi(
            _dbt_error_from_output(clean_stdout, clean_stderr, proc.returncode)
        )

    # Luôn trả 200 để frontend nhận đầy đủ log; success=false thể hiện trạng thái lỗi.
    return jsonify(body), 200


@app.route("/api/pipeline/run", methods=["POST"])
def api_pipeline_run():
    """API_CONTRACT §6: POST /api/pipeline/run"""
    data = request.get_json() or {}
    command = (data.get("command") or "").strip()
    run_tests = bool(data.get("run_tests", False))
    allow_project_mutation = bool(data.get("allow_project_mutation", False))
    batch_id = (data.get("batch_id") or "").strip() or None
    dbt_run_id = (data.get("run_id") or "").strip() or None

    if not command:
        return jsonify({"error": "Missing command"}), 400
    try:
        _normalize_pipeline_command(command)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    run_id = _start_pipeline_run_async(command, run_tests, allow_project_mutation, batch_id=batch_id, dbt_run_id=dbt_run_id)
    return jsonify({"run_id": run_id, "status": "started"})


@app.route("/api/pipeline/rerun-failed/<run_id>", methods=["POST"])
def api_pipeline_rerun_failed(run_id):
    """Rerun only failed models from a previous run (§7.1)."""
    prev = _pipeline_runs.get(run_id)
    if not prev:
        return jsonify({"error": "Run not found"}), 404

    failed_models = [m for m in (prev.get("failed_models") or []) if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", m)]
    if not failed_models:
        return jsonify({"error": "No failed models found for rerun"}), 400

    # Reuse the same batch_id to keep idempotency guarantees (pre_hook delete uses etl_batch_id).
    prev_batch_id = prev.get("batch_id") or uuid4().hex[:8]

    if current_config:
        vars_obj = _build_dbt_vars(
            "staging",
            cfg=_get_config_for_context("staging"),
            batch_id=prev_batch_id,
            run_id=prev_batch_id,
        )
    else:
        vars_obj = _build_dbt_vars(
            "staging",
            batch_id=prev_batch_id,
            run_id=prev_batch_id,
        )
    vars_json = _agent_json.dumps(vars_obj)
    command = f"dbt run --select " + " ".join(sorted(set(failed_models))) + f" --vars '{vars_json}'"
    new_run_id = _start_pipeline_run_async(command, False, batch_id=prev_batch_id, dbt_run_id=prev_batch_id)
    return jsonify({"run_id": new_run_id, "status": "started", "command": command, "models": failed_models})


@app.route("/api/pipeline/logs/<run_id>", methods=["GET"])
def api_pipeline_logs(run_id):
    """API_CONTRACT §6: GET /api/pipeline/logs/<run_id>"""
    entry = _pipeline_runs.get(run_id)
    if not entry:
        return jsonify({"error": "Run not found"}), 404
    return jsonify(entry)


if __name__ == "__main__":
    host = os.environ.get("DIMFACT_HOST", "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = int(os.environ.get("DIMFACT_PORT", "5050"))
    except ValueError:
        port = 5050
    debug_requested = os.environ.get("DIMFACT_DEBUG", "").strip().lower() in ("1", "true", "yes")
    is_loopback = host in ("127.0.0.1", "localhost", "::1")
    debug_enabled = debug_requested and (
        is_loopback or os.environ.get("DIMFACT_ALLOW_UNSAFE_DEBUG", "").strip() == "1"
    )
    if debug_requested and not debug_enabled:
        print("⚠️  Blocked debug=True on non-loopback host (set DIMFACT_ALLOW_UNSAFE_DEBUG=1 to override).")

    print("=" * 60)
    print("🚀 Dimfact Web Server")
    print("=" * 60)
    print(f"📂 Web directory: {WEB_DIR}")
    vue_dist_ready = VUE_DIST.exists() and (VUE_DIST / "index.html").exists()
    dbt_bin = shutil.which("dbt")
    print(
        f"🎨 Vue dist: {'✓ ready' if vue_dist_ready else '✗ not built (chạy: cd web && npm run build)'}"
    )
    print(
        f"⚙️  dbt CLI: {'✓ ' + dbt_bin if dbt_bin else '✗ not found (chạy: pip install dbt-postgres)'}"
    )
    print(f"🌐 Open browser: http://{host}:{port} (debug={'ON' if debug_enabled else 'OFF'})")
    print("=" * 60)

    app.run(host=host, port=port, debug=debug_enabled, use_reloader=False)
