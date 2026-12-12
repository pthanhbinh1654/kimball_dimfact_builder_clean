"""Workspace configuration, dbt project bootstrap, and thread-safe runtime state."""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.engine import Engine

from backend.security import to_snake_case

logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_workspace_dir() -> Path:
    custom = os.environ.get("DIMFACT_WORKSPACE_DIR", "").strip()
    base = Path(custom).resolve() if custom else (PROJECT_ROOT / "workspace")
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_active_project_slug() -> str:
    conn = app_state.get_connection()
    if not conn:
        return "default"
    db_type = to_snake_case(str(conn.get("db_type") or "db"))
    database = to_snake_case(str(conn.get("database") or "default"))
    return f"{db_type}__{database}"


def get_dbt_project_dir() -> Path:
    project_dir = get_workspace_dir() / "projects" / get_active_project_slug() / "dbt_project"
    ensure_dbt_project(project_dir)
    return project_dir


def get_dbt_profiles_dir() -> Path:
    pdir = get_workspace_dir() / "projects" / get_active_project_slug() / "dbt_profiles"
    pdir.mkdir(parents=True, exist_ok=True)
    return pdir


def ensure_dbt_project(project_dir: Path) -> Path:
    """Create a clean, standard dbt Labs project layout if missing."""
    (project_dir / "models" / "staging").mkdir(parents=True, exist_ok=True)
    (project_dir / "models" / "marts").mkdir(parents=True, exist_ok=True)
    (project_dir / "snapshots").mkdir(parents=True, exist_ok=True)
    (project_dir / "macros").mkdir(parents=True, exist_ok=True)

    dbt_project_yml = project_dir / "dbt_project.yml"
    if not dbt_project_yml.exists():
        cfg = {
            "name": "dimfact_v2",
            "version": "1.6.0",
            "config-version": 2,
            "profile": "dimfact_v2",
            "model-paths": ["models"],
            "snapshot-paths": ["snapshots"],
            "macro-paths": ["macros"],
            "target-path": "target",
            "clean-targets": ["target", "dbt_packages"],
            "models": {
                "dimfact_v2": {
                    "staging": {"+materialized": "view"},
                    "marts": {"+materialized": "table"},
                }
            },
        }
        dbt_project_yml.write_text(
            yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
    else:
        existing_cfg = yaml.safe_load(dbt_project_yml.read_text(encoding="utf-8")) or {}
        if "snapshot-paths" not in existing_cfg:
            existing_cfg["snapshot-paths"] = ["snapshots"]
            dbt_project_yml.write_text(
                yaml.safe_dump(existing_cfg, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )

    packages_yml = project_dir / "packages.yml"
    if not packages_yml.exists():
        packages_yml.write_text(
            yaml.safe_dump(
                {"packages": [{"package": "dbt-labs/dbt_utils", "version": ">=1.1.0,<2.0.0"}]},
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    # Reuse cached dbt_packages from repo root when available (fast & offline-safe).
    cached_pkgs = PROJECT_ROOT / "dbt_packages"
    target_pkgs = project_dir / "dbt_packages"
    if cached_pkgs.exists() and not target_pkgs.exists():
        shutil.copytree(cached_pkgs, target_pkgs, dirs_exist_ok=True)

    # Standard macro so schema names are exact (no target_schema prefix clutter).
    schema_macro = project_dir / "macros" / "generate_schema_name.sql"
    if not schema_macro.exists():
        schema_macro.write_text(
            "{% macro generate_schema_name(custom_schema_name, node) -%}\n"
            "    {%- if custom_schema_name is none -%}\n"
            "        {{ target.schema }}\n"
            "    {%- else -%}\n"
            "        {{ custom_schema_name | trim }}\n"
            "    {%- endif -%}\n"
            "{%- endmacro %}\n",
            encoding="utf-8",
        )
    return project_dir


class AppState:
    """Thread-safe active connection state for the V2 web server."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._engine: Engine | None = None
        self._connection: dict[str, Any] | None = None

    def set_connection(self, engine: Engine, config: dict[str, Any]) -> None:
        with self._lock:
            if self._engine is not None:
                try:
                    self._engine.dispose()
                except Exception as exc:
                    logger.debug("Ignoring engine dispose error on switch: %s", exc)
            self._engine = engine
            self._connection = dict(config)

    def clear_connection(self) -> None:
        with self._lock:
            if self._engine is not None:
                try:
                    self._engine.dispose()
                except Exception as exc:
                    logger.debug("Ignoring engine dispose error on clear: %s", exc)
            self._engine = None
            self._connection = None

    def get_engine(self) -> Engine | None:
        with self._lock:
            return self._engine

    def get_connection(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._connection) if self._connection else None

    def public_connection(self) -> dict[str, Any] | None:
        """Return active connection details with password strictly redacted."""
        cfg = self.get_connection()
        if not cfg:
            return None
        return {k: v for k, v in cfg.items() if k != "password"}


app_state = AppState()


def load_saved_profiles() -> list[dict[str, Any]]:
    path = get_workspace_dir() / "profiles_meta.json"
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return []
        return [{k: v for k, v in item.items() if k != "password"} for item in items if isinstance(item, dict)]
    except Exception:
        return []


def save_profile_meta(profile: dict[str, Any]) -> None:
    """Save non-secret connection presets (host, port, db, user, schemas — NEVER password)."""
    path = get_workspace_dir() / "profiles_meta.json"
    safe_item = {
        "name": str(profile.get("profile_name") or f"{profile.get('db_type')}_{profile.get('database')}"),
        "db_type": profile.get("db_type"),
        "host": profile.get("host"),
        "port": profile.get("port"),
        "database": profile.get("database"),
        "user": profile.get("user"),
        "source_schema": profile.get("source_schema", ""),
        "target_schema": profile.get("target_schema", "analytics_dw"),
    }
    items = [p for p in load_saved_profiles() if p.get("name") != safe_item["name"]]
    items.insert(0, safe_item)
    path.write_text(json.dumps(items[:10], indent=2, ensure_ascii=False), encoding="utf-8")
