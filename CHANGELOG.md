# Changelog

All notable changes to **Dimfact Studio** are documented in this file.

---

## [v1.5.0] — 2026-12-09

Complete modular rebuild from the legacy V1 monolith into a clean, Dual-DB **Visual dbt Studio** tested against PostgreSQL 15, MySQL 8, and the 17-table `enterprise_bench` real-world schema benchmark.

### Architecture & Core Studio
- Replaced the 9-page legacy UI and 6,100+ line `dimfact_web.py` monolith with a modular Flask backend (every Python file strictly `<= 350` lines) and a unified 4-screen Vue 3 + TypeScript SPA (`Sources → Models → Run → Lineage`).
- Added **Dual-Engine execution**: runs native `dbt build` with live stdout streaming on **PostgreSQL 15** and a built-in SQLGlot/SQLAlchemy **DAG Executor** (materializations + YAML `not_null`/`unique`/`unique_combination_of_columns` tests) on **MySQL 8**.
- Added strict **per-database isolated workspaces** (`workspace/projects/<db_type>__<database>/`) so switching between PostgreSQL and MySQL never cross-contaminates `_sources.yml` or generated models.
- Emits 100% standard `dbt Core` SQL (~25–45 lines per model) with zero proprietary macros.

### Real-World Messy DB Modeling & Manual Overrides
- **Staging:** Automatic `snake_case` normalization, `ROW_NUMBER()` deduplication (including 2-column CDC ordering `(_ab_cdc_log_file, _ab_cdc_log_pos)`), soft-delete detection (`is_deleted`), Vietnamese & composite PK detection (`MaHopDong + line_seq`), and per-table manual overrides (`StagingOverrides`).
- **Dimensions:** Surrogate keys via `dbt_utils.generate_surrogate_key`, Composite Business Keys directly at Step 3, chained 3+ level **Snowflake joins** using positional aliases (`j1`, `j2`...), **self-joins** with auto-aliasing, multi-column composite joins, optional `Unknown (-1)` row, and 1-click cross-DB `dim_date` generator.
- **Facts:** Composite Grain picker directly at Step 3, **Role-Playing Dimension** auto-suggest & custom `output_alias` (`sender_branch_sk` / `receiver_branch_sk`), **Polymorphic** (`entity_type + entity_id`) auto-discovery & singular/plural (`-es`/`-ies`/prefixed `dim_org_*`) matching, **Factless** event tables (`1 as event_count`), secondary Staging joins with selectable columns (`fx_rates`, `support_tickets`), Orphan FK protection (`COALESCE(sk, '-1')`), and duplicate `event_date_column` guard.
- **Direct Manual SQL Editor (`PUT /api/models/<layer>/<name>`):** Validates edits with SQLGlot before saving and automatically prunes stale YAML column/combo tests so manual `UNION ALL` or custom SQL models build cleanly.
- **Precision & Formatting:** Serializes `BIGINT > 2^53-1` (`9007199254740993`) as exact strings to prevent JavaScript IEEE-754 rounding in browser previews, and renders `JSON/JSONB` as valid JSON.

### Interactive Lineage, ERD & Kimball Bus Matrix
- Upgraded `/lineage` to an interactive **`@xyflow/vue` + `@dagrejs/dagre`** studio canvas with:
  - Free drag-and-drop with `localStorage` position persistence and snap-to-grid.
  - **Fullscreen mode** (`Esc` to exit), mouse-wheel zoom, pan, double-click node focus, and color-coded **MiniMap**.
  - **Zero-overlap Sugiyama layout** (`Trái → Phải` / `Trên → Dưới`) + collision resolver across 4 presets (`ERD`, `Star Schema`, `DAG`, `Grid`) and 3 edge styles (`SmoothStep`, `Bezier`, `Straight`).
  - **Dual-color Input/Output flow tracing** on hover/click (Emerald `⬅ NGUỒN VÀO` vs Orange `ĐẦU RA ➡`) with live SQLGlot-parsed join key labels and active column highlights.
- Added **Kimball Bus Matrix** (`Fact × Dimension`), searchable **4-Tier Kanban**, and 1-click **Mermaid** (`erDiagram` / `flowchart LR`) export.

### Verification Summary (`v1.5.0`)
- Automated Dual-DB suite (`pytest tests_v2`): **15/15 PASS** across PostgreSQL 15 & MySQL 8 (unit, security, file-size budget, `raw_shop`, `messy_erp`, `enterprise_bench`).
- Live Chrome E2E on `enterprise_bench` (PostgreSQL 15 + `dbt build`): **31/31 models PASS, 75/75 data tests PASS (`PASS=106, WARN=0, ERROR=0, SKIP=0`)**, **0** console errors, **0** HTTP 4xx/5xx errors.

---

## [v1.0.0] — Legacy Initial Public Release

- Original monolithic Flask + Vue prototype (`dimfact_web.py`, 9 screens, PostgreSQL + Airbyte CDC focus). Preserved permanently on tag `v1.0.0`.
