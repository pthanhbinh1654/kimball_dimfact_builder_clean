# Dimfact

Build and run Data Warehouse models (staging -> dimension -> fact) from Airbyte CDC raw tables, with both UI and CLI.

## Official support

- Airbyte CDC sources from DBMS
- PostgreSQL warehouse (`dbt-postgres`)

## Who is this for?

- Data engineers who need fast model generation from raw CDC tables
- Teams that want both:
  - UI for interactive model setup
  - CLI/dbt for repeatable pipeline runs

## 5-minute quick start

```bash
cd /home/ubuntu/stagingdimfact
python3 -m venv .venv
source .venv/bin/activate

pip install --upgrade pip
pip install -r scripts/requirements.txt dbt-postgres
dbt deps

cd web && npm install && npm run build && cd ..
```

Create `~/.dbt/profiles.yml` (profile name must be `dimfact_profile`), then run:

```bash
source .venv/bin/activate
bash scripts/run_pipeline_cli.sh all
```

## Required configuration

- `~/.dbt/profiles.yml`: DB connection for dbt
- `dbt_project.yml`: schema variables
  - `raw_schema`
  - `staging_schema`
  - `dim_schema`
  - `fact_schema`
  - `metadata_schema`

## Core docs

- Server bootstrap (2 methods): `INSTALL_SERVER.vi.md`
- SQL pipeline runbook: `RUN_SQL_PIPELINE.vi.md`
- Public GitHub security checklist: `SECURITY_PUBLIC_GITHUB.vi.md`
- Public content checklist before push: `GITHUB_PUBLIC_CONTENT.vi.md`

## Typical workflow

1. Install project on server
2. Configure dbt profile + schemas
3. Build UI
4. Run pipeline:
   - `bash scripts/run_pipeline_cli.sh all` (recommended)
   - or `dbt run --select ...` for targeted runs

## Troubleshooting

- `dbt: command not found`: activate venv first (`source .venv/bin/activate`)
- `Could not find profile named ...`: check `profile:` in `dbt_project.yml` vs `~/.dbt/profiles.yml`
- Pipeline runs wrong schema: verify `vars` in `dbt_project.yml` and `DBT_VARS_JSON`

