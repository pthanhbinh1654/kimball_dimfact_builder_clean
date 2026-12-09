"""Idempotent generator for models/staging/_sources.yml and model YAML tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from backend.security import validate_identifier


def upsert_source_tables(
    project_dir: Path,
    source_name: str,
    schema_name: str,
    table_names: list[str],
) -> Path:
    """Register or merge source tables into models/staging/_sources.yml without losing existing ones."""
    validate_identifier(source_name, "source_name")
    validate_identifier(schema_name, "schema")
    clean_tables = [validate_identifier(t, "table") for t in table_names]

    path = project_dir / "models" / "staging" / "_sources.yml"
    path.parent.mkdir(parents=True, exist_ok=True)

    doc: dict[str, Any] = {"version": 2, "sources": []}
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("sources"), list):
            doc = loaded

    sources_list: list[dict[str, Any]] = doc["sources"]
    target_src = next((s for s in sources_list if s.get("name") == source_name), None)
    if target_src is None:
        target_src = {"name": source_name, "schema": schema_name, "tables": []}
        sources_list.append(target_src)
    else:
        target_src["schema"] = schema_name
        if not isinstance(target_src.get("tables"), list):
            target_src["tables"] = []

    existing = {str(t.get("name")) for t in target_src["tables"] if isinstance(t, dict)}
    for tbl in clean_tables:
        if tbl not in existing:
            target_src["tables"].append({"name": tbl})
            existing.add(tbl)

    target_src["tables"].sort(key=lambda item: str(item.get("name", "")))
    path.write_text(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def upsert_model_yml(
    yml_path: Path,
    model_name: str,
    description: str,
    columns: list[dict[str, Any]],
    composite_unique_columns: list[str] | None = None,
) -> Path:
    """Merge a model's column & composite-key tests into _stg.yml or _marts.yml cleanly."""
    yml_path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {"version": 2, "models": []}
    if yml_path.exists():
        loaded = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("models"), list):
            doc = loaded

    clean_cols: list[dict[str, Any]] = []
    for col in columns:
        cname = str(col.get("name") or "").strip()
        tests = [t for t in (col.get("tests") or []) if t in ("not_null", "unique")]
        if not cname or not tests:
            continue
        clean_cols.append({"name": cname, "data_tests": tests})

    entry: dict[str, Any] = {"name": model_name, "description": description}
    clean_combo = [validate_identifier(c, "composite_key") for c in (composite_unique_columns or []) if c]
    if len(clean_combo) >= 2:
        entry["data_tests"] = [
            {
                "dbt_utils.unique_combination_of_columns": {
                    "arguments": {
                        "combination_of_columns": clean_combo,
                        "quote_columns": True,
                    }
                }
            }
        ]
    if clean_cols:
        entry["columns"] = clean_cols

    models = [m for m in doc["models"] if not (isinstance(m, dict) and m.get("name") == model_name)]
    models.append(entry)
    models.sort(key=lambda item: str(item.get("name", "")))
    doc["models"] = models
    yml_path.write_text(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return yml_path
