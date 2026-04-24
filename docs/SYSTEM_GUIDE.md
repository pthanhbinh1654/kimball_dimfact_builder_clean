# Dimfact — Hướng Dẫn Toàn Diện Hệ Thống

> Tài liệu này mô tả đầy đủ tất cả các chức năng, luồng giao diện, API, và cấu hình của hệ thống **Dimfact** — công cụ sinh SQL Data Warehouse tự động theo chuẩn Kimball.

---

## Mục Lục

1. [Tổng Quan Hệ Thống](#1-tổng-quan-hệ-thống)
2. [Kiến Trúc Kỹ Thuật](#2-kiến-trúc-kỹ-thuật)
3. [Cách Khởi Động](#3-cách-khởi-động)
4. [Dashboard (Màn Hình Chính)](#4-dashboard-màn-hình-chính)
5. [Kết Nối Database](#5-kết-nối-database)
6. [Staging Builder](#6-staging-builder)
7. [Dimension Builder](#7-dimension-builder)
8. [Fact Builder](#8-fact-builder)
9. [Pipeline Runner](#9-pipeline-runner)
10. [Thành Phần Dùng Chung (Components)](#10-thành-phần-dùng-chung-components)
11. [API Reference](#11-api-reference)
12. [Cấu Hình Trường Dữ Liệu](#12-cấu-hình-trường-dữ-liệu)
13. [Các Loại SCD — Giải Thích Chi Tiết](#13-các-loại-scd--giải-thích-chi-tiết)
14. [Tính Năng Tự Động Nhận Biết (Auto-Detect)](#14-tính-năng-tự-động-nhận-biết-auto-detect)
15. [Hệ Thống Validation](#15-hệ-thống-validation)
16. [Ví Dụ SQL Được Sinh Ra](#16-ví-dụ-sql-được-sinh-ra)
17. [Luồng Dữ Liệu Toàn Hệ Thống](#17-luồng-dữ-liệu-toàn-hệ-thống)
18. [Cấu Hình File db_config.yml](#18-cấu-hình-file-db_configyml)

---

## 1. Tổng Quan Hệ Thống

Dimfact là một **web application** cho phép kỹ sư dữ liệu (Data Engineer) tạo SQL cho Data Warehouse theo chuẩn **Kimball** thông qua giao diện kéo-chọn, không cần viết SQL thủ công.

### Những Gì Dimfact Làm Được

| Chức Năng | Mô Tả |
|---|---|
| **Staging Builder** | Sinh SQL staging (làm sạch, chuẩn hoá dữ liệu từ nguồn) với hỗ trợ CDC, soft-delete |
| **Dimension Builder** | Sinh SQL dimension với SCD type 0/1/2/3/6; Date Dimension; Junk Dimension |
| **Fact Builder** | Sinh SQL fact table với FK mapping, SCD2 lookup, incremental loading, hash diff |
| **Pipeline Runner** | Chạy lệnh dbt trực tiếp từ UI và xem output thời gian thực |
| **Schema Selector** | Chọn schema/database nguồn và đích sau khi kết nối |
| **Multi-table Support** | Join nhiều bảng nguồn cho staging, dimension, và fact |
| **Generate + Validate** | Kiểm tra cấu hình trước khi sinh SQL, báo lỗi FATAL/ERROR/WARNING/INFO |

### Hỗ Trợ DBMS

- **MySQL** (port mặc định 3306)
- **PostgreSQL** (port mặc định 5432)
- **SQL Server** (port mặc định 1433)

---

## 2. Kiến Trúc Kỹ Thuật

```
Frontend (Vue 3 + TypeScript + Pinia)   Port 5173 (Vite dev)
        │  ↕  REST HTTP/JSON
Backend (Flask Python)                  Port 5050
        │  ↕  DB Driver (PyMySQL / psycopg2 / pyodbc)
Database (MySQL | PostgreSQL | SQL Server)
        │
        └── dbt subprocess execution
            (dbt run / dbt test)
```

### Thư Mục Chính

```
stagingdimfact/
├── web/                        ← Ứng dụng Vue 3
│   └── src/
│       ├── views/              ← 5 màn hình chính
│       │   ├── DashboardView.vue
│       │   ├── StagingView.vue
│       │   ├── DimensionView.vue
│       │   ├── FactView.vue
│       │   └── PipelineView.vue
│       ├── components/
│       │   ├── common/
│       │   │   ├── ColumnPicker.vue
│       │   │   ├── JoinBuilder.vue
│       │   │   └── SchemaSelector.vue
│       │   └── (staging/ dimension/ fact/ pipeline/ layout/)
│       ├── stores/             ← Pinia stores (connection, staging, fact, pipeline)
│       ├── api/                ← API client layer
│       └── types/              ← TypeScript interfaces
│
├── scripts/
│   ├── dimfact_web.py          ← Flask API server (port 5050)
│   ├── dimfact_service.py      ← Background service wrapper
│   └── dwgen/                  ← Python DWGen generator engine
│       ├── models.py           ← Config dataclasses
│       ├── metadata.py         ← DB metadata reader
│       └── generator/          ← SQL generation logic
│
├── config/
│   └── db_config.yml           ← Database connection config
│
├── models/                     ← dbt model output (.sql files)
│   ├── dimensions/
│   └── facts/
│
└── docs/                       ← Tài liệu hệ thống
```

### Stack Kỹ Thuật

| Layer | Công Nghệ |
|---|---|
| Frontend framework | Vue 3 (Composition API, `<script setup>`) |
| State management | Pinia |
| Build tool | Vite |
| HTTP proxy | Vite dev proxy (`/api` → port 5050) |
| Backend | Flask (Python) |
| dbt integration | `subprocess.run()` |
| DB drivers | PyMySQL, psycopg2, pyodbc |
| SQL templating | dbt Jinja2 macros |

---

## 3. Cách Khởi Động

### Cài Đặt Lần Đầu

```bash
# 1. Cài Python dependencies
cd stagingdimfact
python -m venv .venv
source .venv/bin/activate
pip install -r scripts/requirements.txt

# 2. Cài Node dependencies
cd web
npm install
```

### Chạy Development

```bash
# Terminal 1: Flask backend (port 5050)
cd stagingdimfact
source .venv/bin/activate
python scripts/dimfact_web.py

# Terminal 2: Vite dev server (port 5173)
cd stagingdimfact/web
npm run dev
```

Truy cập: `http://localhost:5173`

### Build Production

```bash
cd stagingdimfact/web
npm run build         # Tạo dist/
# Hoặc
npm run preview       # Build + preview
```

---

## 4. Dashboard (Màn Hình Chính)

**File**: `web/src/views/DashboardView.vue`

### Giao Diện

```
┌──────────────────────────────────────────────────────────┐
│  🔗 Kết Nối Database                                     │
│  ┌────────────────────────────────────────────────────┐  │
│  │  [Tab: File Config] [Tab: Manual Input]            │  │
│  │                                                    │  │
│  │  [File Config Tab]                                 │  │
│  │  Chọn file cấu hình: [db_config.yml ▼]            │  │
│  │                       [Kết Nối]                   │  │
│  │                                                    │  │
│  │  [Manual Input Tab]                                │  │
│  │  DBMS: [mysql ▼]  Host: [__] Port: [3306]         │  │
│  │  Database: [__]   User: [__]  Password: [__]      │  │
│  │  Source Schema: [__]  Target Schema: [__]         │  │
│  │                       [Kết Nối]                   │  │
│  └────────────────────────────────────────────────────┘  │
│                                                          │
│  (Sau khi kết nối thành công)                            │
│  ┌────────────────────────────────────────────────────┐  │
│  │  ✅ Đã kết nối: MySQL @ 192.168.1.100/dw_main     │  │
│  │  Schema nguồn: raw_data                            │  │
│  │  Schema đích: dw_main                              │  │
│  └────────────────────────────────────────────────────┘  │
│                                                          │
│  📋 Model Files                                          │
│  ┌────────────────────────────────────────────────────┐  │
│  │  dimensions/dim_customer.sql        [Xem] [Chạy]  │  │
│  │  facts/fact_order.sql               [Xem] [Chạy]  │  │
│  └────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────┘
```

### Chức Năng

1. **Kiểm tra kết nối tự động**: Khi load trang, gọi `GET /connection/status` để biết đã kết nối hay chưa
2. **File config tab**: List các file `.yml` từ `config/` folder qua `GET /config/default`
3. **Manual input tab**: Form nhập thủ công — ẩn/hiện trường schema theo loại DBMS
4. **Model files list**: Hiển thị các file `.sql` đã sinh, có nút Xem và Chạy
5. **Ngắt kết nối**: Nút disconnect reset toàn bộ trạng thái

---

## 5. Kết Nối Database

### API: Kết Nối Qua File Config

```
POST /connect
Body: { "config_file": "config/db_config.yml" }
```

### API: Kết Nối Thủ Công

```
POST /connect
Body: {
  "type": "mysql",           // mysql | postgres | sqlserver
  "host": "192.168.1.100",
  "port": 3306,
  "database": "dw_main",
  "user": "myuser",
  "password": "mypass",
  "source_schema": "raw_data",   // optional
  "schema": "dw_main"            // optional (target schema)
}
```

### Response

```json
{
  "success": true,
  "config": {
    "dbtype": "mysql",
    "host": "192.168.1.100",
    "database": "dw_main",
    "schema": "dw_main",
    "source_schema": "raw_data"
  }
}
```

### Xử Lý Theo Loại DBMS

| DBMS | Trường Database | Schema Fields | Cổng Mặc Định |
|---|---|---|---|
| **MySQL** | Bắt buộc (= schema trong MySQL) | Ẩn, mặc định = database | 3306 |
| **PostgreSQL** | Bắt buộc | `schema` (đích), `source_schema` (nguồn) | 5432 |
| **SQL Server** | Bắt buộc | `schema` (mặc định: dbo), `source_schema` | 1433 |

### Sau Khi Kết Nối

1. Load danh sách schema: `GET /schemas` → `{schemas: ['raw', 'staging', 'dw']}`
2. Điền vào SchemaSelector dropdowns ở các Builder
3. Hiển thị thông tin kết nối trên Dashboard

---

## 6. Staging Builder

**File**: `web/src/views/StagingView.vue`  
**Store**: `web/src/stores/staging.ts`

### Mục Đích

Sinh SQL **staging layer** — tầng đầu tiên trong Data Warehouse:
- Đọc dữ liệu thô từ nguồn
- Làm sạch, chuẩn hoá tên cột
- Xử lý CDC (Change Data Capture) và soft-delete
- Loại bỏ cột hệ thống
- Materialization linh hoạt (view / table / incremental)

### Luồng Giao Diện (Bước Qua Bước)

```
Bước 1: Chọn Bảng Nguồn
├─ SchemaSelector: chọn source schema/database
├─ Dropdown: chọn bảng đầu tiên (GET /tables)
├─ "+ Thêm bảng" button → chọn bảng thứ 2, 3...
├─ Banner đa bảng: "🔗 table1 table2 — cấu hình JOIN ở bước tiếp theo"
└─ Nhãn đánh số: [1] table1  [2] table2

Bước 2: Cấu Hình Model
├─ Tên model (gợi ý: "stg_" + tên bảng)
├─ Materialization: view | table | incremental
├─ dbt mode checkbox: bật dbt Jinja2 syntax
└─ SchemaSelector: chọn target schema

Bước 3: Chọn Cột
├─ ColumnPicker hiển thị cột từ tất cả bảng
│  ├─ Nhóm theo bảng (sticky header: "📋 table1")
│  ├─ Multi-checkbox với type và 🔑 cho PK
│  ├─ Tìm kiếm theo tên
│  └─ Chọn Tất Cả / Bỏ Chọn
├─ Auto-detect: bỏ chọn system columns mặc định
└─ Exclude columns: nhập pattern để loại bỏ

Bước 4: Cột Khoá (Key Columns)
├─ Primary Key columns (GET /tables/{table}/pk)
│  └─ Auto-populated từ DB metadata
├─ Foreign Key columns (GET /tables/{table}/fk)
│  └─ Auto-populated từ DB metadata
└─ Surrogate Key: bật/tắt sinh surrogate key

Bước 5: CDC & Soft Delete
├─ CDC Support checkbox
│  ├─ CDC log column (e.g., _ab_cdc_log_pos)
│  └─ CDC deleted column (e.g., _ab_cdc_deleted_at)
└─ Soft Delete checkbox
   └─ Deleted flag column (e.g., is_deleted)

Bước 6: JOIN (chỉ khi multi-table)
└─ JoinBuilder: cấu hình điều kiện join giữa các bảng
   ├─ Loại: LEFT | INNER | RIGHT | FULL OUTER | CROSS
   ├─ [bảng trái] [cột trái] = [bảng phải] [cột phải]
   └─ "+ Thêm điều kiện" button

Bước 7: Incremental Config (nếu materialization = incremental)
├─ Incremental column (timestamp)
│  └─ Auto-suggest: /loaded_at|updated_at/i
└─ Strategy: append | merge

Generate SQL
├─ POST /staging/preview {config}
├─ Trả về: sql, validation[], blocked
└─ Hiển thị: SQL preview, Copy, Download, Run dbt
   └─ Debug Console tab (xem request/response)
```

### Trường Cấu Hình StagingConfig

| Trường | Kiểu | Bắt Buộc | Mô Tả |
|---|---|---|---|
| `table_name` | string | ✅ | Tên bảng nguồn chính |
| `additional_tables` | string[] | | Bảng bổ sung (multi-table) |
| `join_conditions` | JoinCondition[] | | Điều kiện JOIN |
| `model_name` | string | ✅ | Tên file model dbt (e.g., `stg_orders`) |
| `materialized` | string | ✅ | `view` \| `table` \| `incremental` |
| `dbt_mode` | boolean | | Bật dbt Jinja2 syntax |
| `source_schema` | string | | Schema nguồn |
| `target_schema` | string | | Schema đích |
| `columns` | ColumnInfo[] | ✅ | Danh sách cột được chọn |
| `pk_columns` | string[] | | Cột primary key |
| `fk_columns` | string[] | | Cột foreign key |
| `exclude_columns` | string[] | | Pattern cột bị loại |
| `surrogate_key` | boolean | | Sinh surrogate key |
| `cdc_support` | boolean | | Hỗ trợ CDC |
| `cdc_log_column` | string | | Cột log CDC |
| `cdc_deleted_column` | string | | Cột xoá CDC |
| `soft_delete` | boolean | | Hỗ trợ soft delete |
| `deleted_flag_column` | string | | Cột flag đã xoá |
| `incremental_column` | string | | Cột dùng cho incremental |
| `incremental_strategy` | string | | `append` \| `merge` |

---

## 7. Dimension Builder

**File**: `web/src/views/DimensionView.vue`  
**Store**: `web/src/stores/dimension.ts`

### Ba Loại Dimension

Bước đầu tiên là chọn loại:

| Loại | Mô Tả |
|---|---|
| **Standard Dimension** | Dimension thông thường với SCD types 0/1/2/3/6 |
| **Date Dimension** | Tạo bảng date spine tự động (dim_date) |
| **Junk Dimension** | Kết hợp nhiều cột low-cardinality thành 1 bảng |

---

### 7a. Standard Dimension

#### Luồng Giao Diện

```
Bước 1: Chọn Loại → Standard Dimension

Bước 2: Chọn Bảng Nguồn
├─ SchemaSelector: chọn source schema
├─ Dropdown: chọn bảng (GET /tables)
├─ "+ Thêm bảng" → multi-table với numbered labels
└─ Banner đa bảng nếu > 1 bảng

Bước 3: Thông Tin Model
├─ Tên model (gợi ý: "dim_" + tên bảng)
├─ SCD Type: 0 | 1 | 2 | 3 | 6
├─ Materialization: table | view | incremental
├─ Audit columns checkbox
└─ SchemaSelector: chọn target schema

Bước 4: Khoá (Key Columns)
├─ Natural Key: dropdown cột
│  └─ Auto-populate từ GET /tables/{table}/pk
├─ Hash Columns: ColumnPicker
│  └─ Cột để phát hiện thay đổi (hash_diff)
└─ (SCD2/6) Change Timestamp Column: dropdown
   └─ Auto-detect: /updated_at|modified|created|_at$/i

Bước 5: Chọn Cột Dimension
├─ ColumnPicker cho dimension attributes
│  ├─ Multi-table grouping
│  └─ SCD type dropdown mỗi cột: 0 | 1 | 2 | 3 | 6
├─ SCD0 columns: tag input (cột hằng, không đổi)
├─ SCD1 columns: ColumnPicker (đè phía trên)
├─ SCD2 columns: ColumnPicker (lưu lịch sử đầy đủ)
├─ SCD3 columns: ColumnPicker (lưu current + previous)
└─ SCD6 columns: ColumnPicker (hybrid 1+2+3)

Bước 6: JOIN (multi-table)
└─ JoinBuilder

Bước 7: Soft Delete
├─ Soft Delete checkbox
└─ Deleted column (e.g., is_active, is_deleted)

Generate SQL
├─ POST /dimension/preview
├─ Trả về: sql, column_count, validation[], blocked
└─ SQL preview + Copy + Download + Run dbt + Debug Console
```

#### Trường Cấu Hình DimensionConfig

| Trường | Kiểu | Bắt Buộc | Mô Tả |
|---|---|---|---|
| `table_name` | string | ✅ | Bảng nguồn chính |
| `additional_tables` | string[] | | Bảng bổ sung |
| `join_conditions` | JoinCondition[] | | Điều kiện JOIN |
| `name` | string | ✅ | Tên model (e.g., `dim_customer`) |
| `scd_type` | number | ✅ | `0` \| `1` \| `2` \| `3` \| `6` |
| `materialized` | string | ✅ | `table` \| `view` \| `incremental` |
| `source_schema` | string | | Schema nguồn |
| `target_schema` | string | | Schema đích |
| `natural_key` | string | ✅ | Khoá tự nhiên (business key) |
| `hash_columns` | string[] | | Cột để hash_diff |
| `change_timestamp_column` | string | | Cột timestamp cho SCD2 |
| `dim_attributes` | ColumnInfo[] | ✅ | Các cột thuộc tính |
| `scd0_columns` | string[] | | Cột không thay đổi |
| `scd1_columns` | string[] | | Cột ghi đè |
| `scd2_columns` | string[] | | Cột lưu lịch sử |
| `scd3_columns` | string[] | | Cột lưu current + previous |
| `scd6_columns` | string[] | | Cột hybrid |
| `audit_columns` | boolean | | Thêm created_at, updated_at |
| `soft_delete` | boolean | | Hỗ trợ soft delete |
| `deleted_column` | string | | Cột soft delete |

---

### 7b. Date Dimension

#### Luồng Giao Diện

```
Bước 1: Chọn Loại → Date Dimension

Bước 2: Cấu Hình
├─ Tên model (mặc định: dim_date)
├─ Năm bắt đầu (e.g., 2020)
├─ Năm kết thúc (e.g., 2030)
├─ Locale: Tiếng Việt | English
├─ Materialization: table | view
└─ Audit columns checkbox

Generate SQL
└─ Sinh date spine với các cột:
   ├─ date_key (YYYYMMDD)
   ├─ date (kiểu DATE)
   ├─ day_of_week, month, quarter, year
   ├─ day_name, month_name (có bản địa hoá)
   ├─ is_weekend, is_holiday
   └─ [created_at, updated_at] nếu audit
```

---

### 7c. Junk Dimension

#### Luồng Giao Diện

```
Bước 1: Chọn Loại → Junk Dimension

Bước 2: Cấu Hình Model
├─ Tên model
├─ Materialization
└─ Audit columns checkbox

Bước 3: Chọn Cột Từ Nhiều Bảng
├─ "+ Thêm bảng" button
│  ├─ Dropdown chọn bảng
│  └─ Multi-checkbox chọn cột
└─ Có thể chọn từ nhiều bảng khác nhau

Generate SQL
└─ INSERT INTO dim_junk
   SELECT DISTINCT col1, col2, ...
   FROM table1 CROSS JOIN ...
   (Sinh tất cả tổ hợp unique)
```

---

## 8. Fact Builder

**File**: `web/src/views/FactView.vue`  
**Store**: `web/src/stores/fact.ts`

### Mục Đích

Sinh SQL cho **fact table** — bảng trung tâm của Data Warehouse:
- Ghi nhận sự kiện nghiệp vụ (đơn hàng, giao dịch, điểm danh...)
- Liên kết với nhiều dimension qua FK
- Hỗ trợ late-arriving facts, incremental loading
- Hash diff để phát hiện thay đổi

### Luồng Giao Diện (Bước Qua Bước)

```
Bước 1: Chọn Bảng Nguồn
├─ SchemaSelector + dropdown chọn bảng
├─ "+ Thêm bảng nguồn" → multi-table
└─ Banner đa bảng: "🔗 tab1 tab2 — cấu hình JOIN ở bước tiếp theo"

Bước 2: Thông Tin Model
├─ Tên model (gợi ý: "fact_" + tên bảng)
├─ Loại fact:
│   ├─ transaction (1 dòng = 1 sự kiện nguyên tử)
│   ├─ periodic_snapshot (tổng hợp theo kỳ)
│   └─ accumulating_snapshot (theo dõi nhiều mốc)
├─ Materialization: table | view | incremental
└─ Flags:
   ├─ ☐ Factless (chỉ FK, không có measure)
   ├─ ☐ Late-arriving facts (xử lý khi dimension chưa có)
   ├─ ☐ Hash Diff (phát hiện thay đổi)
   └─ ☐ Incremental (tải gia tăng)

Bước 3: Incremental Config (nếu bật)
├─ Incremental column: dropdown
│   └─ Auto-detect: /loaded_at|updated_at/i
└─ Strategy: append | merge

Bước 4: JOIN (multi-table)
└─ JoinBuilder

Bước 5: Grain Definition (QUAN TRỌNG)
├─ Mô tả grain (text, e.g., "1 dòng mỗi đơn hàng mỗi ngày")
├─ Grain columns (tag input, BẮT BUỘC)
│   └─ "Định danh duy nhất của mỗi dòng fact"
└─ Event date column:
    └─ "Ngày dùng cho SCD2 join và incremental filter"

Bước 6: Measures (trừ khi hash_diff bật)
├─ ColumnPicker cho cột numeric
└─ Additivity cho mỗi measure:
   ├─ Additive (SUM qua tất cả dimension)
   ├─ Semi-additive (chỉ SUM theo time dimension)
   └─ Non-additive (không thể SUM)

Bước 7: Degenerate Dimensions
├─ Tag input cho cột mô tả không phải FK
└─ "Giữ trong fact table mà không tạo FK"

Bước 8: Dimension Mappings
├─ Grid: [cột_fact] → [dim_table].[dim_key] ⇒ [alias] [SCD2?] [xoá]
├─ "+ Thêm mapping" button
└─ Mỗi mapping:
   ├─ fact_column: dropdown (cột nguồn)
   ├─ dim_name: dropdown (từ GET /tables?include_target=1)
   ├─ natural_key: dropdown (từ GET /tables/{dim}/columns)
   ├─ alias: text input (e.g., customer_sk)
   └─ is_scd2: checkbox (dùng date-bounded join)

Generate SQL
├─ POST /fact/preview
├─ Trả về: sql, measure_count, validation[], blocked
└─ SQL preview + Copy + Download + Run dbt + Debug Console
```

### Trường Cấu Hình FactConfig

| Trường | Kiểu | Bắt Buộc | Mô Tả |
|---|---|---|---|
| `table_name` | string | ✅ | Bảng nguồn chính |
| `additional_tables` | string[] | | Bảng bổ sung |
| `join_conditions` | JoinCondition[] | | Điều kiện JOIN |
| `name` | string | ✅ | Tên model (e.g., `fact_order`) |
| `fact_type` | string | ✅ | `transaction` \| `periodic_snapshot` \| `accumulating_snapshot` |
| `materialized` | string | ✅ | `table` \| `view` \| `incremental` |
| `source_schema` | string | | Schema nguồn |
| `target_schema` | string | | Schema đích |
| `grain_description` | string | | Mô tả grain |
| `grain_columns` | string[] | ✅ | Cột định nghĩa grain |
| `event_date_column` | string | | Cột ngày sự kiện |
| `measures` | MeasureInfo[] | | Danh sách measures |
| `degenerate_dims` | string[] | | Cột degenerate dimension |
| `dimension_mappings` | DimMapping[] | | FK mappings tới dimension |
| `factless` | boolean | | Fact table không có measures |
| `late_arriving` | boolean | | Xử lý late-arriving facts |
| `hash_diff` | boolean | | Kích hoạt hash diff |
| `incremental` | boolean | | Incremental loading |
| `incremental_column` | string | | Cột incremental |
| `incremental_strategy` | string | | `append` \| `merge` |

#### DimMapping Structure

| Trường | Mô Tả |
|---|---|
| `fact_column` | Cột trong fact table (khóa tự nhiên từ nguồn) |
| `dim_name` | Tên bảng dimension đích |
| `natural_key` | Cột khóa tự nhiên trong dimension |
| `dim_sk_column` | Cột surrogate key trong dimension (thường `sk_*`) |
| `alias` | Tên cột output trong fact (thường bằng `dim_sk_column`) |
| `is_scd2` | Dùng date-bounded JOIN cho SCD2 |

---

## 9. Pipeline Runner

**File**: `web/src/views/PipelineView.vue`  
**Store**: `web/src/stores/pipeline.ts`

### Mục Đích

Chạy lệnh dbt trực tiếp từ giao diện web và xem kết quả theo thời gian thực.

### Giao Diện

```
┌──────────────────────────────────────────────────────────┐
│  Pipeline Runner                                         │
│                                                          │
│  Preset commands:                                        │
│  [Staging] [Dimension] [Fact] [Tất Cả] [Tests]         │
│                                                          │
│  Hoặc nhập lệnh tuỳ ý:                                  │
│  [dbt run --select staging ________________] [Chạy]     │
│                                                          │
│  ☑ Chạy tests sau khi build                             │
│                                                          │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Console Output                                     │  │
│  │ ⏳ Running: dbt run --select staging               │  │
│  │ 12:34:01  Completed successfully                   │  │
│  │ 12:34:05  2 of 2 START model...  OK                │  │
│  │ 12:34:08  Done. PASS=2 WARN=0 ERROR=0             │  │
│  └────────────────────────────────────────────────────┘  │
│                                                          │
│  ✅ Hoàn thành  Models: 2 passed, 0 failed              │
└──────────────────────────────────────────────────────────┘
```

### Preset Commands

| Nhãn | Lệnh dbt | Mục Đích |
|---|---|---|
| Chạy Staging | `dbt run --select staging` | Build chỉ staging models |
| Chạy Dimension | `dbt run --select dimensions` | Build chỉ dimension models |
| Chạy Fact | `dbt run --select facts` | Build chỉ fact models |
| Chạy Tất Cả | `dbt run` | Build mọi thứ |
| Kiểm tra | `dbt test` | Chạy tất cả dbt tests |

### Luồng Thực Thi

```
1. User chọn preset hoặc nhập lệnh tuỳ ý
2. POST /pipeline/run { command, run_tests }
3. Backend spawn subprocess: subprocess.run(command, shell=True)
4. Frontend poll GET /pipeline/logs/{runId} mỗi 1500ms
5. Cập nhật console output theo thời gian thực
6. Status states: running → (done | error)
```

### API Response (Logs)

```json
{
  "run_id": "uuid-1234",
  "status": "done",
  "stdout": "dbt full output (ANSI stripped)",
  "models_passed": 5,
  "models_failed": 0,
  "started_at": "2024-03-15T10:30:00Z",
  "duration_s": 45
}
```

---

## 10. Thành Phần Dùng Chung (Components)

### 10a. ColumnPicker

**File**: `web/src/components/common/ColumnPicker.vue`

Dùng để **chọn cột từ danh sách** với tính năng:

#### Tính Năng

| Tính Năng | Mô Tả |
|---|---|
| Multi-checkbox | Chọn nhiều cột cùng lúc |
| Tìm kiếm | Filter theo tên cột hoặc tên bảng |
| Multi-table grouping | Khi nhiều bảng: sticky group header |
| Metadata | Hiển thị type và 🔑 cho PK |
| Select All / None | Bulk actions |
| Counter | "X/Y đã chọn" |
| `excludeSelected` prop | Ẩn cột đã chọn ở picker khác |

#### Giao Diện (Multi-table)

```
🔍 [Tìm cột...]                           3/10 đã chọn
[Chọn Tất Cả] [Bỏ Chọn]

📋 raw_orders
  ☑ order_id       (int)   🔑
  ☐ customer_id    (int)
  ☑ amount         (decimal)

📋 raw_customers
  ☐ customer_name  (varchar)
  ☑ email          (varchar)
```

#### Props

| Prop | Kiểu | Mô Tả |
|---|---|---|
| `columns` | `ColumnInfo[]` | Danh sách cột available |
| `modelValue` | `ColumnInfo[]` | Cột đang được chọn (v-model) |
| `excludeSelected` | `ColumnInfo[]` | Ẩn các cột này khỏi picker |
| `label` | string | Nhãn tiêu đề |

---

### 10b. JoinBuilder

**File**: `web/src/components/common/JoinBuilder.vue`

Dùng để **cấu hình điều kiện JOIN** khi multi-table.

#### Giao Diện

```
JOIN Conditions:
┌─────────────────────────────────────────────────────────────┐
│ [LEFT JOIN ▼] [raw_orders ▼] [customer_id ▼]               │
│              = [raw_customers ▼] [customer_id ▼]  [🗑️]     │
├─────────────────────────────────────────────────────────────┤
│ [LEFT JOIN ▼] [raw_orders ▼] [product_id ▼]                │
│              = [raw_products ▼] [product_id ▼]   [🗑️]     │
└─────────────────────────────────────────────────────────────┘
[+ Thêm điều kiện JOIN]
```

#### Loại JOIN

| Loại | SQL | Dùng Khi |
|---|---|---|
| `LEFT JOIN` | `LEFT JOIN ... ON ...` | Giữ tất cả dòng bảng trái (phổ biến nhất) |
| `INNER JOIN` | `INNER JOIN ... ON ...` | Chỉ giữ dòng khớp cả 2 bên |
| `RIGHT JOIN` | `RIGHT JOIN ... ON ...` | Giữ tất cả dòng bảng phải |
| `FULL OUTER JOIN` | `FULL OUTER JOIN ... ON ...` | Giữ tất cả dòng cả 2 bên |
| `CROSS JOIN` | `CROSS JOIN ...` | Tích Cartesian (không có ON) |

#### Tính Năng

- Preload cột khi chọn bảng (gọi `GET /tables/{table}/columns`)
- Column caching: không gọi API lại nếu đã có
- Auto-suggest: bảng đầu tiên là main table; bảng thứ 2 là bảng mới thêm
- Thêm / xoá nhiều điều kiện JOIN

---

### 10c. SchemaSelector

**File**: `web/src/components/common/SchemaSelector.vue`

Dùng để **chọn schema/database nguồn và đích** sau khi kết nối.

#### Hành Vi Theo DBMS

| DBMS | Nhãn Hiển Thị | API Fields |
|---|---|---|
| MySQL | "Database nguồn" / "Database đích" | `source_db`, `target_db` |
| PostgreSQL | "Schema nguồn" / "Schema đích" | `source_schema`, `schema` |
| SQL Server | "Schema nguồn" / "Schema đích" | `source_schema`, `schema` |

#### API Calls

```
GET /schemas → { schemas: ['raw', 'staging', 'dw', ...] }

PATCH /connection/output-config → { schema, source_schema }
```

---

## 11. API Reference

Base URL: `http://localhost:5050` (hoặc qua Vite proxy: `/api`)

### Connection APIs

| Method | Path | Mô Tả |
|---|---|---|
| `GET` | `/connection/status` | Kiểm tra trạng thái kết nối |
| `POST` | `/connect` | Kết nối database (file config hoặc manual) |
| `POST` | `/disconnect` | Ngắt kết nối |
| `GET` | `/schemas` | Lấy danh sách schemas/databases |
| `PATCH` | `/connection/output-config` | Cập nhật schema nguồn/đích |

### Configuration APIs

| Method | Path | Mô Tả |
|---|---|---|
| `GET` | `/config/default` | List các file `.yml` trong config/ |
| `GET` | `/config/{name}` | Đọc một file config |

### Metadata APIs

| Method | Path | Mô Tả |
|---|---|---|
| `GET` | `/tables` | Lấy danh sách tất cả bảng |
| `GET` | `/tables?include_target=1` | Bao gồm cả bảng ở target schema |
| `GET` | `/tables/{table}/columns` | Lấy danh sách cột của bảng |
| `GET` | `/tables/{table}/pk` | Lấy cột primary key |
| `GET` | `/tables/{table}/fk` | Lấy cột foreign key |
| `GET` | `/tables/{table}/system-columns` | Lấy cột system (tự động ẩn) |

### Generation APIs

| Method | Path | Mô Tả |
|---|---|---|
| `POST` | `/staging/preview` | Sinh SQL staging và validate |
| `POST` | `/dimension/preview` | Sinh SQL dimension và validate |
| `POST` | `/fact/preview` | Sinh SQL fact và validate |

### dbt APIs

| Method | Path | Mô Tả |
|---|---|---|
| `POST` | `/dbt/write-and-run` | Ghi model + chạy `dbt run --models <name>` |
| `GET` | `/dbt/models` | Lấy danh sách model files đã sinh |

### Pipeline APIs

| Method | Path | Mô Tả |
|---|---|---|
| `POST` | `/pipeline/run` | Bắt đầu chạy lệnh dbt |
| `GET` | `/pipeline/logs/{runId}` | Poll kết quả chạy |

### Dashboard APIs

| Method | Path | Mô Tả |
|---|---|---|
| `GET` | `/dashboard/summary` | Tóm tắt trạng thái hệ thống |

### Chi Tiết Một Số API Quan Trọng

#### `POST /staging/preview`

**Request Body**: `StagingConfig` object (xem mục 12)

**Response**:
```json
{
  "sql": "{{ config(materialized='view') }}\nSELECT ...",
  "validation": [
    {
      "severity": "WARNING",
      "rule": "no_pk_defined",
      "message": "Không có primary key, sẽ không thể tạo unique key",
      "suggestion": "Thêm ít nhất 1 cột PK"
    }
  ],
  "blocked": false
}
```

#### `POST /fact/preview`

**Request Body**: `FactConfig` object

**Response**:
```json
{
  "sql": "{{ config(materialized='table') }}\n...",
  "measure_count": 3,
  "validation": [],
  "blocked": false
}
```

#### `POST /pipeline/run`

**Request Body**:
```json
{
  "command": "dbt run --select staging",
  "run_tests": false
}
```

**Response**:
```json
{
  "run_id": "550e8400-e29b-41d4-a716",
  "status": "running"
}
```

---

## 12. Cấu Hình Trường Dữ Liệu

### JoinCondition Structure

| Trường | Kiểu | Mô Tả |
|---|---|---|
| `join_type` | string | `LEFT` \| `INNER` \| `RIGHT` \| `FULL OUTER` \| `CROSS` |
| `left_table` | string | Bảng bên trái |
| `left_column` | string | Cột bên trái |
| `right_table` | string | Bảng bên phải |
| `right_column` | string | Cột bên phải |

### ColumnInfo Structure

| Trường | Kiểu | Mô Tả |
|---|---|---|
| `name` | string | Tên cột |
| `type` | string | Kiểu dữ liệu (varchar, int, ...) |
| `is_primary` | boolean | Có phải PK không |
| `table` | string | Thuộc bảng nào (multi-table) |

### MeasureInfo Structure

| Trường | Kiểu | Mô Tả |
|---|---|---|
| `column` | string | Tên cột measure |
| `additivity` | string | `additive` \| `semi_additive` \| `non_additive` |

---

## 13. Các Loại SCD — Giải Thích Chi Tiết

### SCD Type 0: Hằng (Constant)

**Khi Dùng**: Cột không bao giờ thay đổi (e.g., ngày tuyển dụng, ngày tạo sản phẩm)

**Hành Vi**: Không bao giờ cập nhật, chỉ INSERT lần đầu

```sql
-- Cột SCD0 không xuất hiện trong mệnh đề SET của UPDATE
CREATE TABLE dim_employee (
  hire_date DATE,       -- SCD0: cố định
  employee_name VARCHAR -- SCD1: có thể thay đổi
);
```

---

### SCD Type 1: Ghi Đè (Overwrite)

**Khi Dùng**: Cột luôn phản ánh trạng thái hiện tại (e.g., địa chỉ, tên)

**Hành Vi**: Ghi đè trực tiếp, không giữ lịch sử

```sql
UPDATE dim_employee
SET employee_name = 'John Doe', address = '123 Main St'
WHERE employee_id = 100;
```

---

### SCD Type 2: Lịch Sử Đầy Đủ (Full History)

**Khi Dùng**: Cần theo dõi toàn bộ lịch sử thay đổi (e.g., VIP status, lương)

**Hành Vi**: INSERT thêm dòng mới, đóng dòng cũ bằng `expiry_date`

```sql
-- Cấu trúc bảng
CREATE TABLE dim_customer (
  customer_sk   INT PRIMARY KEY,   -- Surrogate key (nhiều dòng per natural key)
  customer_id   INT,               -- Natural key (business key)
  customer_name VARCHAR,
  vip_status    VARCHAR,
  effective_date DATE,             -- Khi version này bắt đầu
  expiry_date    DATE              -- Khi version này hết hạn ('9999-12-31' = còn hiệu lực)
);

-- Khi có thay đổi: INSERT dòng mới + UPDATE expiry dòng cũ
INSERT INTO dim_customer
VALUES (2, 100, 'John', 'Platinum', '2022-06-01', '9999-12-31');

UPDATE dim_customer
SET expiry_date = '2022-05-31'
WHERE customer_id = 100 AND expiry_date = '9999-12-31';

-- JOIN trong Fact (date-bounded):
SELECT f.*, c.customer_sk
FROM fact_order f
LEFT JOIN dim_customer c ON
  f.customer_id = c.customer_id
  AND f.order_date >= c.effective_date
  AND f.order_date < c.expiry_date;
```

---

### SCD Type 3: Giá Trị Hiện Tại + Trước (Current + Previous)

**Khi Dùng**: Chỉ cần biết giá trị hiện tại VÀ giá trị trước một lẫn thay đổi gần đây nhất

```sql
CREATE TABLE dim_employee (
  employee_sk            INT PRIMARY KEY,
  employee_id            INT,
  salary                 DECIMAL,           -- Hiện tại
  previous_salary        DECIMAL,           -- Trước khi thay đổi
  salary_effective_date  DATE
);

-- Khi lương thay đổi 50000 → 55000:
UPDATE dim_employee
SET
  previous_salary = salary,
  salary = 55000,
  salary_effective_date = CURRENT_DATE
WHERE employee_id = 100;
```

---

### SCD Type 6: Hybrid (1 + 2 + 3)

**Khi Dùng**: Cần đầy đủ nhất — lưu lịch sử, ghi đè, VÀ giữ giá trị trước

```sql
CREATE TABLE dim_product (
  product_sk     INT PRIMARY KEY,    -- Surrogate (multi per natural key)
  product_id     INT,                -- Natural key
  current_price  DECIMAL,            -- Luôn là giá hiện tại (SCD1 overwrite)
  previous_price DECIMAL,            -- Giá trước khi thay đổi (SCD3)
  effective_date DATE,               -- Khi version này bắt đầu (SCD2)
  expiry_date    DATE                -- Khi version này hết hạn (SCD2)
);
```

---

## 14. Tính Năng Tự Động Nhận Biết (Auto-Detect)

### Trong Staging Builder

| Auto-Detect | Nguồn | Pattern |
|---|---|---|
| PK Columns | `GET /tables/{table}/pk` | DB metadata |
| FK Columns | `GET /tables/{table}/fk` | DB metadata |
| System Columns | `GET /tables/{table}/system-columns` | DB metadata |
| Bỏ chọn system columns | — | Tự động deselect |

### Trong Dimension Builder

| Auto-Detect | Nguồn | Pattern |
|---|---|---|
| Tên model | Tên bảng | `"dim_" + table_name` |
| Natural Key | `GET /tables/{table}/pk` | Kết quả đầu tiên |
| Change Timestamp Column | Tên/kiểu cột | Tên: `/updated\|modified\|created\|changed\|_at$\|_dt$\|_date$\|_time$/i` hoặc Kiểu: `/date\|time\|stamp/i` |

### Trong Fact Builder

| Auto-Detect | Nguồn | Pattern |
|---|---|---|
| Tên model | Tên bảng | `"fact_" + table_name` |
| Event Date Column | Tên/kiểu cột | Giống Dimension |
| Incremental Column | Tên cột (theo thứ tự ưu tiên) | 1. `/loaded_at\|_loaded_at/i` (Fivetran standard) → 2. `/updated_at\|modified_at/i` → 3. Cột date/timestamp bất kỳ |

---

## 15. Hệ Thống Validation

Mọi endpoint sinh SQL đều trả về mảng `validation[]` và cờ `blocked`.

### Cấu Trúc Validation Item

```json
{
  "severity": "FATAL",
  "rule": "natural_key_required",
  "message": "Natural key phải được chọn cho SCD2 dimension",
  "suggestion": "Chọn cột có ý nghĩa nghiệp vụ ổn định (e.g., customer_id)"
}
```

### Severity Levels

| Severity | Ý Nghĩa | `blocked` |
|---|---|---|
| `FATAL` | Lỗi nghiêm trọng, không thể sinh SQL | ✅ true |
| `ERROR` | Lỗi cần sửa, không thể sinh SQL | ✅ true |
| `WARNING` | SQL được sinh nhưng cần chú ý | ❌ false |
| `INFO` | Gợi ý thông tin | ❌ false |

### Quy Tắc Validation Phổ Biến

| Rule | Severity | Trường Hợp |
|---|---|---|
| `natural_key_required` | FATAL | SCD2/6 mà không chọn natural key |
| `grain_columns_required` | FATAL | Fact table không có grain columns |
| `no_measures` | WARNING | Fact (không phải factless) mà không có measures |
| `scd2_without_hash_columns` | WARNING | SCD2 nhưng không có hash_columns |
| `no_pk_defined` | WARNING | Staging không có PK |
| `incremental_column_required` | ERROR | Incremental không có cột timestamp |

---

## 16. Ví Dụ SQL Được Sinh Ra

### Staging SQL (CDC + Soft Delete)

```sql
{{ config(materialized='view') }}

SELECT
  order_id,
  customer_id,
  amount,
  CASE WHEN _ab_cdc_deleted_at IS NOT NULL THEN 1 ELSE 0 END AS is_deleted,
  _loaded_at,
  {{ dbt_utils.generate_surrogate_key(['order_id', '_ab_cdc_log_pos']) }} AS change_hash
FROM {{ source('raw_db', 'raw_sales') }}
ORDER BY _ab_cdc_log_pos DESC
```

### Staging SQL (Latest Dedup)

```sql
{{ config(materialized='view') }}

SELECT * FROM (
  SELECT
    order_id,
    customer_id,
    amount,
    is_deleted,
    _loaded_at,
    ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY _ab_cdc_log_pos DESC) AS rn
  FROM {{ ref('stg_raw_sales') }}
) WHERE rn = 1
```

### Dimension SQL (SCD2)

```sql
{{ config(
  materialized='incremental',
  unique_key=['customer_sk'],
  incremental_strategy='merge'
) }}

WITH source_data AS (
  SELECT
    customer_id,
    customer_name,
    customer_email,
    updated_at,
    {{ dbt_utils.generate_surrogate_key(['customer_id', 'updated_at']) }} AS customer_sk,
    {{ dbt_utils.surrogate_key(['customer_name', 'customer_email']) }} AS hash_diff
  FROM {{ ref('stg_customer') }}
)

SELECT
  s.customer_sk,
  s.customer_id,
  s.customer_name,
  s.customer_email,
  s.updated_at AS effective_date,
  CAST('9999-12-31' AS DATE) AS expiry_date,
  CURRENT_TIMESTAMP AS created_at
FROM source_data s
```

### Fact SQL (Transaction + SCD2 Lookup)

```sql
{{ config(materialized='table') }}

WITH source_fact AS (
  SELECT
    order_id,
    customer_id,
    product_id,
    quantity,
    price,
    order_date,
    _loaded_at
  FROM {{ ref('stg_order') }}
),

dim_lookups AS (
  SELECT
    s.order_id,
    COALESCE(c.customer_sk, -1) AS customer_sk,
    COALESCE(p.product_sk, -1) AS product_sk
  FROM source_fact s
  LEFT JOIN {{ ref('dim_customer') }} c ON
    s.customer_id = c.customer_id
    AND s.order_date >= c.effective_date
    AND s.order_date < COALESCE(c.expiry_date, '9999-12-31')
  LEFT JOIN {{ ref('dim_product') }} p ON
    s.product_id = p.product_id
    AND p.expiry_date IS NULL
)

SELECT
  {{ dbt_utils.generate_surrogate_key(['order_id']) }} AS fact_order_sk,
  d.order_id,
  d.customer_sk,
  d.product_sk,
  s.quantity,
  s.price,
  s.quantity * s.price AS total_amount,
  s.order_date,
  s._loaded_at
FROM dim_lookups d
JOIN source_fact s ON d.order_id = s.order_id
```

---

## 17. Luồng Dữ Liệu Toàn Hệ Thống

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          DIMFACT SYSTEM                                  │
└─────────────────────────────────────────────────────────────────────────┘

SOURCES                     STAGING                    DW LAYER
──────────────              ───────────────────        ──────────────────
MySQL / PG /    →   stg_customers.sql    →    dim_customer.sql
SQL Server          stg_orders.sql       →    dim_product.sql
(raw tables)        stg_products.sql     →    fact_order.sql
                                         →    dim_date.sql (auto)

GIAO DIỆN:

1. Dashboard: Kiểm tra / tạo kết nối DB
          ↓
2. Staging Builder: Cấu hình → Generate → Preview → Run dbt
          ↓
3. Dimension Builder: Cấu hình SCD → Generate → Preview → Run dbt
          ↓
4. Fact Builder: Map FK → Generate → Preview → Run dbt
          ↑
5. Pipeline Runner: Chạy dbt run / dbt test, xem log

CHI TIẾT LUỒNG GENERATE:

User configures builder
        ↓
Click "Generate SQL"
        ↓
POST /staging|dimension|fact/preview {config}
        ↓
Backend: DWGen Python engine
  ├─ Validate config
  ├─ Resolve schemas (MySQL: DB; PG/MSSQL: schema)
  ├─ Build SQL from templates
  └─ Return sql + validation[]
        ↓
Frontend: Hiện SQL preview
        ↓
User click "Run dbt"
        ↓
POST /dbt/write-and-run {model_name, sql}
  ├─ Backend viết file vào models/dimensions/ hoặc models/facts/
  ├─ Sinh tạm profiles.yml
  └─ subprocess.run("dbt run --models {name}")
        ↓
Frontend poll GET /pipeline/logs/{runId}
        ↓
Cập nhật console output theo thời gian thực
```

---

## 18. Cấu Hình File db_config.yml

File cấu hình đặt tại `config/db_config.yml` (xem mẫu tại `config/db_config.example.yml`).

### MySQL

```yaml
db:
  type: mysql
  host: 192.168.1.100
  port: 3306
  user: myuser
  password: mypass
  database: dw_main        # Database đích (= schema trong MySQL)
  source_schema: raw_data  # Database nguồn
```

### PostgreSQL

```yaml
db:
  type: postgres
  host: 192.168.1.100
  port: 5432
  user: myuser
  password: mypass
  database: data_warehouse  # Tên database
  schema: dw                # Schema đích (output)
  source_schema: raw        # Schema nguồn (input)
```

### SQL Server

```yaml
db:
  type: sqlserver
  host: 192.168.1.100
  port: 1433
  user: sa
  password: mypass
  database: DataWarehouse
  schema: dbo              # Schema đích (mặc định: dbo)
  source_schema: raw       # Schema nguồn
```

### Phân Biệt Schema Theo DBMS

| DBMS | database field | schema field | Ghi Chú |
|---|---|---|---|
| **MySQL** | = database + schema (là một) | N/A (dùng database) | MySQL không phân biệt DB và schema |
| **PostgreSQL** | Tên database riêng | Schema bên trong database | Nhiều schema trong 1 database |
| **SQL Server** | Tên database riêng | Schema (e.g., `dbo`) | Nhiều schema trong 1 database |

---

*Tài liệu được tạo tự động từ phân tích mã nguồn hệ thống Dimfact.*  
*Cập nhật lần cuối: dựa trên multi-table support, SchemaSelector, JoinBuilder, ColumnPicker đa bảng.*
