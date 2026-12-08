#!/usr/bin/env python3
"""
DWGen - Unified Export
======================
Một điểm duy nhất cho việc export models (staging, dimension, fact) ra thư mục dbt.
Loại bỏ code dư thừa, logic phân tán.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Callable, List, Optional, Set

if TYPE_CHECKING:
    from dimfact_service import DatabaseService, DimensionModel, FactModel

# -----------------------------------------------------------------------------
# Helpers - chuẩn hóa tên bảng
# -----------------------------------------------------------------------------


def _raw_table(table: str, source_name: str = "") -> str:
    """Bỏ prefix stg_ và source_name_ để lấy tên bảng gốc."""
    t = table[4:] if table.startswith("stg_") else table
    if source_name and t.startswith(f"{source_name}_"):
        t = t[len(source_name) + 1 :]
    return t


def _gather_source_tables(dims: list, facts: list) -> Set[str]:
    """Thu thập tất cả source_tables từ dims và facts."""
    out: Set[str] = set()
    for d in dims:
        out.update(getattr(d, "source_tables", []) or [])
    for f in facts:
        out.update(getattr(f, "source_tables", []) or [])
    return out


def _build_staging_cleanup_sql(source_tables: Set[str], source_name: str = "") -> str:
    """
    Build standalone cleanup SQL to run AFTER full pipeline success.
    This file is intentionally separate from model hooks so orchestrator
    (Airflow) can call it as a final step.
    """
    tables = sorted(source_tables)
    if not tables:
        return "-- No staging tables to clean.\n"

    lines = [
        "-- Dimfact cleanup artifact",
        "-- Run ONLY after full pipeline (staging -> dim -> fact) succeeds.",
        "-- Purpose: clear transient staging layer for next cycle.",
        "-- IMPORTANT: do not run this file after staging-only runs.",
        "begin;",
    ]
    for table in tables:
        raw = _raw_table(table, source_name)
        lines.append(f'truncate table if exists {{{{ source(\'staging\', \'stg_{raw}_history\') }}}};')
        lines.append(f'truncate table if exists {{{{ source(\'staging\', \'stg_{raw}\') }}}};')
    lines.append("commit;")
    lines.append("")
    return "\n".join(lines)


# -----------------------------------------------------------------------------
# Export chính
# -----------------------------------------------------------------------------


def export_models(
    session_dimensions: List[dict],
    session_facts: List[dict],
    model_dir: Path,
    *,
    dict_to_dim: Callable[[dict], "DimensionModel"],
    dict_to_fact: Callable[[dict], "FactModel"],
    generate_schema_yml: Callable[[list, list], str],
    generate_sources_yml: Callable[..., str],
    generate_lineage_mermaid: Callable[[list, list], str],
    db_service: Optional["DatabaseService"] = None,
    staging_generator=None,
    generate_staging_from_source_tables: bool = True,
    db_type: str = "postgres",
) -> dict:
    """
    Export toàn bộ models ra thư mục dbt.

    Returns:
        dict với keys: dimensions, facts, staging, schema, sources, lineage
    """
    dim_dir = model_dir / "dimensions"
    fact_dir = model_dir / "facts"
    staging_dir = model_dir / "staging"
    dim_dir.mkdir(parents=True, exist_ok=True)
    fact_dir.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    dims = [dict_to_dim(d) for d in session_dimensions]
    facts = [dict_to_fact(f) for f in session_facts]

    exported = {
        "dimensions": [],
        "facts": [],
        "staging": [],
        "schema": None,
        "sources": None,
        "lineage": None,
        "cleanup": None,
    }

    import re as _re
    _valid_model_re = _re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

    # 1. Dimensions - SQL từ session (đã generate bởi preview)
    for d in session_dimensions:
        name, sql = (d.get("name") or "").strip(), d.get("sql", "")
        if name and sql:
            if not _valid_model_re.match(name):
                raise ValueError(f"Invalid dimension model name: {name!r}")
            target = (dim_dir / f"{name}.sql").resolve()
            target.relative_to(dim_dir.resolve())
            target.write_text(sql, encoding="utf-8")
            exported["dimensions"].append(f"{name}.sql")

    # 2. Facts
    for f in session_facts:
        name, sql = (f.get("name") or "").strip(), f.get("sql", "")
        if name and sql:
            if not _valid_model_re.match(name):
                raise ValueError(f"Invalid fact model name: {name!r}")
            target = (fact_dir / f"{name}.sql").resolve()
            target.relative_to(fact_dir.resolve())
            target.write_text(sql, encoding="utf-8")
            exported["facts"].append(f"{name}.sql")

    # 3. Staging - generate từ source_tables khi có DB (tuỳ chọn)
    source_tables = _gather_source_tables(dims, facts)
    if generate_staging_from_source_tables and db_service and db_service.config and staging_generator:
        cfg = db_service.config
        source_name = getattr(cfg, "source_schema", None) or cfg.schema or "raw"

        for table in sorted(source_tables):
            try:
                raw = _raw_table(table, source_name)
                columns = db_service.list_columns(raw) or db_service.list_columns(table)
                result = staging_generator.generate_from_raw(
                    table_name=table,
                    columns=columns,
                    source_name=source_name,
                    db_type=db_type,
                )
                # V3: generate_from_raw returns dict(sql_history, sql_latest)
                if isinstance(result, dict):
                    sql_history = result.get("sql_history", "")
                    sql_latest = result.get("sql_latest", "")
                    # History view: stg_<raw>_history.sql
                    if sql_history:
                        path_h = staging_dir / f"stg_{raw}_history.sql"
                        path_h.write_text(sql_history, encoding="utf-8")
                        exported["staging"].append(path_h.name)
                    # Join-safe view (latest/dedup): stg_<raw>.sql  (no _latest suffix)
                    if sql_latest:
                        path_l = staging_dir / f"stg_{raw}.sql"
                        path_l.write_text(sql_latest, encoding="utf-8")
                        exported["staging"].append(path_l.name)
                else:
                    # Backward compat: old generator returns str
                    path = staging_dir / f"stg_{raw}.sql"
                    path.write_text(result, encoding="utf-8")
                    exported["staging"].append(path.name)
            except Exception as ex:
                print(f"[export] Staging {table}: {ex}")

    # 3b. Cleanup artifact - run as FINAL step by Airflow/orchestrator.
    # Keep this as a standalone SQL file (no auto-hook) so lifecycle is explicit.
    source_name_for_cleanup = ""
    if db_service and db_service.config:
        cfg = db_service.config
        source_name_for_cleanup = getattr(cfg, "source_schema", None) or cfg.schema or ""
    cleanup_sql = _build_staging_cleanup_sql(source_tables, source_name_for_cleanup)
    cleanup_path = model_dir / "cleanup_staging_after_pipeline.sql"
    cleanup_path.write_text(cleanup_sql, encoding="utf-8")
    exported["cleanup"] = cleanup_path.name

    # 4. schema.yml
    schema_yml = generate_schema_yml(dims, facts)
    (model_dir / "schema.yml").write_text(schema_yml, encoding="utf-8")
    exported["schema"] = "schema.yml"

    # 5. sources.yml - khi có DB
    if db_service and db_service.config:
        cfg = db_service.config
        yml = generate_sources_yml(
            dims,
            facts,
            schema_name=cfg.schema,
            database_name=cfg.database,
            db_type=cfg.dbtype,
            source_schema=getattr(cfg, "source_schema", None),
        )
        if yml:
            (model_dir / "sources.yml").write_text(yml, encoding="utf-8")
            exported["sources"] = "sources.yml"

    # 6. lineage.md
    lineage = generate_lineage_mermaid(dims, facts)
    (model_dir / "lineage.md").write_text(lineage, encoding="utf-8")
    exported["lineage"] = "lineage.md"

    return exported
