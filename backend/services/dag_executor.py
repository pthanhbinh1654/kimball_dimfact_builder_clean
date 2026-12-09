"""Built-in SQLAlchemy + SQLGlot DAG executor for standard dbt models (e.g. MySQL 8)."""

from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import text
from sqlalchemy.engine import Engine

from backend.adapters.dialects import quote_ident
from backend.security import validate_identifier
from backend.services.sql_analyzer import extract_model_dependencies

_CONFIG_KV_RE = re.compile(r"(\w+)\s*=\s*['\"]([^'\"]+)['\"]")
_CONFIG_BLOCK_RE = re.compile(r"\{\{-?\s*config\s*\((.*?)\)\s*-?\}\}", re.DOTALL)
_SOURCE_RE = re.compile(r"\{\{\s*source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}")
_REF_RE = re.compile(r"\{\{\s*ref\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}")
_SK_RE = re.compile(r"\{\{\s*dbt_utils\.generate_surrogate_key\(\s*\[(.*?)\]\s*\)\s*\}\}", re.DOTALL)


def plan_execution_order(
    *,
    project_dir: Path,
    default_staging_schema: str,
    default_target_schema: str,
    select_models: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return the topologically ordered list of models queued for execution."""
    models = _load_models(project_dir, default_staging_schema, default_target_schema)
    ordered = _topological_sort(models, select_models)
    return [
        {
            "name": name,
            "layer": models[name]["layer"],
            "schema": models[name]["schema"],
            "materialized": models[name]["materialized"],
            "status": "pending",
            "duration_sec": 0.0,
            "row_count": None,
            "error": None,
        }
        for name in ordered
    ]


def run_dag_build(
    *,
    engine: Engine,
    db_type: str,
    project_dir: Path,
    default_staging_schema: str,
    default_target_schema: str,
    select_models: list[str] | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Compile and execute dbt models + YAML data tests in topological order against live DB."""
    source_map = _load_source_schemas(project_dir)
    models = _load_models(project_dir, default_staging_schema, default_target_schema)
    ordered = _topological_sort(models, select_models)

    model_results: list[dict[str, Any]] = []
    test_results: list[dict[str, Any]] = []
    logs: list[str] = [f"[DAG Executor] Bắt đầu chạy {len(ordered)} model trên {db_type}..."]
    failed = False

    # Build ref lookup table (model_name -> schema)
    ref_schemas = {m["name"]: m["schema"] for m in models.values()}

    for model_name in ordered:
        m = models[model_name]
        if on_event:
            on_event({"kind": "model", "event": "start", "name": model_name})
        t0 = time.perf_counter()
        try:
            compiled = _compile_model_sql(m["sql"], db_type, source_map, ref_schemas)
            _materialize(engine, db_type, m["schema"], model_name, m["materialized"], compiled)
            row_count = _count_rows(engine, db_type, m["schema"], model_name)
            dur = round(time.perf_counter() - t0, 2)
            rec = {"name": model_name, "layer": m["layer"], "schema": m["schema"], "materialized": m["materialized"],
                   "status": "pass", "duration_sec": dur, "row_count": row_count, "error": None}
            msg = f"PASS {m['schema']}.{model_name} ({m['materialized']}, {row_count} dòng, {dur}s)"
        except Exception as exc:
            failed = True
            dur = round(time.perf_counter() - t0, 2)
            rec = {"name": model_name, "layer": m["layer"], "schema": m["schema"], "materialized": m["materialized"],
                   "status": "fail", "duration_sec": dur, "row_count": None, "error": str(exc)}
            msg = f"FAIL {model_name}: {exc}"
        model_results.append(rec)
        logs.append(msg)
        if on_event:
            on_event({"kind": "model", "event": "done", **rec, "log": msg})
        if failed:
            break

    if not failed:
        executed_set = set(ordered)
        for t in _load_yaml_tests(project_dir):
            if t["model"] not in executed_set or t["model"] not in ref_schemas:
                continue
            t0 = time.perf_counter()
            failures, err = _execute_data_test(
                engine, db_type, ref_schemas[t["model"]], t["model"], t["columns"], t["test"]
            )
            dur = round(time.perf_counter() - t0, 2)
            status = "pass" if (err is None and failures == 0) else "fail"
            failed = failed or status == "fail"
            col_tag = "_".join(t["columns"])
            test_name = f"{t['test']}_{t['model']}_{col_tag}"
            trec = {"name": test_name, "model": t["model"], "column": col_tag, "test": t["test"],
                    "status": status, "failures": failures, "duration_sec": dur, "error": err}
            test_results.append(trec)
            msg = f"{status.upper()} test {test_name} (vi phạm: {failures})"
            logs.append(msg)
            if on_event:
                on_event({"kind": "test", "event": "done", **trec, "log": msg})

    return {"status": "failed" if failed else "success", "execution_mode": "builtin_dag",
            "models": model_results, "tests": test_results, "logs": logs}


def _load_source_schemas(project_dir: Path) -> dict[tuple[str, str], str]:
    result: dict[tuple[str, str], str] = {}
    src_yml = project_dir / "models" / "staging" / "_sources.yml"
    if not src_yml.exists():
        return result
    doc = yaml.safe_load(src_yml.read_text(encoding="utf-8")) or {}
    for src in doc.get("sources", []) or []:
        sname = str(src.get("name") or "")
        schema = str(src.get("schema") or sname)
        for tbl in src.get("tables", []) or []:
            tname = str(tbl.get("name") or "")
            if sname and tname:
                result[(sname, tname)] = schema
    return result


def _load_models(project_dir: Path, stg_schema: str, dw_schema: str) -> dict[str, dict[str, Any]]:
    models: dict[str, dict[str, Any]] = {}
    for layer in ("staging", "marts"):
        folder = project_dir / "models" / layer
        if not folder.exists():
            continue
        for sql_file in sorted(folder.glob("*.sql")):
            raw = sql_file.read_text(encoding="utf-8")
            cfg = _parse_config(raw)
            _, refs = extract_model_dependencies(raw)
            default_schema = stg_schema if layer == "staging" else dw_schema
            default_mat = "view" if layer == "staging" else "table"
            models[sql_file.stem] = {
                "name": sql_file.stem,
                "layer": layer,
                "sql": raw,
                "refs": refs,
                "schema": validate_identifier(cfg.get("schema", default_schema), "schema"),
                "materialized": "table" if cfg.get("materialized", default_mat) == "table" else "view",
            }
    return models


def _parse_config(sql: str) -> dict[str, str]:
    m = _CONFIG_BLOCK_RE.search(sql)
    if not m:
        return {}
    return {k: v for k, v in _CONFIG_KV_RE.findall(m.group(1))}


def _topological_sort(models: dict[str, dict[str, Any]], select_models: list[str] | None) -> list[str]:
    subset = set(models.keys())
    if select_models:
        # Include selected models AND their upstream refs so execution succeeds cleanly.
        needed: set[str] = set()
        stack = [m for m in select_models if m in models]
        while stack:
            cur = stack.pop()
            if cur in needed:
                continue
            needed.add(cur)
            for ref in models[cur]["refs"]:
                if ref in models:
                    stack.append(ref)
        subset = needed

    indegree: dict[str, int] = {m: 0 for m in subset}
    dependents: dict[str, list[str]] = defaultdict(list)
    for name in subset:
        for ref in models[name]["refs"]:
            if ref in subset:
                dependents[ref].append(name)
                indegree[name] += 1

    queue = deque(sorted(m for m, deg in indegree.items() if deg == 0))
    ordered: list[str] = []
    while queue:
        cur = queue.popleft()
        ordered.append(cur)
        for nxt in sorted(dependents[cur]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if len(ordered) != len(subset):
        raise ValueError("Phát hiện vòng lặp phụ thuộc (cycle) giữa các model.")
    return ordered


def _compile_model_sql(
    sql: str,
    db_type: str,
    source_map: dict[tuple[str, str], str],
    ref_schemas: dict[str, str],
) -> str:
    body = _CONFIG_BLOCK_RE.sub("", sql)

    def _sub_source(m: re.Match[str]) -> str:
        sname, tname = m.group(1), m.group(2)
        schema = source_map.get((sname, tname), sname)
        return f"{quote_ident(schema, db_type)}.{quote_ident(tname, db_type)}"

    def _sub_ref(m: re.Match[str]) -> str:
        ref_name = m.group(1)
        schema = ref_schemas.get(ref_name, "analytics_dw")
        return f"{quote_ident(schema, db_type)}.{quote_ident(ref_name, db_type)}"

    def _sub_sk(m: re.Match[str]) -> str:
        cols = re.findall(r"['\"]([^'\"]+)['\"]", m.group(1))
        cast_type = "CHAR" if db_type == "mysql" else "TEXT"
        parts = [f"COALESCE(CAST({c} AS {cast_type}), '_null_')" for c in cols] or ["''"]
        return f"MD5(CONCAT_WS('|', {', '.join(parts)}))"

    body = _SOURCE_RE.sub(_sub_source, body)
    body = _REF_RE.sub(_sub_ref, body)
    body = _SK_RE.sub(_sub_sk, body)
    return body.strip().rstrip(";")


def _materialize(
    engine: Engine,
    db_type: str,
    schema: str,
    name: str,
    materialized: str,
    select_sql: str,
) -> None:
    q_sch = quote_ident(schema, db_type)
    q_tbl = quote_ident(name, db_type)
    fqn = f"{q_sch}.{q_tbl}"

    with engine.begin() as conn:
        if db_type == "mysql":
            conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {q_sch}"))
        else:
            conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {q_sch}"))

        existing_type = conn.execute(
            text(
                "SELECT table_type FROM information_schema.tables "
                "WHERE table_schema = :s AND table_name = :t"
            ),
            {"s": schema, "t": name},
        ).scalar()

        if existing_type == "VIEW":
            conn.execute(text(f"DROP VIEW IF EXISTS {fqn}"))
        elif existing_type:
            conn.execute(text(f"DROP TABLE IF EXISTS {fqn}"))

        if materialized == "view":
            conn.execute(text(f"CREATE VIEW {fqn} AS {select_sql}"))
        else:
            conn.execute(text(f"CREATE TABLE {fqn} AS {select_sql}"))


def _count_rows(engine: Engine, db_type: str, schema: str, name: str) -> int:
    fqn = f"{quote_ident(schema, db_type)}.{quote_ident(name, db_type)}"
    with engine.connect() as conn:
        val = conn.execute(text(f"SELECT COUNT(*) FROM {fqn}")).scalar()
        return int(val or 0)


def _load_yaml_tests(project_dir: Path) -> list[dict[str, Any]]:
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


def _execute_data_test(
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
