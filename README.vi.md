# Dimfact 🧱📊

> **Tự Động Hóa Xây Dựng & Vận Hành Kho Dữ Liệu Kimball (v1.0.0)** – Động Cơ Sinh Code & Điều Phối Pipeline ETL/ELT Từ CDC Sang Mô Hình Hình Sao Star Schema

[🇬🇧 English Version](README.md) | [🇻🇳 Tiếng Việt](README.vi.md)

[![dbt](https://img.shields.io/badge/dbt-core-orange?logo=dbt)](https://www.getdbt.com/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python)](https://www.python.org/)
[![Vue](https://img.shields.io/badge/Vue-3.5-42b883?logo=vuedotjs)](https://vuejs.org/)
[![Flask](https://img.shields.io/badge/Flask-3.0%2B-green?logo=flask)](https://flask.palletsprojects.com/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

---

## 📌 Giới Thiệu Overview

**Dimfact** (`kimball_dimfact_builder_clean`) là hệ thống tự động hóa xây dựng Kho dữ liệu (Data Warehouse) chuẩn mô hình Kimball và điều phối pipeline ETL/ELT. Công cụ chuyển đổi dữ liệu thô Change Data Capture (CDC) từ các nguồn dữ liệu (Airbyte, Fivetran, hoặc CDC trực tiếp từ CSDL) sang mô hình hình sao **Staging -> Dimension -> Fact** thông qua giao diện **Web Dashboard UI** và công cụ **dbt CLI Orchestrator**.

### ❓ Dimfact Giải Quyết Vấn Đề Gì?
Khi nạp dữ liệu CDC vào PostgreSQL hoặc MySQL, các bảng thô chưa được chuẩn hóa, chứa nhiều thông tin nhiễu của hệ thống (`_airbyte_*`, `_cdc_*`) và rất khó truy vấn báo cáo trực tiếp. Kỹ sư dữ liệu (Data Engineer) thường mất nhiều tuần để viết code SQL lặp đi lặp lại cho:
- Làm sạch dữ liệu thô JSON và tạo các view staging (`stg_*`).
- Sinh khóa thay thế (surrogate key) và theo dõi biến động dữ liệu theo thời gian (SCD Type 1 & Type 2).
- Quản lý các bản ghi Fact mồ côi (orphan facts), xóa mềm (soft delete) và nạp tăng tiến watermark (`dim_*` & `fact_*`).
- Viết script điều phối, cơ chế khóa tiến trình (lock file) và dọn dẹp bảng tạm.

**Dimfact tự động hóa toàn bộ quy trình này chỉ trong vài phút** thông qua giao diện Web trực quan hoặc công cụ CLI.

---

## 🏗️ Kiến Trúc Hệ Thống System Architecture

```mermaid
flowchart TD
    A["Bảng Raw CDC<br/>(Airbyte / Fivetran / DBMS)"] -->|Đọc Cấu Trúc CSDL| B["Động Cơ Sinh Code Dimfact<br/>(Web UI / CLI / dwgen)"]
    B -->|Sinh Model dbt| C["Model dbt<br/>(models/staging, dimensions, facts)"]
    
    subgraph Pipeline ["Execution Pipeline (scripts/run_pipeline_cli.sh)"]
        D["Giai Đoạn Staging<br/>stg_*.sql"] -->|staging_schema| E["Giai Đoạn Dimension<br/>dim_*.sql / SCD2"]
        E -->|dim_schema| F["Giai Đoạn Fact<br/>fact_*.sql"]
        F -->|fact_schema| G["Tùy Chọn Dọn Dẹp<br/>--cleanup base tables"]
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

## 🌟 Tính Năng Nổi Bật Key Capabilities

- 🎨 **Thiết Kế Kho Dữ Liệu Trực Quan (Web Dashboard UI)**: Duyệt danh sách bảng thô, chọn PK/FK/Attribute/Measure, chọn SCD Type 1 hoặc Type 2, và sinh dbt model tự động chỉ với 1 cú click.
- ⚡ **Động Cơ Sinh Code DW Tự Động (`dwgen`)**: Động cơ Python tự động sinh các dbt model SQL chuẩn sản xuất:
  - **Staging (`stg_*.sql`)**: Trích xuất cột dữ liệu và làm sạch metadata CDC.
  - **Dimensions (`dim_*.sql`)**: Quản lý natural key, surrogate key và theo dõi biến động dữ liệu SCD Type 1 hoặc SCD Type 2 (`valid_from`, `valid_to`, `is_current`).
  - **Facts (`fact_*.sql`)**: Ánh xạ khóa ngoại sang surrogate key của Dimension, hỗ trợ degenerate dimensions và tính toán chỉ số tích hợp.
- 🛡️ **Thư Viện Macro Kimball Chuyên Dụng**:
  - `safe_surrogate_key.sql` & `normalized_hash_diff.sql`: Hash dữ liệu nhất quán giữa các CSDL.
  - `insert_unknown_member.sql`: Tự động tạo bản ghi Unknown Member cho các bản ghi Fact mồ côi.
  - `full_refresh_scd2_guard.sql`: Bảo vệ dữ liệu lịch sử SCD2 khi chạy `full-refresh` dbt.
  - `soft_delete_columns.sql`: Xử lý tự động các bản ghi bị xóa mềm.
  - `fact_reprocess_queue.sql`: Hàng chờ tự động tính toán lại Fact khi dữ liệu Dimension đến muộn.
- 🚀 **Điều Phối Pipeline Tự Động (`run_pipeline_cli.sh`)**: Đảm bảo thứ tự chạy chuẩn (`staging` → `dim` → `fact`), chống chạy trùng tiến trình (lock file `/tmp/stagingdimfact_pipeline.lock`), giới hạn thời gian (timeout), tự động bootstrap SCD2 và dọn dẹp bảng staging tạm (`--cleanup`).
- 🛠️ **Cài Đặt Server 1-Dòng-Lệnh (`package_deploy.sh`)**: Script bootstrap tự động cho Linux server giúp cài venv Python, npm UI, dbt packages và tạo dịch vụ chạy ngầm `systemd`.

---

## 📊 Cơ Sở Dữ Liệu Hỗ Trợ

- **Data Warehouse đích**: PostgreSQL (`dbt-postgres`), MySQL (`dbt-mysql`).
- **Nguồn đọc Metadata**: PostgreSQL, MySQL, SQL Server, Snowflake, BigQuery.

---

## 📂 Cấu Trúc Thư Mục Project Structure

```
kimball_dimfact_builder_clean/
├── config/                  # Mẫu file cấu hình (db_config.example.yml)
├── deploy/                  # Template cấu hình deploy (systemd service)
├── docs/                    # Tài liệu kỹ thuật, API và quy ước thiết kế
│   ├── API_CONTRACT.md
│   ├── SYSTEM_GUIDE.md
│   ├── UI_SCREENS.md
│   └── data_dictionary.md
├── macros/                  # Macro dbt tùy chỉnh (Surrogate key, SCD2 guard, watermark)
├── models/                  # SQL model dbt
│   ├── staging/             # Model staging (stg_*.sql)
│   ├── dimensions/          # Model dimension (dim_*.sql)
│   └── facts/               # Model fact (fact_*.sql)
├── scripts/                 # Core CLI, Web backend & script điều phối
│   ├── dwgen/               # Động cơ sinh code & template Jinja
│   ├── dimfact_cli.py       # CLI sinh model tương tác
│   ├── dimfact_service.py   # Service backend generator
│   ├── dimfact_web.py       # Flask backend web application
│   ├── package_deploy.sh    # Script bootstrap triển khai server
│   └── run_pipeline_cli.sh  # Script điều phối pipeline dbt
├── web/                     # Mã nguồn giao diện Frontend Vue 3 + TypeScript + Pinia + Vite
├── tests/                   # Bộ kiểm thử unit, bảo mật, template Kimball & hồi quy ELT
├── docker-compose.test-db.yml # PostgreSQL 15 test độc lập có sẵn dữ liệu CDC (127.0.0.1:5439)
├── dbt_project.yml          # Cấu hình dự án dbt & biến schema
├── requirements.txt         # Thư viện Python + dbt-postgres gốc
├── LICENSE                  # Giấy phép MIT
├── INSTALL_SERVER.vi.md     # Hướng dẫn cài đặt server chi tiết
├── RUN_PIPELINE_CLI.md      # Runbook sử dụng CLI nhanh
└── RUN_SQL_PIPELINE.vi.md   # Runbook vận hành pipeline SQL
```

---

## ⚙️ Hướng Dẫn Cấu Hình Configuration

### 1. Cấu Hình Profile dbt (`~/.dbt/profiles.yml`)

Tạo hoặc cập nhật file `~/.dbt/profiles.yml`. **Lưu ý quan trọng**: Tên profile **BẮT BUỘC** phải là `dimfact_profile` để khớp chính xác với khai báo `profile: dimfact_profile` trong `dbt_project.yml`.

#### Ví dụ PostgreSQL:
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

#### Ví dụ MySQL:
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

### 2. Cấu Hình Schema Pipeline (`dbt_project.yml`)

Khai báo các schema trong `dbt_project.yml` tại mục `vars`:

```yaml
vars:
  raw_schema: raw_data        # Schema chứa dữ liệu thô CDC
  staging_schema: staging     # Schema chứa các bảng/view stg_*
  dim_schema: dimensions      # Schema chứa các bảng dim_*
  fact_schema: facts           # Schema chứa các bảng fact_*
  metadata_schema: pipeline_state # Schema lưu trạng thái watermark
```

Kiểm tra kết nối dbt:
```bash
source .venv/bin/activate
dbt debug
```

---

## 🖥️ Giao Diện Quản Trị Web UI Dashboard

| Tab / View | Chức Năng Chính |
|---|---|
| **📊 Dashboard** | Xác thực kết nối PostgreSQL 2 bước, trạng thái kết nối và hướng dẫn thiết lập. |
| **📥 Staging Builder** | Phân tích bảng CDC thô, cấu hình grain/dedup/soft-delete và sinh `stg_*.sql`. |
| **🧊 Dimension** | Cấu hình khóa tự nhiên, surrogate key (`hash`/`sequence`/`uuid`), join đa bảng và SCD Type 0/1/2/3/6 (`dim_*.sql`). |
| **📐 Fact Table** | Ánh xạ khóa ngoại sang Dimension (kèm Unknown Member `-1`), degenerate dim và measure (`fact_*.sql`). |
| **🗂️ Model Files** | Duyệt, xem nội dung và xóa an toàn các file SQL model trong `models/`. |
| **🧪 Chạy dbt SQL** | Thực thi từng model dbt (`staging`, `dim`, `fact`) trực tiếp từ giao diện kèm log. |
| **🔀 Pipeline & Lineage** | Biểu đồ Lineage DAG, nút chạy nhanh, xem SQL compile và Test Lab (Watermarks, State Diff, Replay, Idempotency). |
| **🏛️ Governance** | Model Graph, Impact Explorer, Column-level Lineage, Semantic Metrics Registry, Metadata & Data Dictionary. |

---

## 🚀 Hướng Dẫn Chạy & Thực Thi Getting Started

### 1. Clone Repo & Cài Đặt Môi Trường

```bash
git clone https://github.com/pthanhbinh1654/kimball_dimfact_builder_clean.git
cd kimball_dimfact_builder_clean

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r scripts/requirements.txt dbt-postgres # Hoặc dbt-mysql

dbt deps

cd web && npm install && npm run build && cd ..
```

### 2. Chạy Giao Diện Web UI Dashboard (Mặc Định An Toàn)

```bash
source .venv/bin/activate
python scripts/dimfact_web.py
```
Mặc định server chỉ lắng nghe an toàn trên `http://127.0.0.1:5050` với `debug=OFF`. Khi triển khai sau reverse proxy, cấu hình tường minh qua biến môi trường `DIMFACT_HOST`, `DIMFACT_PORT`.

### 3. Dựng Database Test ELT Cục Bộ (Tùy Chọn, Docker)

Kiểm thử trọn vòng Airbyte CDC → Staging → Dimension SCD2 → Fact → Wave 2 Incremental ngay trên máy:

```bash
docker compose -f docker-compose.test-db.yml up -d
# Kết nối trên Dashboard: 127.0.0.1:5439 | user: dimfact_test | password: dimfact_local_dev | db: dimfact_elt_test
# Sau khi chạy dbt Wave 1, nạp Wave 2 CDC (mysql-bin.000003) để kiểm chứng SCD2 & watermark:
docker exec -i dimfact_test_postgres psql -U dimfact_test -d dimfact_elt_test < scripts/seed_elt_test_batch2.sql
```

### 4. Chạy Bộ Kiểm Thử Tự Động

```bash
pytest tests -v
```

### 5. Chạy Công Cụ Sinh Model CLI Tương Tác

```bash
source .venv/bin/activate
python scripts/dimfact_cli.py
```

### 6. Điều Phối Chạy Full Pipeline

```bash
source .venv/bin/activate

# Chạy toàn bộ pipeline (staging -> dim -> fact)
bash scripts/run_pipeline_cli.sh all

# Chạy toàn bộ pipeline kèm dọn dẹp bảng staging tạm
bash scripts/run_pipeline_cli.sh all --cleanup
```

---

## 🌐 Triển Khai Server Linux (Systemd)

Tự động bootstrap dự án lên máy chủ Linux:

```bash
chmod +x scripts/package_deploy.sh
bash scripts/package_deploy.sh
```

#### Tùy Chọn Deploy Thường Dùng:
```bash
DBT_ADAPTER=dbt-mysql bash scripts/package_deploy.sh     # Sử dụng MySQL dbt adapter
SETUP_SYSTEMD=0 bash scripts/package_deploy.sh          # Bỏ qua cài đặt dịch vụ systemd
RUN_DBT_DEBUG=1 bash scripts/package_deploy.sh          # Kiểm tra dbt debug sau cài đặt
```

---

## 🔒 Tính Năng Bảo Mật & Độ Tin Cậy Data Guarantees

1. **Surrogate Key Nhất Quán**: Tự động hash MD5 khóa thay thế (`safe_surrogate_key.sql`) giúp tránh xung đột khóa trên các môi trường.
2. **Bảo Vệ Fact Mồ Côi**: Tự động chèn bản ghi Unknown Member (`-1` / `Unknown`) giúp Fact luôn đảm bảo toàn vẹn tham chiếu ngay cả khi dữ liệu Dimension bị thiếu.
3. **Bảo Vệ Lịch Sử SCD2 Khi Full-Refresh**: Sử dụng snapshot guard (`full_refresh_scd2_guard.sql`) ngăn ngừa mất dữ liệu lịch sử SCD Type 2 khi chạy `dbt run --full-refresh`.
4. **Khóa Tiến Trình Đơn (Single-Instance Lock)**: Sử dụng file khóa `/tmp/stagingdimfact_pipeline.lock` qua `flock` chống chạy đè tiến trình pipeline.
5. **Tối Ưu Dung Lượng Staging**: Tùy chọn `--cleanup` tự động dọn dẹp các bảng staging tạm trong khi vẫn giữ nguyên các view staging và các bảng đích dimension/fact.

---

## 🛠️ Xử Lý Lỗi Thường Gặp Troubleshooting

- **`dbt: command not found`**: Chưa kích hoạt venv. Chạy `source .venv/bin/activate`.
- **`Could not find profile named 'dimfact_profile'`**: Kiểm tra file `~/.dbt/profiles.yml` xem tên profile đã đúng là `dimfact_profile:` chưa.
- **Port 5050 bị chiếm**: Đổi cổng qua biến môi trường `DIMFACT_PORT=5051` (vd `DIMFACT_PORT=5051 python scripts/dimfact_web.py`) hoặc giải phóng cổng `5050`.

---

## 📚 Tài Liệu Hướng Dẫn Liên Quan

- 📖 **Cài Đặt Server Chi Tiết**: [`INSTALL_SERVER.vi.md`](./INSTALL_SERVER.vi.md)
- ⚡ **Hướng Dẫn Sử Dụng CLI Nhanh**: [`RUN_PIPELINE_CLI.md`](./RUN_PIPELINE_CLI.md)
- 🛠️ **Runbook Vận Hành SQL Pipeline**: [`RUN_SQL_PIPELINE.vi.md`](./RUN_SQL_PIPELINE.vi.md)
- 📐 **Kiến Trúc & Thiết Kế Hệ Thống**: [`docs/SYSTEM_GUIDE.md`](./docs/SYSTEM_GUIDE.md)

---

## 📝 License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.

---
*Dự án Tự Động Hóa Kho Dữ Liệu Kimball*
