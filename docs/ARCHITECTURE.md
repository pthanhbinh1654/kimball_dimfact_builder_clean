# System Architecture (`v1.6.0`)

[← Back to README](../README.md) · [⚙️ Setup](SETUP.md) · [🧭 User Guide](USER_GUIDE.md) · [🔒 Security](SECURITY.md)

---

## 1. High-Level Flow

```mermaid
flowchart LR
    UI["Vue 3 + TypeScript SPA\n(Pinia, @xyflow/vue, dagre)"] -->|HTTP JSON /api/*| API["Flask Modular API\n(sources, models, runs, lineage)"]
    API --> INSP["SQLAlchemy Inspector\n(PG15 & MySQL 8)"]
    API --> GEN["Standard dbt SQL Generators\n(staging, dimension, fact, yml)"]
    API --> AST["SQLGlot AST Engine\n(validate, columns, lineage, join keys)"]
    GEN --> WS["Isolated dbt Workspace\nworkspace/projects/<db_type>__<db>/"]
    WS --> PG["PostgreSQL 15\n(Native dbt Core CLI streaming)"]
    WS --> MY["MySQL 8\n(Built-in SQLGlot DAG Executor)"]
```

---

## 2. Modular Backend Layout (`<= 350` Lines/File Hard Budget)

Every Python file under `backend/` is automatically enforced to stay **`<= 350` lines** by `tests_v2/test_v2_unit_security.py`:

| Module | Responsibility |
|---|---|
| `backend/app.py` | Flask application factory, localhost CORS, `/api/health`, static Vue SPA serving |
| `backend/config.py` | Connection profiles & per-database isolated dbt workspace routing (`workspace/projects/<db_type>__<db>/`) |
| `backend/security.py` | Identifier whitelist, path confinement (`safe_resolve_path`), safe SQL literals, error/password redaction |
| `backend/adapters/dialects.py` | PostgreSQL & MySQL quoting, type & SQLGlot dialect registry |
| `backend/adapters/db_inspector.py` | SQLAlchemy schema/table inspection, PK/Composite PK/soft-delete/polymorphic discovery, safe `BIGINT > 2^53` & JSON cell serialization |
| `backend/generators/staging.py` | Staging SQL (`snake_case`, 1–2 col `ROW_NUMBER()` dedup, soft delete) |
| `backend/generators/dimension.py` & `snapshot.py` | Dimension SQL (`dbt_utils.generate_surrogate_key`, composite BK, chained `j1/j2` Snowflake & self-joins, `Unknown -1`, cross-DB `dim_date`) & native SCD Type 2 `dbt snapshot` (`snapshots/snap_*.sql`) |
| `backend/generators/fact.py` & `union_fact.py` | Fact SQL (safe `updated_at` Incremental, Visual `UNION ALL`, composite grain, Role-Playing `output_alias`, Polymorphic constants, Factless `event_count=1`, secondary Staging joins + attributes, Orphan `-1`) |
| `backend/generators/sources_yml.py` | `_sources.yml`, `_stg.yml`, `_marts.yml` upsert + stale YAML test pruning on manual SQL edits |
| `backend/services/sql_analyzer.py` | SQLGlot dialect validation (including `{% snapshot %}` & `is_incremental()`), CTE output column inference, DAG lineage & `ON` join-key AST extraction |
| `backend/services/dbt_runner.py` & `dbt_stream_parser.py` | UTF-8 `subprocess.Popen` streaming runner for native `dbt build` on PostgreSQL |
| `backend/services/dag_executor.py` | Built-in topological SQLGlot/SQLAlchemy executor (including SCD2 snapshots & incremental upserts) + YAML test runner for MySQL 8 |
| `backend/routers/{sources,models,union_models,_model_helpers,runs,lineage}.py` | Thin HTTP blueprints delegating all logic to services/generators |
| `web/src/` (`<= 500` lines/file, lazy routes) | Vue 3 + TypeScript SPA: `composables/useModelsState.ts`, `components/models/*`, `components/lineage/{lineageLayout.ts,LineageCanvasView.vue,LineageInspector.vue,LineageBusMatrix.vue}` |

---

## 3. Core Architectural Decisions & Trade-Offs

1. **Dual Execution Engine (`dbt Core` for PG15, built-in `DAG Executor` for MySQL 8):**
   - *Why:* `dbt-mysql` on PyPI is incompatible with modern `dbt-core` (`1.13+`). Rather than pinning an obsolete Python/dbt stack or dropping MySQL, Dimfact generates **100% identical standard dbt SQL/YAML files** for both engines, running native `dbt build` on PostgreSQL and executing the topological DAG + YAML tests via SQLAlchemy/SQLGlot on MySQL 8.
   - *Trade-off:* Custom Jinja macros written manually in MySQL models are not compiled by `dbt-mysql`; standard `config()`, `source()`, `ref()`, and `dbt_utils.generate_surrogate_key()` are supported natively.
2. **Per-Database Isolated Workspaces (`workspace/projects/<db_type>__<db>/`):**
   - *Why:* Switching live connections between PostgreSQL and MySQL previously risked mixing `_sources.yml` or dialect-specific SQL in one `dbt_project/` folder. Isolation guarantees clean builds per database.
3. **Standard `dbt Core` Output Over Proprietary Macros:**
   - *Why:* Every generated model is ~25–45 lines of plain dbt SQL with standard `dbt_utils` macros. Teams can check the generated `dbt_project/` folder straight into Git/CI with zero vendor lock-in.
4. **Positional Join Aliases (`j1`, `j2`…) & Smart Auto-Suggest With 100% Manual Override:**
   - *Why:* Heuristics will always hit edge cases in legacy databases (Vietnamese column names, composite keys without SQL PKs, prefixed dims like `dim_org_branches`). Every generated key, join, lookup, and final SQL file can be overridden directly in the UI.
5. **Interactive `@xyflow/vue` + `@dagrejs/dagre` Canvas:**
   - *Why:* Static SVG diagrams become unreadable past ~10 tables. Combining Sugiyama edge-crossing minimization (`dagre`), post-layout overlap resolution, fullscreen viewport, and dual-color Input/Output tracing keeps 30+ table warehouses immediately scannable.
