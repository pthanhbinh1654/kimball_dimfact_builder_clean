# Dimfact V2.0 — Open-Source Visual dbt Studio

A clean, modular visual builder that turns standard relational databases (**PostgreSQL**, **MySQL**) into industry-standard **dbt** projects (`Staging → Dimension → Fact`) in 4 unified steps — no proprietary macros, no CDC lock-in.

## 4 Unified Steps
1. **Sources (`/sources`):** Connect via SQLAlchemy, inspect schemas/PKs/FKs, preview live rows (or 1-click demo DBs).
2. **Models (`/models`):** Bulk-generate 1-to-1 Staging views (`snake_case` + `unique`/`not_null` tests), build Dimensions (+ 1-click `dim_date`), and assemble Transaction Facts with auto-suggested Dimension joins. Every model is validated with **SQLGlot**.
3. **Run & Check (`/run`):** 1-click build (`dbt build` for PostgreSQL, built-in SQLGlot/SQLAlchemy DAG executor for MySQL), pass/fail per model & test, live output row preview.
4. **Lineage (`/lineage`):** Interactive 4-column AST lineage graph powered by **SQLGlot**.

## Quick Start
```bash
# 1. Start sample PostgreSQL 15 (5440) + MySQL 8 (3309) databases
docker compose -f docker-compose.v2-test.yml up -d

# 2. Install Python dependencies & build Vue 3 UI
pip install -r requirements.txt
cd web && npm install && npm run build && cd ..

# 3. Launch Dimfact V2 (127.0.0.1:5050, debug=OFF)
python run_v2.py
```

## Testing (Gate 1 & Gate 2)
```bash
pytest tests_v2 -v
```

## License
MIT — see [LICENSE](LICENSE).
