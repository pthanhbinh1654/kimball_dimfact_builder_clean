# Security Model, Precision Guards & Known Limits (`v1.5.0`)

[← Back to README](../README.md) · [⚙️ Setup](SETUP.md) · [🧭 User Guide](USER_GUIDE.md) · [🏛 Architecture](ARCHITECTURE.md)

---

## 1. Localhost-First Security Posture

Dimfact Studio is designed as a **local developer studio**, not a public multi-tenant web service:

- **Default Binding & Debug:** Binds strictly to `127.0.0.1:5050` with Flask `debug=OFF` by default (`backend/app.py`).
- **CORS Allowlist:** `/api/*` accepts only explicit localhost origins (`127.0.0.1` / `localhost` on ports `5050` and `5173`), overridable via `DIMFACT_CORS_ORIGINS`.
- **Identifier & SQL Literal Safety (`backend/security.py`):**
  - All schema, table, model, and column identifiers are validated against a strict identifier regex before interpolation.
  - Polymorphic / constant string filters are escaped via `safe_sql_literal()`.
  - Custom `WHERE` clauses reject statement terminators (`;`) and all generated/edited SQL is parsed by **SQLGlot** before writing to disk.
- **Path Confinement (`safe_resolve_path`):** Every model read/edit/delete and static asset lookup resolves paths strictly inside the workspace `models/` or `web/dist/` root, blocking `../` traversal (`test_api_blocks_path_traversal_and_unknown_api_routes`).
- **No Shell Execution:** `dbt_runner.py` invokes `dbt` using explicit argument lists (`shell=False`, UTF-8 encoding).
- **Credential Redaction:** Saved connection profiles omit raw passwords from API responses and sanitize database exception messages before returning HTTP errors.

---

## 2. Data Precision & Browser Safety

- **`BIGINT > 2^53 - 1` Protection (`backend/adapters/db_inspector.py`):** JavaScript `JSON.parse()` rounds 64-bit integers above `Number.MAX_SAFE_INTEGER` (`9007199254740991`) — e.g., `9007199254740993` silently becomes `9007199254740992`. Dimfact serializes any integer with `abs(val) > 9007199254740991` as an exact string in preview payloads so IDs remain lossless in the browser.
- **`JSON / JSONB` Serialization:** Structured objects/arrays are formatted via strict `json.dumps(..., ensure_ascii=False)` instead of Python `repr()`.

---

## 3. Known Limitations & Planned Roadmap (`v1.6+`)

Verified honestly against the 17-table `enterprise_bench` benchmark (`12/15` patterns handled natively via UI + `1/15` via manual SQL editor):

| Item | Current Status in `v1.5.0` | Planned Target |
|---|---|---|
| **SCD Type 2 History** | Dimensions currently materialize as SCD Type 1 (`table`). | `v1.6` — Native `dbt snapshot` toggle |
| **Incremental Facts (Late-Arriving)** | Facts materialize as full `table` (safe against late rows, heavier on multi-million-row tables). | `v1.6` — Safe `updated_at` watermark incremental mode |
| **Multi-Source `UNION ALL` UI** | Supported via **Direct Manual SQL Editor** (with automatic stale YAML test pruning). | `v1.6` — Visual column-mapping `UNION ALL` builder |
| **SQL Server & DuckDB / CSV-Parquet** | PostgreSQL 15 & MySQL 8 supported. | `v1.7` — `mssql` + local DuckDB file analytics + ZIP export |
| **Authentication / Multi-User** | Localhost single-user only (do **not** expose directly to the public internet without a reverse proxy + auth). | Out of scope for local studio |
