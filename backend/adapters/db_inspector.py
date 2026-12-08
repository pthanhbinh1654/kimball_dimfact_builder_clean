"""Unified database metadata inspector & previewer built on SQLAlchemy."""

from __future__ import annotations

import datetime
import decimal
import time
from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from backend.adapters.dialects import build_sqlalchemy_url, get_dialect, quote_ident
from backend.security import to_snake_case, validate_identifier

_NUMERIC_HINTS = ("int", "numeric", "decimal", "float", "double", "real", "money")
_DATE_HINTS = ("date", "time", "timestamp")


def create_db_engine(cfg: dict[str, Any]) -> Engine:
    url = build_sqlalchemy_url(cfg)
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


def test_engine(engine: Engine, db_type: str) -> dict[str, Any]:
    spec = get_dialect(db_type)
    t0 = time.perf_counter()
    with engine.connect() as conn:
        ver_sql = "SELECT version()" if spec.key == "postgres" else "SELECT VERSION()"
        version = str(conn.execute(text(ver_sql)).scalar() or "")
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    schemas = list_schemas(engine, db_type)
    return {
        "version": version.split(",")[0][:80],
        "latency_ms": latency_ms,
        "schemas": schemas,
        "dialect": spec.key,
    }


def list_schemas(engine: Engine, db_type: str) -> list[str]:
    spec = get_dialect(db_type)
    insp = inspect(engine)
    raw = insp.get_schema_names()
    excluded = set(spec.system_schemas)
    result = [s for s in raw if s.lower() not in excluded and not s.startswith("pg_temp")]
    return sorted(result)


def list_tables(engine: Engine, db_type: str, schema: str) -> list[dict[str, Any]]:
    validate_identifier(schema, "schema")
    insp = inspect(engine)
    tables = insp.get_table_names(schema=schema)
    views = insp.get_view_names(schema=schema)
    rows: list[dict[str, Any]] = []
    with engine.connect() as conn:
        for name in sorted(tables):
            rows.append(
                {
                    "name": name,
                    "kind": "table",
                    "row_count": _safe_row_count(conn, db_type, schema, name),
                }
            )
        for name in sorted(views):
            rows.append(
                {
                    "name": name,
                    "kind": "view",
                    "row_count": None,
                }
            )
    return rows


def inspect_table(engine: Engine, db_type: str, schema: str, table: str) -> dict[str, Any]:
    validate_identifier(schema, "schema")
    validate_identifier(table, "table")
    insp = inspect(engine)
    cols_raw = insp.get_columns(table, schema=schema)
    pk_info = insp.get_pk_constraint(table, schema=schema) or {}
    pk_cols = list(pk_info.get("constrained_columns") or [])
    fk_raw = insp.get_foreign_keys(table, schema=schema) or []

    fks = [
        {
            "columns": list(fk.get("constrained_columns") or []),
            "referred_schema": fk.get("referred_schema") or schema,
            "referred_table": fk.get("referred_table") or "",
            "referred_columns": list(fk.get("referred_columns") or []),
        }
        for fk in fk_raw
    ]

    columns: list[dict[str, Any]] = []
    suggested_date = ""
    numeric_measure_count = 0
    for col in cols_raw:
        cname = str(col["name"])
        ctype = str(col["type"])
        tlow = ctype.lower()
        is_pk = cname in pk_cols
        is_num = any(h in tlow for h in _NUMERIC_HINTS) and not is_pk and not cname.lower().endswith("_id")
        is_date = any(h in tlow for h in _DATE_HINTS)
        if is_num:
            numeric_measure_count += 1
        if is_date and not suggested_date:
            suggested_date = cname
        columns.append(
            {
                "name": cname,
                "suggested_name": to_snake_case(cname),
                "type": ctype,
                "nullable": bool(col.get("nullable", True)),
                "is_pk": is_pk,
                "is_numeric": is_num,
                "is_date": is_date,
            }
        )

    suggested_pk = pk_cols[0] if pk_cols else _guess_pk(columns)
    role_hint = "fact" if (len(fks) >= 2 or (numeric_measure_count >= 2 and bool(suggested_date))) else "dimension"

    return {
        "schema": schema,
        "table": table,
        "columns": columns,
        "primary_keys": pk_cols,
        "foreign_keys": fks,
        "suggested_pk": suggested_pk,
        "suggested_date": suggested_date,
        "role_hint": role_hint,
    }


def preview_table(
    engine: Engine,
    db_type: str,
    schema: str,
    table: str,
    limit: int = 10,
) -> dict[str, Any]:
    validate_identifier(schema, "schema")
    validate_identifier(table, "table")
    safe_limit = max(1, min(int(limit), 50))
    q_schema = quote_ident(schema, db_type)
    q_table = quote_ident(table, db_type)
    sql = text(f"SELECT * FROM {q_schema}.{q_table} LIMIT :lim")
    with engine.connect() as conn:
        res = conn.execute(sql, {"lim": safe_limit})
        col_names = list(res.keys())
        rows = [[_serialize_cell(v) for v in row] for row in res.fetchall()]
        total = _safe_row_count(conn, db_type, schema, table)
    return {
        "columns": col_names,
        "rows": rows,
        "row_count": total,
        "preview_limit": safe_limit,
    }


def _safe_row_count(conn: Any, db_type: str, schema: str, table: str) -> int | None:
    try:
        q_schema = quote_ident(schema, db_type)
        q_table = quote_ident(table, db_type)
        val = conn.execute(text(f"SELECT COUNT(*) FROM {q_schema}.{q_table}")).scalar()
        return int(val) if val is not None else 0
    except Exception:
        return None


def _guess_pk(columns: list[dict[str, Any]]) -> str:
    for c in columns:
        low = c["name"].lower()
        if low == "id" or low.endswith("_id"):
            return c["name"]
    return columns[0]["name"] if columns else ""


def _serialize_cell(val: Any) -> Any:
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if isinstance(val, decimal.Decimal):
        return float(val)
    if isinstance(val, (datetime.datetime, datetime.date, datetime.time)):
        return val.isoformat()
    return str(val)
