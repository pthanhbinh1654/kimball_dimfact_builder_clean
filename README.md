# Dimfact Studio (`v1.6.0`) — Visual dbt Studio for Real-World Databases

[🇻🇳 Tiếng Việt](README.vi.md) · [📦 Changelog](CHANGELOG.md) · [⚙️ Setup](docs/SETUP.md) · [🧭 User Guide](docs/USER_GUIDE.md) · [🏛 Architecture](docs/ARCHITECTURE.md) · [🔒 Security](docs/SECURITY.md)

**Dimfact Studio** is a lightweight, localhost-first **Visual dbt Studio** that turns messy production OLTP databases (**PostgreSQL** & **MySQL 8**) into clean, standard **Kimball Star Schemas** (`Staging → Dimension → Fact`) — with **zero proprietary macros**, **100% manual override control**, real-time build streaming, and an interactive **ERD / Star Schema / DAG / Kimball Bus Matrix** canvas.

> **Version History:** The original V1 monolith (`dimfact_web.py`) is preserved untouched on Git tag **`v1.0.0`**. **`v1.6.0`** builds on the modular `v1.5.0` rebuild with **15/15 `enterprise_bench`** coverage (native SCD Type 2 `dbt snapshot`, safe `updated_at` Incremental Facts, and Visual `UNION ALL` Builder) plus route-level lazy loading and strict per-file modularity (`<= 350L` Python, `<= 500L` Vue/TS).

---

## Why `v1.6.0`?

| Capability | `v1.0.0` (Legacy) | `v1.6.0` (Current) |
|---|---|---|
| **Workflow & UI** | 9 scattered pages, 6,100+ line monolith | **4 unified steps** (`Sources → Models → Run → Lineage`), lazy-loaded Vue 3 + TypeScript (`37 kB` initial JS) |
| **Database Support** | PostgreSQL + Airbyte CDC lock-in | **PostgreSQL 15** (`dbt Core`) + **MySQL 8** (built-in SQLGlot `DAG Executor`), per-DB isolated workspaces |
| **Enterprise DB Patterns (`15/15`)** | Assumed clean PKs & Airbyte metadata | **SCD Type 2 (`dbt snapshot`)**, **Incremental Facts (`updated_at`)**, **Visual `UNION ALL`**, **Composite PK/Grain**, **Dedup** (incl. 2-col CDC), **Soft Delete**, **Polymorphic**, **Role-Playing Dims**, **Snowflake 3+ levels**, **Factless**, **Orphan `-1`** |
| **Manual Control** | Rigid auto-generation | Per-table overrides, multi-join editor, inline Dim lookup editor, **direct SQLGlot-validated SQL editor** with auto YAML test sync |
| **Visual Lineage & ERD** | Static text / basic view | **Interactive `@xyflow/vue` + `dagre` canvas** (drag-drop, fullscreen, wheel zoom, minimap, Input/Output flow tracing) + **Kimball Bus Matrix** + **Mermaid export** |

---

## Honest Fit: When to Use Dimfact Studio

- **Great fit:** Analytics engineers, BI developers, and small-to-mid data teams modeling PostgreSQL/MySQL OLTP databases into clean dbt Core Star Schemas (including SCD Type 2 history, incremental facts, and multi-channel `UNION ALL` facts) who want visual speed *without* losing standard dbt SQL ownership or manual override control.
- **Not yet a fit (see roadmap):** Teams requiring SQL Server (`mssql`), local DuckDB (CSV/Excel/Parquet) adapters, 1-click dbt ZIP export, or multi-tenant cloud auth — see `v1.7` roadmap or use dbt Cloud / SQLMesh / Coalesce today.

---

## Quick Start (3 Minutes)

```bash
# 1. Python backend environment
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r requirements.txt

# 2. Build Vue 3 Studio UI
cd web && npm install && npm run build && cd ..

# 3. Launch Studio (http://127.0.0.1:5050)
python run_v2.py
```

Want ready-made PostgreSQL 15 + MySQL 8 test databases (including the 17-table `enterprise_bench` benchmark)? See [docs/SETUP.md](docs/SETUP.md#docker-dual-db-test-environment).

---

## Documentation Hub

| Document | What You Will Find |
|---|---|
| [docs/SETUP.md](docs/SETUP.md) | Installation (Windows/macOS/Linux), Docker Dual-DB setup, environment variables, troubleshooting |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Step-by-step 4-screen guide, messy DB patterns, manual SQL editing, `enterprise_bench` test playbook |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System diagram, modular backend map (`<= 350` lines/file), Dual-Engine runner, design trade-offs |
| [docs/SECURITY.md](docs/SECURITY.md) | Localhost-first threat model, SQLGlot & path guards, `BIGINT > 2^53` precision handling, known limits |
| [CHANGELOG.md](CHANGELOG.md) | Detailed verified release notes for `v1.6.0`, `v1.5.0`, and `v1.0.0` |

## License

MIT — see [LICENSE](LICENSE).
