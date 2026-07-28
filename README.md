# Dimfact — Automated Kimball Data Warehouse Builder & Orchestrator

[![dbt](https://img.shields.io/badge/dbt-core-orange.svg)](https://www.getdbt.com/)
[![Python](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/)
[![React](https://img.shields.io/badge/react-18-61dafb.svg)](https://reactjs.org/)
[![Flask](https://img.shields.io/badge/flask-2.0+-green.svg)](https://flask.palletsprojects.com/)

**Dimfact** (`kimball_dimfact_builder_clean`) is an automated, end-to-end Kimball dimensional modeling engine and ETL pipeline orchestrator. It transforms raw Change Data Capture (CDC) tables (from Airbyte, Fivetran, or native DBMS replication) into production-grade Data Warehouse star schemas (**Staging -> Dimension -> Fact**) using both an interactive **Web Dashboard UI** and an automated **dbt CLI Runner**.

---

## ❓ What Problem Does Dimfact Solve?

When building modern Data Warehouses, raw CDC tables ingested from databases (PostgreSQL, MySQL, SQL Server) into a warehouse (like Postgres or MySQL) are un-modeled, noisy, and difficult to query directly.

Data Engineers traditionally waste weeks manually writing repetitive boilerplate SQL for:
- Cleaning raw CDC JSON and system columns (`stg_*`)
- Generating surrogate keys and handling Slowly Changing Dimensions (SCD Type 1 & Type 2)
- Managing orphan facts, soft deletes, and incremental watermark tracking (`dim_*` & `fact_*`)
- Writing deployment scripts, locks, and cleanup routines.

**Dimfact automates this entire lifecycle in minutes.** With a visual Web UI or a simple CLI, Dimfact introspects your raw tables, generates standard dbt SQL models, and orchestrates full pipeline execution.

---

## 🌟 Key Capabilities

- 🎨 **Visual DW Builder (Web Dashboard UI)**: Connect to PostgreSQL/MySQL, browse raw tables, select PKs/FKs/Attributes/Measures, pick SCD Type 1 or Type 2, and generate dbt models with 1 click.
- ⚡ **Automated DW Code Generator (`dwgen`)**: Python engine auto-generates clean, production-ready dbt models:
  - **Staging (`stg_*.sql`)**: Extracts raw columns and cleans CDC metadata.
  - **Dimensions (`dim_*.sql`)**: Handles natural keys, surrogate keys, and SCD Type 1 or Type 2 tracking (`valid_from`, `valid_to`, `is_current`).
  - **Facts (`fact_*.sql`)**: Maps foreign keys to dimension surrogate keys, handles degenerate dimensions, and calculates aggregations.
- 🛡️ **Enterprise Kimball Macro Library**: Pre-built dbt macros for:
  - `safe_surrogate_key.sql` & `normalized_hash_diff.sql`: Deterministic hashing across databases.
  - `insert_unknown_member.sql`: Prevents orphan facts when dimensions are missing.
  - `full_refresh_scd2_guard.sql`: Protects SCD2 historical data during full-refresh runs.
  - `soft_delete_columns.sql`: Automatic handling of soft-deleted records.
  - `fact_reprocess_queue.sql`: Reprocesses facts when late-arriving dimension data lands.
- 🚀 **Sequential Pipeline Orchestrator (`run_pipeline_cli.sh`)**: Manages execution order (`staging` → `dim` → `fact`), process concurrency locking, per-stage timeouts, auto-bootstrapping for missing dimensions, and optional staging table cleanup (`--cleanup`).
- 🛠️ **1-Command Production Deployment (`package_deploy.sh`)**: Automated bootstrap script for Linux servers that sets up Python virtualenv, installs frontend & dbt dependencies, builds production UI bundles, and registers background `systemd` services.

---

## 📊 Supported Data Warehouses & DBMS

- **Target Data Warehouses**: PostgreSQL (`dbt-postgres`), MySQL (`dbt-mysql`).
- **Metadata Connectors**: PostgreSQL, MySQL, SQL Server, Snowflake, BigQuery.

---

## 🔄 End-to-End Data Flow & Architecture

```
                                  DIMFACT SYSTEM ARCHITECTURE
                                  
+---------------------------------------------------------------------------------------------------+
| 1. RAW INGESTION                                                                                   |
|    Airbyte / Fivetran / CDC  --->  [raw_schema] (raw tables with _airbyte_* / _cdc_* metadata)    |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
| 2. MODEL GENERATION (Dimfact Web UI / CLI)                                                        |
|    Introspects raw tables -> Generates dbt models in models/staging, models/dimensions, models/facts |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
| 3. PIPELINE ORCHESTRATION (scripts/run_pipeline_cli.sh)                                           |
|                                                                                                   |
|    +-------------------+        +--------------------+        +-------------------+               |
|    | STAGING STAGE     | -----> | DIMENSION STAGE    | -----> | FACT STAGE        |               |
|    | (stg_*.sql)       |        | (dim_*.sql / SCD2) |        | (fact_*.sql)      |               |
|    +-------------------+        +--------------------+        +-------------------+               |
|              |                            |                             |                         |
|              v                            v                             v                         |
|       [staging_schema]              [dim_schema]                  [fact_schema]                   |
|                                           ^                             ^                         |
|                                           |                             |                         |
|                                  [insert_unknown_member]      [fact_reprocess_queue]              |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v (Optional: --cleanup)
+---------------------------------------------------------------------------------------------------+
| 4. CLEANUP                                                                                        |
|    Drops staging base tables to optimize storage while keeping views & target models intact.      |
+---------------------------------------------------------------------------------------------------+
```

---

## 🚀 5-Minute Quick Start

### 1. Prerequisites

- Python 3.8+ & `pip`
- Node.js 16+ & `npm`
- `git`, `bash`, `unzip`
- Target Warehouse: PostgreSQL or MySQL

### 2. Installation

```bash
# 1. Clone repository
git clone https://github.com/pthanhbinh1654/kimball_dimfact_builder_clean.git
cd kimball_dimfact_builder_clean

# 2. Setup Python environment and dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r scripts/requirements.txt dbt-postgres # Or dbt-mysql

# 3. Install dbt package dependencies
dbt deps

# 4. Build Frontend UI
cd web
npm install
npm run build
cd ..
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

Edit the schema variables inside `dbt_project.yml` under `vars`:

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

## 💻 Web UI & CLI Usage

### Running the Web Dashboard UI

Start the Flask web service serving the React frontend:

```bash
source .venv/bin/activate
python scripts/dimfact_web.py
```
Open your browser at `http://localhost:5050` (or `http://server-ip:5050`).

### Running the CLI Engine

Generate dbt models interactively or from configuration files:

```bash
source .venv/bin/activate
python scripts/dimfact_cli.py
```

### Running the Full Pipeline

Use `scripts/run_pipeline_cli.sh` to execute sequential pipeline runs:

```bash
source .venv/bin/activate

# Execute full pipeline (staging -> dim -> fact)
bash scripts/run_pipeline_cli.sh all

# Run specific stages
bash scripts/run_pipeline_cli.sh staging
bash scripts/run_pipeline_cli.sh dim
bash scripts/run_pipeline_cli.sh fact

# Run full pipeline with automated staging base-table cleanup
bash scripts/run_pipeline_cli.sh all --cleanup
```

#### Key Pipeline Environment Variables:
- `DBT_THREADS=4`: Set thread concurrency for dbt runs.
- `STAGE_TIMEOUT_SEC=1800`: Set maximum execution time per stage (in seconds).
- `AUTO_BOOTSTRAP_DIM=1`: Auto-detect missing dimension relations and disable incremental loading on initial run.
- `CLEANUP_ONLY_STG_PREFIX=1`: Restrict `--cleanup` to tables prefixed with `stg_`.
- `CLEANUP_DRY_RUN=1`: Preview tables to be dropped without deleting.

---

## 🌐 Server Deployment (Linux)

Bootstrap Dimfact on a Linux server automatically using `scripts/package_deploy.sh`:

```bash
chmod +x scripts/package_deploy.sh
bash scripts/package_deploy.sh
```

This script automatically:
1. Creates `.venv` and installs Python dependencies + dbt adapter.
2. Installs npm packages and builds the production UI (`web/dist`).
3. Runs `dbt deps`.
4. Creates runtime folders (`logs`, `models/.runtime`).
5. (Optional) Registers and enables a systemd background service (`stagingdimfact.service`).

#### Useful Deployment Flags:
```bash
DBT_ADAPTER=dbt-mysql bash scripts/package_deploy.sh     # Use MySQL dbt adapter
SETUP_SYSTEMD=0 bash scripts/package_deploy.sh          # Skip systemd service creation
RUN_DBT_DEBUG=1 bash scripts/package_deploy.sh          # Run dbt debug verification at end
SERVICE_NAME=dimfact-web bash scripts/package_deploy.sh  # Customize systemd service name
```

---

## 📁 Repository Structure

```
kimball_dimfact_builder_clean/
├── config/                  # Example configuration files (db_config.example.yml)
├── deploy/                  # Production configuration templates (systemd, override examples)
├── docs/                    # Detailed architectural contracts, APIs, and runbooks
│   ├── API_CONTRACT.md
│   ├── SYSTEM_GUIDE.md
│   ├── UI_SCREENS.md
│   └── data_dictionary.md
├── macros/                  # Custom dbt macros (surrogate keys, SCD2 guards, watermarks)
├── models/                  # dbt SQL models
│   ├── staging/             # Staging views/tables (stg_*.sql)
│   ├── dimensions/          # Dimension tables (dim_*.sql)
│   └── facts/               # Fact tables (fact_*.sql)
├── scripts/                 # Core CLI tools, web backend, & automation scripts
│   ├── dwgen/               # Model generator engine & Jinja templates
│   ├── dimfact_cli.py       # Interactive CLI model generator
│   ├── dimfact_service.py   # Core backend generator service
│   ├── dimfact_web.py       # Flask backend application
│   ├── package_deploy.sh    # Server bootstrap script
│   └── run_pipeline_cli.sh  # Sequential dbt orchestrator
├── web/                     # React + Vite frontend UI source code
├── dbt_project.yml          # dbt project settings & schema variables
├── INSTALL_SERVER.vi.md     # Server installation guide (Vietnamese)
├── RUN_PIPELINE_CLI.md      # Quick CLI runbook
└── RUN_SQL_PIPELINE.vi.md   # SQL pipeline execution runbook (Vietnamese)
```

---

## 📚 Core Runbooks & Documentation

- 📖 **Server Setup**: [`INSTALL_SERVER.vi.md`](./INSTALL_SERVER.vi.md)
- ⚡ **CLI Quick Runbook**: [`RUN_PIPELINE_CLI.md`](./RUN_PIPELINE_CLI.md)
- 🛠️ **SQL Pipeline Operating Runbook**: [`RUN_SQL_PIPELINE.vi.md`](./RUN_SQL_PIPELINE.vi.md)
- 📐 **Architecture & System Design**: [`docs/SYSTEM_GUIDE.md`](./docs/SYSTEM_GUIDE.md)

---

## 🛠️ Troubleshooting

- **`dbt: command not found`**: Ensure you activate the virtual environment (`source .venv/bin/activate`).
- **`Could not find profile named 'dimfact_profile'`**: Ensure your `~/.dbt/profiles.yml` contains `dimfact_profile:` (matching `profile: dimfact_profile` in `dbt_project.yml`).
- **Port 5050 in use**: Terminate any lingering Flask service using `fuser -k 5050/tcp` or change port in `scripts/dimfact_web.py`.
- **Permission errors on Linux**: Run `chmod +x scripts/*.sh` before executing bash scripts.

---

## 📄 License

Internal / Proprietary - Developed for Kimball Data Warehouse Automation.
