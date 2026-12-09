# Dimfact Studio (`v1.5.0`) — Visual dbt Studio for Real-World Databases

[🇻🇳 Tiếng Việt](README.vi.md) · [📦 Changelog](CHANGELOG.md) · [⚙️ Setup](docs/SETUP.md) · [🧭 User Guide](docs/USER_GUIDE.md) · [🏛 Architecture](docs/ARCHITECTURE.md) · [🔒 Security](docs/SECURITY.md)

**Dimfact Studio** is a lightweight, localhost-first **Visual dbt Studio** that turns messy production OLTP databases (**PostgreSQL** & **MySQL 8**) into clean, standard **Kimball Star Schemas** (`Staging → Dimension → Fact`) — with **zero proprietary macros**, **100% manual override control**, real-time build streaming, and an interactive **ERD / Star Schema / DAG / Kimball Bus Matrix** canvas.

> **Version History:** The original V1 monolith (`dimfact_web.py`) is preserved untouched on Git tag **`v1.0.0`**. Release **`v1.5.0`** is a complete, modular rebuild designed for day-to-day usability and messy real-world schemas.

---

## Why `v1.5.0`?

| Capability | `v1.0.0` (Legacy) | `v1.5.0` (Current) |
|---|---|---|
| **Workflow & UI** | 9 scattered pages, 6,100+ line monolith | **4 unified steps** (`Sources → Models → Run → Lineage`), Vue 3 + TypeScript |
| **Database Support** | PostgreSQL + Airbyte CDC lock-in | **PostgreSQL 15** (`dbt Core`) + **MySQL 8** (built-in SQLGlot `DAG Executor`), per-DB isolated workspaces |
| **Messy Production DBs** | Assumed clean PKs & Airbyte metadata | **Composite PK/Grain**, **Dedup** (incl. 2-col CDC), **Soft Delete**, **Polymorphic** (`entity_type + entity_id`), **Role-Playing Dims**, **Snowflake 3+ levels**, **Factless**, **Orphan `-1`** |
| **Manual Control** | Rigid auto-generation | Per-table overrides, multi-join editor, inline Dim lookup editor, **direct SQLGlot-validated SQL editor** with auto YAML test sync |
| **Visual Lineage & ERD** | Static text / basic view | **Interactive `@xyflow/vue` + `dagre` canvas** (drag-drop, fullscreen, wheel zoom, minimap, Input/Output flow tracing) + **Kimball Bus Matrix** + **Mermaid export** |

---

## Honest Fit: When to Use Dimfact Studio

- **Great fit:** Analytics engineers, BI developers, and small-to-mid data teams modeling PostgreSQL/MySQL OLTP databases into clean dbt Core Star Schemas who want visual speed *without* losing standard dbt SQL ownership or manual override control.
- **Not yet a fit (see roadmap):** Teams requiring built-in SCD Type 2 snapshots (`dbt snapshot`), incremental late-arriving Facts, visual `UNION ALL` builders, SQL Server/DuckDB adapters, or multi-tenant cloud auth — use dbt Cloud / SQLMesh / Coalesce today or wait for `v1.6+`.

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
| [CHANGELOG.md](CHANGELOG.md) | Detailed verified release notes for `v1.5.0` and `v1.0.0` |

## License

MIT — see [LICENSE](LICENSE).
