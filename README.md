# Dimfact 🧱📊

> **Automated Kimball Data Warehouse Builder & Pipeline Orchestrator (v1.0.0)** – End-to-End CDC to Star Schema ETL Automation Engine

[🇬🇧 English Version](README.md) | [🇻🇳 Tiếng Việt](README.vi.md)

[![dbt](https://img.shields.io/badge/dbt-core-orange?logo=dbt)](https://www.getdbt.com/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python)](https://www.python.org/)
[![Vue](https://img.shields.io/badge/Vue-3.5-42b883?logo=vuedotjs)](https://vuejs.org/)
[![Flask](https://img.shields.io/badge/Flask-3.0%2B-green?logo=flask)](https://flask.palletsprojects.com/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

---

## 📌 Overview

**Dimfact** (`kimball_dimfact_builder_clean`) is an enterprise-grade automated Kimball dimensional modeling engine and ETL pipeline orchestrator. It bridges raw Change Data Capture (CDC) tables (ingested via Airbyte, Fivetran, or native DBMS replication) to production Data Warehouse star schemas (**Staging -> Dimension -> Fact**) using both an interactive **Web Dashboard UI** and an automated **dbt CLI Orchestrator**.

### ❓ What Problem Does Dimfact Solve?
When ingesting CDC tables into PostgreSQL or MySQL, raw tables are un-modeled, noisy with system metadata (`_airbyte_*`, `_cdc_*`), and difficult to query for business intelligence. Data Engineers traditionally waste weeks manually writing repetitive SQL for:
- Cleaning raw CDC JSON columns into staging views (`stg_*`).
- Generating deterministic surrogate keys and handling Slowly Changing Dimensions (SCD Type 1 & Type 2).
- Managing orphan facts, soft deletes, and incremental watermark tracking (`dim_*` & `fact_*`).
- Writing orchestrator scripts, process locking, and staging table cleanup routines.

**Dimfact automates this entire lifecycle in minutes** via a visual Web UI or a command-line engine.

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    A["Raw CDC Tables<br/>(Airbyte / Fivetran / DBMS)"] -->|Schema Introspection| B["Dimfact Generator Engine<br/>(Web UI / CLI / dwgen)"]
    B -->|Generates Models| C["dbt Models<br/>(models/staging, dimensions, facts)"]
    
    subgraph Pipeline ["Execution Pipeline (scripts/run_pipeline_cli.sh)"]
        D["Staging Stage<br/>stg_*.sql"] -->|staging_schema| E["Dimension Stage<br/>dim_*.sql / SCD2"]
        E -->|dim_schema| F["Fact Stage<br/>fact_*.sql"]
        F -->|fact_schema| G["Optional Cleanup<br/>--cleanup base tables"]
    end
    
    C --> D
    E -.->|insert_unknown_member| F
    F -.->|fact_reprocess_queue| E

    style A fill:#0078D4,color:#fff
    style B fill:#1565c0,color:#fff
    style C fill:#68217a,color:#fff
    style G fill:#2e7d32,color:#fff
```

---

## 🌟 Key Capabilities

- 🎨 **Visual DW Builder (Web Dashboard UI)**: Browse raw tables, map PKs/FKs/Attributes/Measures, configure SCD Type 1 or Type 2 tracking, and generate dbt models with 1 click.
- ⚡ **Automated DW Code Generator (`dwgen`)**: Python engine auto-generates clean dbt SQL models:
  - **Staging (`stg_*.sql`)**: Extracts raw columns and cleans CDC metadata flags.
  - **Dimensions (`dim_*.sql`)**: Manages natural keys, surrogate keys, and SCD Type 1 or Type 2 tracking (`valid_from`, `valid_to`, `is_current`).
  - **Facts (`fact_*.sql`)**: Maps foreign keys to dimension surrogate keys, handles degenerate dimensions, and calculates measure aggregations.
- 🛡️ **Enterprise Kimball Macro Library**:
  - `safe_surrogate_key.sql` & `normalized_hash_diff.sql`: Deterministic hashing across databases.
  - `insert_unknown_member.sql`: Prevents orphan facts when dimension data is missing.
  - `full_refresh_scd2_guard.sql`: Protects SCD2 historical records during full-refresh runs.
  - `soft_delete_columns.sql`: Automatic soft-delete record filtering.
  - `fact_reprocess_queue.sql`: Reprocesses facts when late-arriving dimension records land.
- 🚀 **Sequential Pipeline Orchestrator (`run_pipeline_cli.sh`)**: Manages execution order (`staging` → `dim` → `fact`), process concurrency locking (`/tmp/stagingdimfact_pipeline.lock`), stage timeouts, auto-bootstrapping for missing dimensions, and staging table cleanup (`--cleanup`).
- 🛠️ **1-Command Production Deployment (`package_deploy.sh`)**: Automated bootstrap script for Linux servers setting up Python venv, npm UI, dbt packages, and background `systemd` services.

---

## 📊 Supported Data Warehouses & DBMS

- **Target Data Warehouses**: PostgreSQL (`dbt-postgres`), MySQL (`dbt-mysql`).
- **Metadata Connectors**: PostgreSQL, MySQL, SQL Server, Snowflake, BigQuery.

---

## 📂 Project Structure

```
kimball_dimfact_builder_clean/
├── config/                  # Example configuration files (db_config.example.yml)
├── deploy/                  # Production templates (systemd service, override configs)
├── docs/                    # Architectural specs, API contracts, and runbooks
│   ├── API_CONTRACT.md
│   ├── SYSTEM_GUIDE.md
│   ├── UI_SCREENS.md
│   └── data_dictionary.md
├── macros/                  # Custom dbt macros (surrogate keys, SCD2 guard, watermarks)
├── models/                  # dbt SQL models
│   ├── staging/             # Staging views/tables (stg_*.sql)
│   ├── dimensions/          # Dimension tables (dim_*.sql)
│   └── facts/               # Fact tables (fact_*.sql)
├── scripts/                 # Core CLI tools, web backend, & automation scripts
│   ├── dwgen/               # Generator engine & Jinja templates
│   ├── dimfact_cli.py       # Interactive CLI model generator
│   ├── dimfact_service.py   # Core backend generator service
│   ├── dimfact_web.py       # Flask backend web application
│   ├── package_deploy.sh    # Server bootstrap script
│   └── run_pipeline_cli.sh  # Sequential dbt orchestrator
├── web/                     # Vue 3 + TypeScript + Pinia + Vite frontend UI source code
├── tests/                   # Unit, security, Kimball template & ELT regression tests
├── docker-compose.test-db.yml # Isolated PostgreSQL 15 Airbyte CDC test DB (127.0.0.1:5439)
├── dbt_project.yml          # dbt project settings & schema variables
├── requirements.txt         # Root Python + dbt-postgres dependencies
├── LICENSE                  # MIT License
├── INSTALL_SERVER.vi.md     # Server installation guide (Vietnamese)
├── RUN_PIPELINE_CLI.md      # Quick CLI runbook
└── RUN_SQL_PIPELINE.vi.md   # SQL pipeline execution runbook (Vietnamese)
```

---

## ⚙️ Configuration Guide

### 1. Configure dbt Profile (`~/.dbt/profiles.yml`)

Create or update `~/.dbt/profiles.yml`. **Important**: The profile name MUST be `dimfact_profile` as defined in `dbt_project.yml`.

#### For PostgreSQL:
```yaml
dimfact_profile:
  target: dev
  outputs:
    dev:
      type: postgres
      host: 127.0.0.1
      port: 5432
      user: your_db_user
      password: your_db_password
      dbname: your_database
      schema: public
      threads: 4
```

#### For MySQL:
```yaml
dimfact_profile:
  target: dev
  outputs:
    dev:
      type: mysql
      server: 127.0.0.1
      port: 3306
      user: your_db_user
      password: your_db_password
      schema: your_database
      threads: 4
```

### 2. Configure Pipeline Schemas (`dbt_project.yml`)

Edit schema variables inside `dbt_project.yml` under `vars`:

```yaml
vars:
  raw_schema: raw_data        # Input raw CDC table schema
  staging_schema: staging     # Output schema for stg_* models
  dim_schema: dimensions      # Output schema for dim_* models
  fact_schema: facts           # Output schema for fact_* models
  metadata_schema: pipeline_state # Schema for pipeline watermark metadata
```

Verify your dbt connection:
```bash
source .venv/bin/activate
dbt debug
```

---

## 🖥️ Management Dashboard & Web UI

| Tab / View | Key Functionality |
|---|---|
| **📊 Dashboard** | 2-step PostgreSQL authentication, connection status, and setup guidance. |
| **📥 Staging Builder** | Inspect raw CDC tables, configure grain/dedup/soft-delete, and generate `stg_*.sql`. |
| **🧊 Dimension** | Define natural keys, surrogate keys (`hash`/`sequence`/`uuid`), joins, and SCD Type 0/1/2/3/6 (`dim_*.sql`). |
| **📐 Fact Table** | Map foreign keys to dimensions (with Unknown Member `-1`), degenerate dims, and measures (`fact_*.sql`). |
| **🗂️ Model Files** | Browse, inspect, and safely delete generated SQL models under `models/`. |
| **🧪 dbt SQL Runner** | Run individual dbt models (`staging`, `dim`, `fact`) directly from the UI with live output. |
| **🔀 Pipeline & Lineage** | Visual Lineage DAG, dbt presets, compile preview, and Test Lab (Watermarks, State Diff, Replay, Idempotency). |
| **🏛️ Governance** | Canonical Model Graph, Impact Explorer, Column-level Lineage, Semantic Metrics Registry, Metadata & Data Dictionary. |

---

## 🚀 Getting Started & Execution

### 1. Clone Repository & Setup Environment

```bash
git clone https://github.com/pthanhbinh1654/kimball_dimfact_builder_clean.git
cd kimball_dimfact_builder_clean

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r scripts/requirements.txt dbt-postgres # Or dbt-mysql

dbt deps

cd web && npm install && npm run build && cd ..
```

### 2. Launch Web Dashboard UI (Safe Local Default)

```bash
source .venv/bin/activate
python scripts/dimfact_web.py
```
By default the server binds safely to `http://127.0.0.1:5050` with `debug=OFF`. Override host/port explicitly via environment variables (`DIMFACT_HOST`, `DIMFACT_PORT`) when deploying behind a reverse proxy.

### 3. Spin Up Local ELT Test Database (Optional, Docker)

Test the full Airbyte CDC → Staging → Dimension SCD2 → Fact → Incremental Wave 2 lifecycle with zero external dependencies:

```bash
docker compose -f docker-compose.test-db.yml up -d
# Connect in Dashboard: 127.0.0.1:5439 | user: dimfact_test | password: dimfact_local_dev | db: dimfact_elt_test
# After Wave 1 dbt run, inject Wave 2 CDC (mysql-bin.000003) to verify SCD2 & watermarks:
docker exec -i dimfact_test_postgres psql -U dimfact_test -d dimfact_elt_test < scripts/seed_elt_test_batch2.sql
```

### 4. Run Automated Tests

```bash
pytest tests -v
```

### 5. Run Interactive CLI Model Generator

```bash
source .venv/bin/activate
python scripts/dimfact_cli.py
```

### 6. Execute Full Pipeline Orchestration

```bash
source .venv/bin/activate

# Execute full pipeline (staging -> dim -> fact)
bash scripts/run_pipeline_cli.sh all

# Execute full pipeline with automated staging base-table cleanup
bash scripts/run_pipeline_cli.sh all --cleanup
```

---

## 🌐 Server Deployment (Linux Systemd)

Bootstrap Dimfact automatically on a Linux server:

```bash
chmod +x scripts/package_deploy.sh
bash scripts/package_deploy.sh
```

#### Useful Deployment Flags:
```bash
DBT_ADAPTER=dbt-mysql bash scripts/package_deploy.sh     # Use MySQL dbt adapter
SETUP_SYSTEMD=0 bash scripts/package_deploy.sh          # Skip systemd service setup
RUN_DBT_DEBUG=1 bash scripts/package_deploy.sh          # Run dbt debug check after setup
```

---

## 🔒 Data Integrity & Kimball Guarantees

1. **Deterministic Surrogate Keys**: Generates MD5 hash-based surrogate keys (`safe_surrogate_key.sql`) to prevent key collisions across environments.
2. **Orphan Fact Protection**: Inserts unknown member placeholder rows (`-1` / `Unknown`) to ensure fact records retain referential integrity even when dimensions are missing.
3. **Full-Refresh SCD2 Guards**: Uses snapshot guards (`full_refresh_scd2_guard.sql`) to prevent accidental destruction of historical SCD Type 2 dimension states during `dbt run --full-refresh`.
4. **Single-Instance Process Lock**: Uses `/tmp/stagingdimfact_pipeline.lock` via `flock` to prevent concurrent overlapping pipeline executions.
5. **Staging Storage Optimization**: Optional `--cleanup` flag removes staging base tables while preserving staging views and target dimension/fact tables.

---

## 🛠️ Troubleshooting

- **`dbt: command not found`**: Ensure virtualenv is activated (`source .venv/bin/activate`).
- **`Could not find profile named 'dimfact_profile'`**: Ensure `~/.dbt/profiles.yml` contains `dimfact_profile:` (matching `profile: dimfact_profile` in `dbt_project.yml`).
- **Port 5050 occupied**: Set `DIMFACT_PORT=5051` (e.g. `DIMFACT_PORT=5051 python scripts/dimfact_web.py`) or free port `5050`.

---

## 📚 Related Runbooks & Documentation

- 📖 **Server Bootstrap Guide**: [`INSTALL_SERVER.vi.md`](./INSTALL_SERVER.vi.md)
- ⚡ **CLI Quick Runbook**: [`RUN_PIPELINE_CLI.md`](./RUN_PIPELINE_CLI.md)
- 🛠️ **SQL Pipeline Execution Runbook**: [`RUN_SQL_PIPELINE.vi.md`](./RUN_SQL_PIPELINE.vi.md)
- 📐 **System Guide & Specifications**: [`docs/SYSTEM_GUIDE.md`](./docs/SYSTEM_GUIDE.md)

---

## 📝 License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.

---
*Kimball Data Warehouse Automation Project*
