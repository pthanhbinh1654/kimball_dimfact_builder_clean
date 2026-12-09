"""Advanced DAG executor helpers: native SCD2 Snapshots and Incremental Facts (MySQL 8 & fallback)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import text
from sqlalchemy.engine import Engine

from backend.adapters.dialects import quote_ident
from backend.security import validate_identifier
from backend.services.sql_analyzer import extract_model_dependencies

_SNAP_BLOCK_RE = re.compile(r"\{%-?\s*snapshot\s+(\w+)\s*-?%\}(.*?)\{%-?\s*endsnapshot\s*-?%\}", re.DOTALL)
_CONFIG_BLOCK_RE = re.compile(r"\{\{-?\s*config\s*\((.*?)\)\s*-?\}\}", re.DOTALL)
_KV_STR_RE = re.compile(r"(\w+)\s*=\s*['\"]([^'\"]+)['\"]")
_KV_LIST_RE = re.compile(r"(\w+)\s*=\s*\[([^\]]+)\]")
_INCR_BLOCK_RE = re.compile(r"\{%-?\s*if\s+is_incremental\(\)\s*-?%\}(.*?)\{%-?\s*endif\s*-?%\}", re.DOTALL)
_THIS_RE = re.compile(r"\{\{\s*this\s*\}\}")


def parse_config_extended(sql: str) -> dict[str, Any]:
    """Parse string and list values from a dbt `{{ config(...) }}` block."""
    m = _CONFIG_BLOCK_RE.search(sql)
    if not m:
        return {}
    body = m.group(1)
    cfg: dict[str, Any] = {k: v for k, v in _KV_STR_RE.findall(body)}
    for k, raw_list in _KV_LIST_RE.findall(body):
        cfg[k] = re.findall(r"['\"]([^'\"]+)['\"]", raw_list)
    return cfg


def load_snapshot_models(project_dir: Path, default_target_schema: str) -> dict[str, dict[str, Any]]:
    """Discover all `snapshots/*.sql` files for topological execution before marts."""
    snap_dir = project_dir / "snapshots"
    if not snap_dir.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(snap_dir.glob("*.sql")):
        raw = path.read_text(encoding="utf-8")
        m = _SNAP_BLOCK_RE.search(raw)
        inner = m.group(2) if m else raw
        snap_name = validate_identifier(m.group(1) if m else path.stem, "snapshot")
        cfg = parse_config_extended(inner)
        _, refs = extract_model_dependencies(inner)
        schema = validate_identifier(str(cfg.get("target_schema") or default_target_schema), "schema")
        out[snap_name] = {
            "name": snap_name,
            "layer": "snapshot",
            "sql": inner,
            "refs": refs,
            "schema": schema,
            "materialized": "snapshot",
            "snap_cfg": cfg,
        }
    return out


def prepare_incremental_sql(sql: str, db_type: str, schema: str, name: str, is_incr: bool) -> str:
    """Expand or strip `{% if is_incremental() %}` and `{{ this }}` for DAG execution."""
    fqn = f"{quote_ident(schema, db_type)}.{quote_ident(name, db_type)}"
    if is_incr:
        expanded = _INCR_BLOCK_RE.sub(lambda m: m.group(1), sql)
        return _THIS_RE.sub(fqn, expanded)
    return _INCR_BLOCK_RE.sub("", sql)


def table_exists(engine: Engine, schema: str, name: str) -> str | None:
    with engine.connect() as conn:
        val = conn.execute(
            text(
                "SELECT table_type FROM information_schema.tables "
                "WHERE table_schema = :s AND table_name = :t"
            ),
            {"s": schema, "t": name},
        ).scalar()
        return str(val) if val else None


def materialize_snapshot(
    *,
    engine: Engine,
    db_type: str,
    schema: str,
    name: str,
    select_sql: str,
    snap_cfg: dict[str, Any],
) -> None:
    """Execute real SCD Type 2 snapshot merge (Wave 1 create, Wave 2+ close & insert)."""
    q_sch = quote_ident(schema, db_type)
    q_tbl = quote_ident(name, db_type)
    fqn = f"{q_sch}.{q_tbl}"
    tmp_name = f"_tmp_snap_{name}"[:60]
    tmp_fqn = f"{q_sch}.{quote_ident(tmp_name, db_type)}"

    unique_key = validate_identifier(str(snap_cfg.get("unique_key") or "id"), "unique_key")
    strategy = str(snap_cfg.get("strategy") or "timestamp")
    updated_at = str(snap_cfg.get("updated_at") or "")
    q_uk = quote_ident(unique_key, db_type)
    now_expr = "NOW()" if db_type == "mysql" else "CURRENT_TIMESTAMP"
    ts_expr = f"src.{quote_ident(updated_at, db_type)}" if (strategy == "timestamp" and updated_at) else now_expr
    cast_t = "CHAR" if db_type == "mysql" else "TEXT"

    with engine.begin() as conn:
        if db_type == "mysql":
            conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {q_sch}"))
        else:
            conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {q_sch}"))

        exists = conn.execute(
            text(
                "SELECT table_type FROM information_schema.tables "
                "WHERE table_schema = :s AND table_name = :t"
            ),
            {"s": schema, "t": name},
        ).scalar()

        conn.execute(text(f"DROP TABLE IF EXISTS {tmp_fqn}"))
        conn.execute(text(f"CREATE TABLE {tmp_fqn} AS {select_sql}"))
        cols_res = conn.execute(text(f"SELECT * FROM {tmp_fqn} LIMIT 0"))
        src_cols = [str(c) for c in cols_res.keys()]
        q_src_cols = [quote_ident(c, db_type) for c in src_cols]
        src_select = ", ".join(f"src.{qc}" for qc in q_src_cols)
        scd_id_expr = f"MD5(CONCAT_WS('|', CAST(src.{q_uk} AS {cast_t}), CAST({ts_expr} AS {cast_t})))"
        null_ts = "CAST(NULL AS DATETIME)" if db_type == "mysql" else "CAST(NULL AS TIMESTAMP)"

        if not exists:
            conn.execute(
                text(
                    f"CREATE TABLE {fqn} AS "
                    f"SELECT {src_select}, "
                    f"{scd_id_expr} AS {quote_ident('dbt_scd_id', db_type)}, "
                    f"{ts_expr} AS {quote_ident('dbt_updated_at', db_type)}, "
                    f"{ts_expr} AS {quote_ident('dbt_valid_from', db_type)}, "
                    f"{null_ts} AS {quote_ident('dbt_valid_to', db_type)} "
                    f"FROM {tmp_fqn} src"
                )
            )
            conn.execute(text(f"DROP TABLE IF EXISTS {tmp_fqn}"))
            return

        # Wave 2+: detect changed rows (timestamp newer OR check-cols hash differs)
        if strategy == "timestamp" and updated_at:
            q_upd = quote_ident(updated_at, db_type)
            diff_cond = f"src.{q_upd} > tgt.{quote_ident('dbt_updated_at', db_type)}"
        else:
            raw_checks = snap_cfg.get("check_cols")
            chk_cols = raw_checks if isinstance(raw_checks, list) and raw_checks else [c for c in src_cols if c != unique_key]
            q_chks = [quote_ident(c, db_type) for c in chk_cols if c in src_cols]
            diff_parts = [
                f"COALESCE(CAST(src.{qc} AS {cast_t}), '_null_') <> COALESCE(CAST(tgt.{qc} AS {cast_t}), '_null_')"
                for qc in q_chks
            ] or ["1=0"]
            diff_cond = "(" + " OR ".join(diff_parts) + ")"

        q_vt = quote_ident("dbt_valid_to", db_type)
        # 1. Close superseded open records
        if db_type == "mysql":
            conn.execute(
                text(
                    f"UPDATE {fqn} tgt INNER JOIN {tmp_fqn} src ON tgt.{q_uk} = src.{q_uk} "
                    f"SET tgt.{q_vt} = {ts_expr} "
                    f"WHERE tgt.{q_vt} IS NULL AND {diff_cond}"
                )
            )
        else:
            conn.execute(
                text(
                    f"UPDATE {fqn} tgt SET {q_vt} = {ts_expr} "
                    f"FROM {tmp_fqn} src "
                    f"WHERE tgt.{q_uk} = src.{q_uk} AND tgt.{q_vt} IS NULL AND {diff_cond}"
                )
            )

        # 2. Insert new records + new versions of just-closed records
        all_target_cols = ", ".join(
            [*q_src_cols, quote_ident("dbt_scd_id", db_type), quote_ident("dbt_updated_at", db_type),
             quote_ident("dbt_valid_from", db_type), q_vt]
        )
        conn.execute(
            text(
                f"INSERT INTO {fqn} ({all_target_cols}) "
                f"SELECT {src_select}, {scd_id_expr}, {ts_expr}, {ts_expr}, {null_ts} "
                f"FROM {tmp_fqn} src "
                f"LEFT JOIN {fqn} tgt ON tgt.{q_uk} = src.{q_uk} AND tgt.{q_vt} IS NULL "
                f"WHERE tgt.{q_uk} IS NULL"
            )
        )
        conn.execute(text(f"DROP TABLE IF EXISTS {tmp_fqn}"))


def materialize_incremental(
    *,
    engine: Engine,
    db_type: str,
    schema: str,
    name: str,
    select_sql: str,
    unique_keys: list[str],
) -> None:
    """Execute safe incremental delete+insert merge on an existing target table."""
    q_sch = quote_ident(schema, db_type)
    q_tbl = quote_ident(name, db_type)
    fqn = f"{q_sch}.{q_tbl}"
    tmp_name = f"_tmp_inc_{name}"[:60]
    tmp_fqn = f"{q_sch}.{quote_ident(tmp_name, db_type)}"

    with engine.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {tmp_fqn}"))
        conn.execute(text(f"CREATE TABLE {tmp_fqn} AS {select_sql}"))
        if unique_keys:
            q_uks = [quote_ident(validate_identifier(k, "unique_key"), db_type) for k in unique_keys]
            on_cond = " AND ".join(f"tgt.{qk} = src.{qk}" for qk in q_uks)
            if db_type == "mysql":
                conn.execute(text(f"DELETE tgt FROM {fqn} tgt INNER JOIN {tmp_fqn} src ON {on_cond}"))
            else:
                conn.execute(text(f"DELETE FROM {fqn} tgt USING {tmp_fqn} src WHERE {on_cond}"))
        conn.execute(text(f"INSERT INTO {fqn} SELECT * FROM {tmp_fqn}"))
        conn.execute(text(f"DROP TABLE IF EXISTS {tmp_fqn}"))


def load_yaml_tests(project_dir: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for yml_path in (
        project_dir / "models" / "staging" / "_stg.yml",
        project_dir / "models" / "marts" / "_marts.yml",
    ):
        if not yml_path.exists():
            continue
        doc = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
        for m in doc.get("models", []) or []:
            mname = str(m.get("name") or "")
            for mt in (m.get("data_tests") or m.get("tests") or []):
                if isinstance(mt, dict) and "dbt_utils.unique_combination_of_columns" in mt:
                    cfg = mt["dbt_utils.unique_combination_of_columns"] or {}
                    args = cfg.get("arguments") if isinstance(cfg.get("arguments"), dict) else cfg
                    cols = [str(x) for x in (args.get("combination_of_columns") or []) if x]
                    if len(cols) >= 2:
                        found.append({"model": mname, "columns": cols, "test": "unique_combo"})
            for c in m.get("columns", []) or []:
                cname = str(c.get("name") or "")
                for t in (c.get("data_tests") or c.get("tests") or []):
                    if isinstance(t, str) and t in ("not_null", "unique"):
                        found.append({"model": mname, "columns": [cname], "test": t})
    return found


def execute_data_test(
    engine: Engine,
    db_type: str,
    schema: str,
    model: str,
    columns: list[str],
    test_type: str,
) -> tuple[int, str | None]:
    fqn = f"{quote_ident(schema, db_type)}.{quote_ident(model, db_type)}"
    q_cols = [quote_ident(c, db_type) for c in columns]
    try:
        with engine.connect() as conn:
            if test_type == "not_null":
                sql = f"SELECT COUNT(*) FROM {fqn} WHERE {q_cols[0]} IS NULL"
            elif test_type == "unique_combo":
                csv = ", ".join(q_cols)
                sql = f"SELECT COUNT(*) FROM (SELECT {csv} FROM {fqn} GROUP BY {csv} HAVING COUNT(*) > 1) dup"
            else:
                sql = (
                    f"SELECT COUNT(*) FROM ("
                    f"SELECT {q_cols[0]} FROM {fqn} WHERE {q_cols[0]} IS NOT NULL "
                    f"GROUP BY {q_cols[0]} HAVING COUNT(*) > 1) dup"
                )
            return int(conn.execute(text(sql)).scalar() or 0), None
    except Exception as exc:
        return 1, str(exc)
