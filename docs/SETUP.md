# Setup & Installation Guide (`v1.5.0`)

[← Back to README](../README.md) · [🧭 User Guide](USER_GUIDE.md) · [🏛 Architecture](ARCHITECTURE.md) · [🔒 Security](SECURITY.md)

---

## 1. Prerequisites

| Component | Minimum Version | Purpose |
|---|---|---|
| **Python** | 3.10+ (tested on 3.12) | Flask API, SQLAlchemy, SQLGlot, `dbt-core` + `dbt-postgres` |
| **Node.js** | 20+ (with `npm`) | Build the Vue 3 + TypeScript + `@xyflow/vue` frontend |
| **Docker** *(optional)* | Docker Desktop / Engine | Spin up ready-made PostgreSQL 15 & MySQL 8 test databases |

---

## 2. Local Installation

### Windows (PowerShell)

```powershell
git clone https://github.com/pthanhbinh1654/kimball_dimfact_builder_clean.git
cd kimball_dimfact_builder_clean

# 1. Create & activate Python virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Build Vue 3 frontend
Set-Location web
npm install
npm run build
Set-Location ..

# 3. Launch Studio at http://127.0.0.1:5050
python run_v2.py
```

### macOS / Linux

```bash
git clone https://github.com/pthanhbinh1654/kimball_dimfact_builder_clean.git
cd kimball_dimfact_builder_clean

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cd web && npm install && npm run build && cd ..
python run_v2.py
```

### Optional: Pre-install `dbt_utils` offline cache

Dimfact Studio generates standard `dbt_utils.generate_surrogate_key` and `dbt_utils.unique_combination_of_columns` calls. When running native `dbt build` on PostgreSQL, `dbt deps` downloads `dbt-labs/dbt_utils` automatically if internet is available, or copies from `<repo_root>/dbt_packages/` if pre-installed.

---

## 3. Docker Dual-DB Test Environment

Start both **PostgreSQL 15** (`127.0.0.1:5440`) and **MySQL 8** (`127.0.0.1:3309`) test instances:

```bash
docker compose -f docker-compose.v2-test.yml up -d
```

Seed the included test datasets (clean `raw_shop` is loaded automatically on startup; load `messy_erp` and the 17-table `enterprise_bench` benchmark as needed):

```powershell
# PostgreSQL 15 (port 5440, DB: shop_analytics, user/pass: dimfact_v2 / dimfact_v2_dev)
Get-Content docker/v2_seed_messy_postgres.sql | docker exec -i dimfact_v2_postgres psql -U dimfact_v2 -d shop_analytics
Get-Content docker/bench_seed_postgres.sql    | docker exec -i dimfact_v2_postgres psql -U dimfact_v2 -d shop_analytics

# MySQL 8 (port 3309, user/pass: dimfact_v2 / dimfact_v2_dev)
Get-Content docker/v2_seed_messy_mysql.sql | docker exec -i dimfact_v2_mysql mysql -uroot -pdimfact_v2_root
Get-Content docker/bench_seed_mysql.sql    | docker exec -i dimfact_v2_mysql mysql -uroot -pdimfact_v2_root
```

---

## 4. Environment Variables

Dimfact Studio runs safely with zero `.env` configuration required on `127.0.0.1:5050`. Optional overrides:

| Variable | Default | Description |
|---|---|---|
| `DIMFACT_HOST` | `127.0.0.1` | Bind host (keep `127.0.0.1` for local safety) |
| `DIMFACT_PORT` | `5050` | HTTP port |
| `DIMFACT_DEBUG` | `false` | Keep `false` (`OFF`) outside active debugging |
| `DIMFACT_CORS_ORIGINS` | `http://127.0.0.1:5050,http://localhost:5050,http://127.0.0.1:5173,http://localhost:5173` | Comma-separated allowed CORS origins |

---

## 5. Running the Automated Test Suite

```bash
# Unit, security, SQLGlot & backend <= 350 lines budget checks (no DB required)
pytest tests_v2/test_v2_unit_security.py -v

# Full Dual-DB E2E suite (requires Docker PG15 + MySQL8 running & seeded)
pytest tests_v2 -v
```

---

## 6. Troubleshooting

- **"Vue dist : CHUA BUILD"** — Run `cd web && npm run build`, then restart `python run_v2.py`.
- **Port `5050` already in use on Windows** — Check `Get-NetTCPConnection -LocalPort 5050 -State Listen` and stop any stale Python listener, or launch with `DIMFACT_PORT=5051`.
- **MySQL 8 execution mode** — Dimfact intentionally uses the built-in SQLGlot `DAG Executor` for MySQL 8 because `dbt-mysql` lags behind modern `dbt-core` versions; generated SQL and YAML files remain 100% standard `dbt` format.
