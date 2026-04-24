"""
Canonical template resolution + SQL artifact versioning (Kimchinam / Phase 2).

- Override templates dir: env ``DWGEN_TEMPLATES_ROOT``
- Default: ``stagingdimfact/deploy/scripts/dwgen/templates`` (found by walking parents)
- Fallback: co-located ``<this_package>/templates`` (when repo layout differs)
"""
from __future__ import annotations

import os
from pathlib import Path

# Bump when templates or generator contract changes materially (UI Test Lab / diff).
SQL_TEMPLATE_VERSION = "kimchinam-v7.2025.03.13"

_MARKER = "staging_latest.sql.j2"


def get_templates_dir() -> Path:
    """Directory containing *.sql.j2 templates used by all DWGen generators."""
    override = os.environ.get("DWGEN_TEMPLATES_ROOT", "").strip()
    if override:
        return Path(override).resolve()
    here = Path(__file__).resolve()
    for p in here.parents:
        cand = p / "stagingdimfact" / "deploy" / "scripts" / "dwgen" / "templates"
        if (cand / _MARKER).is_file():
            return cand
    return (here.parent / "templates").resolve()


def prepend_sql_banner(
    sql: str,
    *,
    generator: str,
    model_name: str,
    sql_version: str | None = None,
) -> str:
    """Embed version metadata as SQL line comments (parseable by Test Lab / audits)."""
    ver = (sql_version or SQL_TEMPLATE_VERSION).strip()
    name = (model_name or "").strip() or "(unknown)"
    gen = (generator or "").strip() or "(unknown)"
    banner = (
        f"-- dimfact_sql_version: {ver}\n"
        f"-- dimfact_generator: {gen}\n"
        f"-- dimfact_model: {name}\n"
    )
    s = sql or ""
    if s.lstrip().startswith("--"):
        return banner + s
    return banner + "\n" + s
