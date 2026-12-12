# User Guide — 4-Step Modeling Workflow (`v1.6.0`)

[← Back to README](../README.md) · [⚙️ Setup](SETUP.md) · [🏛 Architecture](ARCHITECTURE.md) · [🔒 Security](SECURITY.md)

Dimfact Studio organizes Kimball Data Warehouse modeling into **4 linear screens** at `http://127.0.0.1:5050`.

---

## Step 1 — Connect & Inspect Sources (`/sources`)

1. Connect to any **PostgreSQL** or **MySQL 8** database (or click **Demo PostgreSQL 15** / **Demo MySQL 8** when using `docker-compose.v2-test.yml`).
2. Select a **Source Schema** (e.g., `raw_shop`, `messy_erp`, or `enterprise_bench`).
3. Click any table to inspect:
   - Column types, detected PKs/FKs, suggested `snake_case` names, and soft-delete candidates (`deleted_at`, `_ab_cdc_deleted_at`).
   - Polymorphic candidates (`entity_type + entity_id` or `class_name + class_pk`) with live distinct values.
   - Sample rows with exact 64-bit `BIGINT` preservation (`9007199254740993` is never rounded by JavaScript) and formatted `JSON/JSONB`.

---

## Step 2 — Design Models (`/models`)

### Tab A — Bulk Staging (`Làm sạch 1-1`)
- Select source tables and configure defaults (`snake_case`, `unique + not_null` PK tests).
- Open **`Nâng cao`** for messy production tables:
  - **Deduplication (`ROW_NUMBER()`):** Keeps the latest row per PK/Composite PK (prioritizing `updated_at`, or 2-column CDC `(_ab_cdc_log_file, _ab_cdc_log_pos)`).
  - **Soft Delete normalization:** Adds boolean `is_deleted` and optionally filters deleted records.
  - **Per-table Overrides (`StagingOverrides`):** Override PKs, composite dedup keys, order column, soft-delete column, or custom `WHERE` per individual table.

### Tab B — Dimension (`Bảng Danh mục`)
- Click **`+ Tạo nhanh dim_date`** for an instant cross-DB calendar dimension (`2023–2026`).
- Select a Staging source, confirm the Business Key (click **`+ Ghép khóa`** right at Step 3 for Composite Business Keys), and pick attributes.
- Open **`Nâng cao`** for:
  - **SCD Type 2 (`dbt snapshot`):** Check **`Lưu lịch sử thay đổi (SCD Type 2)`** and pick `timestamp` (recommended, e.g. `updated_at`) or `check` strategy. Dimfact generates both `snapshots/snap_<entity>.sql` and `dim_<entity>.sql` with `dbt_valid_from`, `dbt_valid_to`, and `is_current` — Fact joins automatically filter current rows to prevent fan-out.
  - **Multi-table / Snowflake 3+ level joins:** Chain `Bảng chính → Bảng phụ #1 (j1) → Bảng phụ #2 (j2)` (e.g., `org_departments → org_branches → org_regions`), or **Self-Joins** (e.g., `employees.manager_id = employees.emp_id` with automatic `j1_` collision aliasing).
  - **`Unknown (-1)` row:** Guarantees zero dropped Fact rows when foreign keys are missing or orphaned.

### Tab C — Fact (`Bảng Giao dịch / Chỉ số`)
- Switch between **`1 nguồn chính`** (Standard / Incremental / Factless) and **`Gộp nhiều nguồn (UNION ALL)`** (visual column-mapping across 2+ heterogeneous Staging tables with automatic `channel` tag column, e.g. `payments_bank` + `payments_ewallet`).
- Select the primary Staging table and verify **Grain** (click **`+ Ghép cột`** directly at Step 3 for Composite Grains like `ma_hop_dong + line_seq` or `balance_date + customer_id`).
- Select **Measures**, or check **Factless Event** (`1 as event_count`) for zero-measure tables like `course_attendance`.
- **Dimension Lookups (Step 5):** Click **`✨ Tự gợi ý nối Dim`** or **`+ Thêm nối`** to edit manually:
  - **Role-Playing Dimensions:** Auto-suggests and allows custom `output_alias` (e.g., `sender_branch_sk`, `receiver_branch_sk` both pointing to `dim_org_branches`).
  - **Polymorphic Joins:** Auto-discovers and supports `constant_col = constant_value` (e.g., `entity_type = 'Branch' / 'Customer' / 'Employee'`).
  - **Orphan Protection:** Wraps SKs in `COALESCE(sk, '-1')`.
- **Incremental & Secondary Joins (`Nâng cao`):** Enable **`Nạp tăng dần an toàn (Incremental)`** using `updated_at` (catching late-arriving events safely), or join enrichment tables (`fx_rates` via 2-column join `currency_code + created_date = rate_date`, or `support_tickets`) and check extra columns (`vnd_rate`, `resolution_hours`) directly on the UI.

### Direct Manual SQL Editor
- Click any saved model in the right-hand list → **`Mã SQL dbt`** → **`✏️ Sửa SQL thủ công`**.
- Every save (`PUT /api/models/<layer>/<name>`) is validated by **SQLGlot** for the active dialect, and automatically prunes stale YAML tests for renamed/removed columns (enabling custom `UNION ALL` models like `fct_payments`).

---

## Step 3 — Run & Verify (`/run`)

1. Click **Chạy toàn bộ Pipeline** (or select individual models).
2. Watch live per-model progress (`pending → running → pass/fail`), duration, row counts, and dbt data test results (`unique`, `not_null`, `unique_combination_of_columns`).
3. Click **Xem dữ liệu** on any built table/view to verify live rows directly from the target warehouse schema.

---

## Step 4 — Interactive Lineage, ERD & Bus Matrix (`/lineage`)

Switch freely between **3 views** parsed directly from SQLGlot AST:

1. **`🎨 Canvas Tương tác (ERD / Star / DAG)`**:
   - Drag any table card freely (saved to `localStorage`), mouse-wheel zoom, pan, double-click to focus, **MiniMap**, and **`⛶ Toàn màn hình`** (`Esc` to exit).
   - **4 auto-layouts** powered by `@dagrejs/dagre` zero-overlap Sugiyama layout + collision resolver: `ERD (Dim ↔ Fact)`, `Star Schema`, `DAG (4 tiers)`, `Grid`, with `Trái → Phải` / `Trên → Dưới` direction and `SmoothStep` / `Bezier` / `Straight` edges.
   - **Hover or click any table** to highlight **Inputs (`⬅ NGUỒN VÀO` in emerald)** vs **Outputs (`ĐẦU RA ➡` in orange)**, animated flow arrows, join key labels, and active columns.
2. **`📊 Ma trận Bus (Kimball)`**: Fact × Dimension intersection matrix highlighting Conformed Dimensions and multi-role links (`×2`).
3. **`📋 Danh sách 4 Tầng`** + **`📋 Mã Mermaid`**: Searchable 4-column summary and 1-click `erDiagram` / `flowchart LR` export.
