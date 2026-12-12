"""SQLGlot-powered SQL validation, formatting, and AST lineage extraction."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp
import yaml

from backend.adapters.dialects import get_dialect

logger = logging.getLogger(__name__)

_CONFIG_RE = re.compile(r"\{\{-?\s*config\s*\(.*?\)\s*-?\}\}", re.DOTALL)
_SNAPSHOT_TAG_RE = re.compile(r"\{%-?\s*(?:snapshot\s+\w+|endsnapshot)\s*-?%\}", re.DOTALL)
_INCR_BLOCK_RE = re.compile(r"\{%-?\s*if\s+is_incremental\(\)\s*-?%\}.*?\{%-?\s*endif\s*-?%\}", re.DOTALL)
_SOURCE_RE = re.compile(r"\{\{\s*source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}")
_REF_RE = re.compile(r"\{\{\s*ref\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}")
_SK_RE = re.compile(r"\{\{\s*dbt_utils\.generate_surrogate_key\(\s*\[(.*?)\]\s*\)\s*\}\}", re.DOTALL)
_COMMENT_BLOCK_RE = re.compile(r"\{#.*?#\}", re.DOTALL)


def prepare_sql_for_ast(sql: str) -> str:
    """Replace dbt Jinja expressions with valid SQL placeholders so SQLGlot can parse the AST."""
    cleaned = _COMMENT_BLOCK_RE.sub("", sql)
    cleaned = _SNAPSHOT_TAG_RE.sub("", cleaned)
    cleaned = _INCR_BLOCK_RE.sub("", cleaned)
    cleaned = _CONFIG_RE.sub("", cleaned)
    cleaned = _SOURCE_RE.sub(r"\1.\2", cleaned)
    cleaned = _REF_RE.sub(r"__ref__.\1", cleaned)
    cleaned = _SK_RE.sub(lambda m: _replace_sk_placeholder(m.group(1)), cleaned)
    return cleaned.strip()


def _replace_sk_placeholder(raw_cols: str) -> str:
    cols = re.findall(r"['\"]([^'\"]+)['\"]", raw_cols)
    if not cols:
        return "MD5('')"
    joined = ", ".join(f"CAST({c} AS VARCHAR)" for c in cols)
    return f"MD5(CONCAT({joined}))"


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def validate_sql(sql: str, db_type: str) -> dict[str, Any]:
    """Parse dbt SQL with SQLGlot for the target dialect and return diagnostics + output columns."""
    dialect = get_dialect(db_type).sqlglot_dialect
    ast_sql = prepare_sql_for_ast(sql)
    try:
        parsed = sqlglot.parse_one(ast_sql, read=dialect)
        output_columns = _extract_output_columns(parsed)
        return {
            "valid": True,
            "dialect": dialect,
            "error": None,
            "output_columns": output_columns,
        }
    except Exception as exc:
        return {
            "valid": False,
            "dialect": dialect,
            "error": _ANSI_RE.sub("", str(exc)),
            "output_columns": [],
        }


def _extract_output_columns(tree: exp.Expression) -> list[str]:
    select_node = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if select_node is None:
        return []
    cols = _select_projection_names(select_node)
    if cols:
        return cols
    # Follow `SELECT * FROM <cte>` into the matching CTE definition in WITH clause.
    with_clause = tree.args.get("with_")
    if with_clause and isinstance(select_node.args.get("from_"), exp.From):
        from_expr = select_node.args["from_"].this
        target_cte = from_expr.name if isinstance(from_expr, exp.Table) else ""
        for cte in with_clause.expressions:
            if cte.alias_or_name == target_cte:
                cte_select = cte.this if isinstance(cte.this, exp.Select) else cte.this.find(exp.Select)
                if cte_select is not None:
                    return _select_projection_names(cte_select)
    return []


def _select_projection_names(select_node: exp.Select) -> list[str]:
    cols: list[str] = []
    for projection in select_node.expressions:
        if isinstance(projection, exp.Star):
            continue
        alias = projection.alias_or_name
        if alias:
            cols.append(alias)
    return cols


def extract_model_dependencies(sql: str) -> tuple[list[tuple[str, str]], list[str]]:
    sources = _SOURCE_RE.findall(sql)
    refs = _REF_RE.findall(sql)
    # Preserve order while deduplicating.
    uniq_sources = list(dict.fromkeys((s, t) for s, t in sources))
    uniq_refs = list(dict.fromkeys(refs))
    return uniq_sources, uniq_refs


def extract_lineage(project_dir: Path, db_type: str = "postgres") -> dict[str, Any]:
    """Build a clean DAG of sources -> staging -> marts directly from project SQL files."""
    models_dir = project_dir / "models"
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, str]] = []

    # 1. Load declared sources from _sources.yml
    sources_yml = models_dir / "staging" / "_sources.yml"
    if sources_yml.exists():
        try:
            doc = yaml.safe_load(sources_yml.read_text(encoding="utf-8")) or {}
            for src in doc.get("sources", []) or []:
                sname = str(src.get("name") or "")
                schema = str(src.get("schema") or sname)
                for tbl in src.get("tables", []) or []:
                    tname = str(tbl.get("name") or "")
                    if not tname:
                        continue
                    nid = f"source:{sname}.{tname}"
                    nodes[nid] = {
                        "id": nid,
                        "name": tname,
                        "label": f"{schema}.{tname}",
                        "layer": "source",
                        "columns": [],
                    }
        except Exception as exc:
            logger.warning("Failed to parse _sources.yml for lineage: %s", exc)

    # 2. Scan all SQL models and SCD2 snapshots
    scan_dirs: list[tuple[str, Path]] = [
        ("staging", models_dir / "staging"),
        ("snapshot", project_dir / "snapshots"),
        ("marts", models_dir / "marts"),
    ]
    for layer, layer_dir in scan_dirs:
        if not layer_dir.exists():
            continue
        for sql_file in sorted(layer_dir.glob("*.sql")):
            model_name = sql_file.stem
            sql_text = sql_file.read_text(encoding="utf-8")
            sources, refs = extract_model_dependencies(sql_text)
            check = validate_sql(sql_text, db_type)
            model_kind = _infer_mart_kind(model_name) if layer == "marts" else "staging"
            rel_path = f"snapshots/{sql_file.name}" if layer == "snapshot" else f"models/{layer}/{sql_file.name}"
            nid = f"model:{model_name}"
            nodes[nid] = {
                "id": nid,
                "name": model_name,
                "label": model_name,
                "layer": model_kind,
                "path": rel_path,
                "columns": check["output_columns"],
                "sql_valid": check["valid"],
            }
            ref_keys = _extract_ref_join_keys(sql_text, db_type)
            for sname, tname in sources:
                sid = f"source:{sname}.{tname}"
                if sid not in nodes:
                    nodes[sid] = {
                        "id": sid,
                        "name": tname,
                        "label": f"{sname}.{tname}",
                        "layer": "source",
                        "columns": [],
                    }
                edges.append({"from": sid, "to": nid, "keys": []})
            for ref_name in refs:
                rid = f"model:{ref_name}"
                edges.append({"from": rid, "to": nid, "keys": ref_keys.get(ref_name, [])})

    layer_counts = {"source": 0, "staging": 0, "dimension": 0, "fact": 0}
    for n in nodes.values():
        k = n["layer"]
        if k in layer_counts:
            layer_counts[k] += 1

    return {
        "nodes": list(nodes.values()),
        "edges": edges,
        "summary": layer_counts,
    }


def _extract_ref_join_keys(sql: str, db_type: str) -> dict[str, list[str]]:
    """Map referenced model names to join key expressions extracted from SQLGlot AST."""
    dialect = get_dialect(db_type).sqlglot_dialect
    ast_sql = prepare_sql_for_ast(sql)
    try:
        parsed = sqlglot.parse_one(ast_sql, read=dialect)
    except Exception:
        return {}

    cte_to_ref: dict[str, str] = {}
    with_clause = parsed.args.get("with_")
    if with_clause:
        for cte in with_clause.expressions:
            cte_name = cte.alias_or_name
            for tbl in cte.find_all(exp.Table):
                if tbl.db == "__ref__" and tbl.name:
                    cte_to_ref[cte_name] = tbl.name
                    break

    by_ref: dict[str, list[str]] = {}
    for join in parsed.find_all(exp.Join):
        target = join.this
        tname = target.name if isinstance(target, exp.Table) else ""
        ref_model = cte_to_ref.get(tname) or (tname if isinstance(target, exp.Table) and target.db == "__ref__" else "")
        if not ref_model:
            continue
        on_clause = join.args.get("on")
        if not on_clause:
            continue
        pairs: list[str] = []
        for eq in on_clause.find_all(exp.EQ):
            left, right = eq.this, eq.expression
            if isinstance(left, exp.Column) and isinstance(right, exp.Column):
                pairs.append(f"{left.name} = {right.name}")
            elif isinstance(left, exp.Column) and isinstance(right, exp.Literal):
                pairs.append(f"{left.name}='{right.name}'")
        if pairs:
            by_ref.setdefault(ref_model, []).append(" & ".join(pairs))
    return by_ref


def _infer_mart_kind(model_name: str) -> str:
    low = model_name.lower()
    if low.startswith("fct_") or low.startswith("fact_"):
        return "fact"
    return "dimension"
