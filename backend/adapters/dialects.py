"""Database dialect registry for SQLAlchemy, SQLGlot, and dbt profiles."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.engine import URL


@dataclass(frozen=True)
class DialectSpec:
    key: str
    label: str
    default_port: int
    sqlalchemy_driver: str
    sqlglot_dialect: str
    dbt_type: str
    quote_char: str
    system_schemas: tuple[str, ...]


DIALECTS: dict[str, DialectSpec] = {
    "postgres": DialectSpec(
        key="postgres",
        label="PostgreSQL",
        default_port=5432,
        sqlalchemy_driver="postgresql+psycopg2",
        sqlglot_dialect="postgres",
        dbt_type="postgres",
        quote_char='"',
        system_schemas=("pg_catalog", "information_schema", "pg_toast"),
    ),
    "mysql": DialectSpec(
        key="mysql",
        label="MySQL / MariaDB",
        default_port=3306,
        sqlalchemy_driver="mysql+pymysql",
        sqlglot_dialect="mysql",
        dbt_type="mysql",
        quote_char="`",
        system_schemas=("information_schema", "mysql", "performance_schema", "sys"),
    ),
}


def get_dialect(db_type: str) -> DialectSpec:
    key = (db_type or "").strip().lower()
    if key in ("postgresql", "pg"):
        key = "postgres"
    if key not in DIALECTS:
        supported = ", ".join(d.label for d in DIALECTS.values())
        raise ValueError(f"Hệ quản trị '{db_type}' chưa được hỗ trợ ở v2.0. Hiện hỗ trợ: {supported}.")
    return DIALECTS[key]


def build_sqlalchemy_url(cfg: dict[str, Any]) -> URL:
    spec = get_dialect(str(cfg.get("db_type", "")))
    port_raw = cfg.get("port")
    port = int(port_raw) if str(port_raw or "").strip() else spec.default_port
    query: dict[str, str] = {}
    if spec.key == "mysql":
        query["charset"] = "utf8mb4"
    return URL.create(
        drivername=spec.sqlalchemy_driver,
        username=str(cfg.get("user") or "").strip(),
        password=str(cfg.get("password") or ""),
        host=str(cfg.get("host") or "127.0.0.1").strip(),
        port=port,
        database=str(cfg.get("database") or "").strip(),
        query=query,
    )


def quote_ident(name: str, db_type: str) -> str:
    q = get_dialect(db_type).quote_char
    safe = name.replace(q, q + q)
    return f"{q}{safe}{q}"


def write_dbt_profile(profile_dir: Path, cfg: dict[str, Any]) -> Path:
    """Write a standard dbt profiles.yml for the active database connection."""
    spec = get_dialect(str(cfg.get("db_type", "")))
    port = int(cfg.get("port") or spec.default_port)
    target_schema = str(cfg.get("target_schema") or "analytics_dw").strip()
    output: dict[str, Any] = {
        "type": spec.dbt_type,
        "host": str(cfg.get("host") or "127.0.0.1").strip(),
        "port": port,
        "threads": 4,
    }
    if spec.key == "postgres":
        output.update(
            {
                "user": str(cfg.get("user") or ""),
                "password": str(cfg.get("password") or ""),
                "dbname": str(cfg.get("database") or ""),
                "schema": target_schema,
            }
        )
    else:
        output.update(
            {
                "username": str(cfg.get("user") or ""),
                "password": str(cfg.get("password") or ""),
                "database": str(cfg.get("database") or ""),
                "schema": target_schema,
            }
        )
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile_path = profile_dir / "profiles.yml"
    payload = {
        "dimfact_v2": {
            "target": "dev",
            "outputs": {"dev": output},
        }
    }
    profile_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return profile_path
