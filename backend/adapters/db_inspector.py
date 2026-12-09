"""Unified database metadata inspector & previewer built on SQLAlchemy."""

from __future__ import annotations

import datetime
import decimal
import json
import time
from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from backend.adapters.dialects import build_sqlalchemy_url, get_dialect, quote_ident
from backend.security import to_snake_case, validate_identifier

_NUMERIC_HINTS = ("int", "numeric", "decimal", "float", "double", "real", "money")
_DATE_HINTS = ("date", "time", "timestamp")
_SOFT_DELETE_HINTS = ("deleted_at", "is_deleted", "deleted", "isdeleted", "_ab_cdc_deleted_at", "date_deleted")
_POLY_TYPE_HINTS = ("classname", "class_name", "entity_type", "ref_type", "object_type", "target_type", "record_type")
_POLY_FK_HINTS = ("classpk", "class_pk", "entity_id", "ref_id", "object_id", "target_id", "record_id")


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
            rows.append({"name": name, "kind": "view", "row_count": None})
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
    fallback_date = ""
    suggested_soft_delete = ""
    numeric_measure_count = 0
    for col in cols_raw:
        cname = str(col["name"])
        ctype = str(col["type"])
        tlow = ctype.lower()
        clow = cname.lower()
        snake = to_snake_case(cname)
        is_pk = cname in pk_cols
        is_soft_del = clow in _SOFT_DELETE_HINTS or snake in _SOFT_DELETE_HINTS
        is_num = any(h in tlow for h in _NUMERIC_HINTS) and not is_pk and not snake.endswith("_id") and not snake.endswith("_pk")
        is_date = any(h in tlow for h in _DATE_HINTS)
        if is_num:
            numeric_measure_count += 1
        if is_date and not is_soft_del:
            if any(h in snake for h in ("updated", "modified", "loaded", "ingested")) and not suggested_date:
                suggested_date = cname
            elif not fallback_date:
                fallback_date = cname
        if is_soft_del and not suggested_soft_delete:
            suggested_soft_delete = cname
        columns.append(
            {
                "name": cname,
                "suggested_name": snake,
                "type": ctype,
                "nullable": bool(col.get("nullable", True)),
                "is_pk": is_pk,
                "is_numeric": is_num,
                "is_date": is_date,
                "is_soft_delete": is_soft_del,
            }
        )

    if not suggested_date:
        suggested_date = fallback_date

    suggested_pks = pk_cols if pk_cols else _guess_pks(table, columns)
    suggested_pk = suggested_pks[0] if suggested_pks else ""
    poly_candidates = _discover_polymorphic_pairs(engine, db_type, schema, table, columns)
    role_hint = "fact" if (len(fks) >= 2 or bool(poly_candidates) or (numeric_measure_count >= 2 and bool(suggested_date))) else "dimension"

    return {
        "schema": schema,
        "table": table,
        "columns": columns,
        "primary_keys": pk_cols,
        "foreign_keys": fks,
        "suggested_pk": suggested_pk,
        "suggested_pks": suggested_pks,
        "suggested_date": suggested_date,
        "suggested_soft_delete": suggested_soft_delete,
        "polymorphic_candidates": poly_candidates,
        "role_hint": role_hint,
    }


def _discover_polymorphic_pairs(
    engine: Engine,
    db_type: str,
    schema: str,
    table: str,
    columns: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Detect polymorphic (type_col, fk_col) pairs such as className + classPK and sample distinct values."""
    type_cols = [c for c in columns if c["name"].lower() in _POLY_TYPE_HINTS or c["suggested_name"] in _POLY_TYPE_HINTS]
    fk_cols = [c for c in columns if c["name"].lower() in _POLY_FK_HINTS or c["suggested_name"] in _POLY_FK_HINTS]
    if not type_cols or not fk_cols:
        return []

    q_sch = quote_ident(schema, db_type)
    q_tbl = quote_ident(table, db_type)
    results: list[dict[str, Any]] = []
    with engine.connect() as conn:
        for tc in type_cols:
            q_tc = quote_ident(tc["name"], db_type)
            try:
                rows = conn.execute(
                    text(
                        f"SELECT DISTINCT {q_tc} FROM {q_sch}.{q_tbl} "
                        f"WHERE {q_tc} IS NOT NULL ORDER BY {q_tc} LIMIT 20"
                    )
                ).fetchall()
                vals = [str(r[0]) for r in rows if r[0] is not None]
            except Exception:
                vals = []
            for fc in fk_cols:
                results.append(
                    {
                        "type_column": tc["name"],
                        "type_column_snake": tc["suggested_name"],
                        "fk_column": fc["name"],
                        "fk_column_snake": fc["suggested_name"],
                        "distinct_values": vals,
                    }
                )
    return results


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
    return {"columns": col_names, "rows": rows, "row_count": total, "preview_limit": safe_limit}


def _safe_row_count(conn: Any, db_type: str, schema: str, table: str) -> int | None:
    try:
        q_schema = quote_ident(schema, db_type)
        q_table = quote_ident(table, db_type)
        val = conn.execute(text(f"SELECT COUNT(*) FROM {q_schema}.{q_table}")).scalar()
        return int(val) if val is not None else 0
    except Exception:
        return None


def _guess_pks(table: str, columns: list[dict[str, Any]]) -> list[str]:
    if not columns:
        return []
    tsing = to_snake_case(table).rstrip("s")
    last_word = tsing.split("_")[-1]
    for c in columns:
        sn = c["suggested_name"]
        if sn in ("id", f"{tsing}_id", f"{last_word}_id"):
            return [c["name"]]
    if len(columns) >= 2:
        c0, c1 = columns[0]["suggested_name"], columns[1]["suggested_name"]
        c0_keyish = c0.startswith(("ma_", "so_")) or c0.endswith(("_code", "_id", "_no", "_key", "_date"))
        c1_keyish = c1.endswith(("_no", "_seq", "_line", "_item", "_idx", "_id", "_code"))
        if c0_keyish and c1_keyish and c0 != c1:
            return [columns[0]["name"], columns[1]["name"]]
    if columns[0]["suggested_name"].endswith("_id"):
        return [columns[0]["name"]]
    return [columns[0]["name"]]


_JS_MAX_SAFE_INT = 9007199254740991


def _serialize_cell(val: Any) -> Any:
    if val is None or isinstance(val, (str, float, bool)):
        return val
    if isinstance(val, int):
        # Prevent IEEE-754 precision loss in JavaScript JSON.parse for BIGINT > 2^53-1.
        return str(val) if abs(val) > _JS_MAX_SAFE_INT else val
    if isinstance(val, decimal.Decimal):
        return float(val)
    if isinstance(val, (datetime.datetime, datetime.date, datetime.time)):
        return val.isoformat()
    if isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False)
    return str(val)
