# Dimfact — Tự Động Hóa Xây Dựng & Vận Hành Kho Dữ Liệu Kimball

[![dbt](https://img.shields.io/badge/dbt-core-orange.svg)](https://www.getdbt.com/)
[![Python](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/)
[![React](https://img.shields.io/badge/react-18-61dafb.svg)](https://reactjs.org/)
[![Flask](https://img.shields.io/badge/flask-2.0+-green.svg)](https://flask.palletsprojects.com/)

**Dimfact** (`kimball_dimfact_builder_clean`) là hệ thống tự động hóa xây dựng Kho dữ liệu (Data Warehouse) theo chuẩn mô hình Kimball và điều phối pipeline ETL/ELT. Công cụ chuyển đổi dữ liệu thô Change Data Capture (CDC) từ các nguồn dữ liệu (Airbyte, Fivetran, hoặc CDC trực tiếp từ CSDL) sang mô hình hình sao **Staging -> Dimension -> Fact** thông qua giao diện **Web Dashboard UI** và công cụ **CLI/dbt Runner**.

---

## ❓ Dimfact Giải Quyết Vấn Đề Gì?

Khi xây dựng Kho dữ liệu hiện đại, dữ liệu thô CDC được nạp từ các cơ sở dữ liệu nguồn (PostgreSQL, MySQL, SQL Server) vào Data Warehouse chưa được chuẩn hóa, chứa nhiều thông tin nhiễu của hệ thống (Airbyte metadata, CDC flags) và rất khó truy vấn báo cáo trực tiếp.

Các Kỹ sư dữ liệu (Data Engineer) thường mất nhiều tuần để viết code SQL lặp đi lặp lại cho:
- Làm sạch dữ liệu thô JSON và tạo các view staging (`stg_*`)
- Tự viết logic sinh surrogate key và xử lý biến động dữ liệu theo thời gian (SCD Type 1 & Type 2)
- Xử lý các bản ghi Fact mồ côi (orphan facts), xóa mềm (soft delete) và quản lý watermark nạp tăng tiến (`dim_*` & `fact_*`)
- Viết các script điều phối, cơ chế khóa tiến trình (lock file) và dọn dẹp bảng tạm.

**Dimfact tự động hóa toàn bộ quy trình này chỉ trong vài phút.** Bằng giao diện trực quan Web UI hoặc công cụ CLI, Dimfact tự động đọc cấu trúc CSDL nguồn, sinh các SQL model dbt chuẩn hóa và thực thi pipeline tự động.

---

## 🌟 Tính Năng & Năng Lực Chính

- 🎨 **Thiết Kế Kho Dữ Liệu Trực Quan (Web Dashboard UI)**: Kết nối CSDL PostgreSQL/MySQL, duyệt danh sách bảng thô, chọn PK/FK/Attribute/Measure, chọn SCD Type 1 hoặc Type 2, và sinh dbt model tự động chỉ với 1 cú click.
- ⚡ **Động Cơ Sinh Code DW Tự Động (`dwgen`)**: Công cụ Python tự động sinh các dbt model SQL chuẩn sản xuất:
  - **Staging (`stg_*.sql`)**: Trích xuất cột dữ liệu và làm sạch metadata CDC.
  - **Dimensions (`dim_*.sql`)**: Xử lý natural key, surrogate key và theo dõi biến động dữ liệu SCD Type 1 hoặc SCD Type 2 (`valid_from`, `valid_to`, `is_current`).
  - **Facts (`fact_*.sql`)**: Ánh xạ khóa ngoại sang khóa thay thế (surrogate key) của Dimension, hỗ trợ degenerate dimensions và tính toán chỉ số tích hợp.
- 🛡️ **Thư Thư Viện Macro Kimball Chuyên Dụng**:
  - `safe_surrogate_key.sql` & `normalized_hash_diff.sql`: Hash dữ liệu nhất quán giữa các CSDL.
  - `insert_unknown_member.sql`: Tự động tạo bản ghi Unknown Member cho các bản ghi Fact mồ côi.
  - `full_refresh_scd2_guard.sql`: Bảo vệ dữ liệu lịch sử SCD2 khi chạy full-refresh dbt.
  - `soft_delete_columns.sql`: Xử lý tự động các bản ghi bị xóa mềm.
  - `fact_reprocess_queue.sql`: Hàng chờ tự động tính toán lại Fact khi dữ liệu Dimension đến muộn.
- 🚀 **Điều Phối Pipeline Tự Động (`run_pipeline_cli.sh`)**: Đảm bảo thứ tự chạy chuẩn (`staging` → `dim` → `fact`), chống chạy trùng tiến trình (lock file), giới hạn thời gian (timeout), tự động bootstrap SCD2 và dọn dẹp bảng staging tạm (`--cleanup`).
- 🛠️ **Cài Đặt Server 1-Dòng-Lệnh (`package_deploy.sh`)**: Script bootstrap tự động cho Linux server giúp cài venv Python, npm UI, dbt packages và tạo dịch vụ chạy ngầm `systemd`.

---

## 📊 Cơ Sở Dữ Liệu Hỗ Trợ

- **Data Warehouse đích**: PostgreSQL (`dbt-postgres`), MySQL (`dbt-mysql`).
- **Nguồn đọc Metadata**: PostgreSQL, MySQL, SQL Server, Snowflake, BigQuery.

---

## 🔄 Luồng Dữ Liệu & Kiến Trúc Tổng Thể

```
                                  KIẾN TRÚC HỆ THỐNG DIMFACT
                                  
+---------------------------------------------------------------------------------------------------+
| 1. NẠP DỮ LIỆU THÔ                                                                                |
|    Airbyte / Fivetran / CDC  --->  [raw_schema] (chứa bảng thô & _airbyte_* / _cdc_* metadata)    |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
| 2. SINH MODEL DW (Dimfact Web UI / CLI)                                                           |
|    Phân tích CSDL nguồn -> Sinh model dbt trong models/staging, models/dimensions, models/facts   |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
| 3. ĐIỀU PHỐI PIPELINE (scripts/run_pipeline_cli.sh)                                               |
|                                                                                                   |
|    +-------------------+        +--------------------+        +-------------------+               |
|    | CHẠY STAGING      | -----> | CHẠY DIMENSION     | -----> | CHẠY FACT         |               |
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
                                                  v (Tùy chọn: --cleanup)
+---------------------------------------------------------------------------------------------------+
| 4. DỌN DẸP DỮ LIỆU TẠM                                                                            |
|    Tự động xóa các bảng staging tạm để tối ưu dung lượng lưu trữ kho dữ liệu.                      |
+---------------------------------------------------------------------------------------------------+
```

---

## 🚀 5 Phút Khởi Động Nhanh

### 1. Yêu Cầu Môi Trường

- Python 3.8+ & `pip`
- Node.js 16+ & `npm`
- `git`, `bash`, `unzip`
- Warehouse đích: PostgreSQL hoặc MySQL

### 2. Các Bước Cài Đặt

```bash
# 1. Clone repository
git clone https://github.com/pthanhbinh1654/kimball_dimfact_builder_clean.git
cd kimball_dimfact_builder_clean

# 2. Tạo virtual environment và cài Python dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r scripts/requirements.txt dbt-postgres # Hoặc dbt-mysql

# 3. Cài dbt package dependencies
dbt deps

# 4. Build giao diện Frontend UI
cd web
npm install
npm run build
cd ..
```

---

## ⚙️ Hướng Dẫn Cấu Hình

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

## 💻 Sử Dụng Web UI & CLI

### 1. Chạy Web Dashboard UI

Chạy dịch vụ backend Flask để phục vụ Web UI:

```bash
source .venv/bin/activate
python scripts/dimfact_web.py
```
Truy cập giao diện tại: `http://localhost:5050` (hoặc `http://IP_SERVER:5050`).

### 2. Chạy Công Cụ CLI Sinh Model

Chạy công cụ sinh SQL model tương tác:

```bash
source .venv/bin/activate
python scripts/dimfact_cli.py
```

### 3. Chạy Pipeline CLI

Sử dụng script `scripts/run_pipeline_cli.sh` để thực thi toàn bộ pipeline:

```bash
source .venv/bin/activate

# Chạy full pipeline (staging -> dim -> fact)
bash scripts/run_pipeline_cli.sh all

# Chạy từng giai đoạn
bash scripts/run_pipeline_cli.sh staging
bash scripts/run_pipeline_cli.sh dim
bash scripts/run_pipeline_cli.sh fact

# Chạy full pipeline kèm dọn dẹp bảng staging sau khi hoàn thành
bash scripts/run_pipeline_cli.sh all --cleanup
```

#### Các Biến Môi Trường Thường Dùng:
- `DBT_THREADS=4`: Thay đổi số lượng luồng dbt.
- `STAGE_TIMEOUT_SEC=1800`: Giới hạn thời gian tối đa cho mỗi stage (tính bằng giây).
- `AUTO_BOOTSTRAP_DIM=1`: Tự động phát hiện bảng dim chưa khởi tạo để tắt incremental trong lần chạy đầu.
- `CLEANUP_ONLY_STG_PREFIX=1`: Chỉ xóa các bảng staging có tiền tố `stg_`.
- `CLEANUP_DRY_RUN=1`: Xem trước danh sách bảng sẽ xóa (không xóa thật).

---

## 🌐 Triển Khai Server Linux (Tự Động)

Có thể cài đặt nhanh toàn bộ hệ thống lên server Linux bằng script `scripts/package_deploy.sh`:

```bash
chmod +x scripts/package_deploy.sh
bash scripts/package_deploy.sh
```

Script này sẽ tự động:
1. Tạo `.venv` và cài Python packages + dbt adapter (`dbt-postgres` / `dbt-mysql`).
2. Cài npm packages và build giao diện production UI (`web/dist`).
3. Chạy `dbt deps`.
4. Tạo thư mục runtime (`logs`, `models/.runtime`).
5. Đăng ký và bật service `systemd` (`stagingdimfact.service`).

#### Tùy Chọn Tùy Biến Khi Deploy:
```bash
DBT_ADAPTER=dbt-mysql bash scripts/package_deploy.sh     # Dùng MySQL adapter
SETUP_SYSTEMD=0 bash scripts/package_deploy.sh          # Bỏ qua cài đặt systemd
RUN_DBT_DEBUG=1 bash scripts/package_deploy.sh          # Kiểm tra dbt debug sau khi xong
SERVICE_NAME=dimfact-web bash scripts/package_deploy.sh  # Tùy chỉnh tên dịch vụ systemd
```

---

## 📁 Cấu Trúc Thư Mục Dự Án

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
├── web/                     # Mã nguồn giao diện Frontend React + Vite
├── dbt_project.yml          # Cấu hình dự án dbt & biến schema
├── INSTALL_SERVER.vi.md     # Hướng dẫn cài đặt server chi tiết
├── RUN_PIPELINE_CLI.md      # Runbook sử dụng CLI nhanh
└── RUN_SQL_PIPELINE.vi.md   # Runbook vận hành pipeline SQL
```

---

## 📚 Tài Liệu Hướng Dẫn Liên Quan

- 📖 **Cài Đặt Server Chi Tiết**: [`INSTALL_SERVER.vi.md`](./INSTALL_SERVER.vi.md)
- ⚡ **Hướng Dẫn Sử Dụng CLI Nhanh**: [`RUN_PIPELINE_CLI.md`](./RUN_PIPELINE_CLI.md)
- 🛠️ **Runbook Vận Hành SQL Pipeline**: [`RUN_SQL_PIPELINE.vi.md`](./RUN_SQL_PIPELINE.vi.md)
- 📐 **Kiến Trúc & Thiết Kế Hệ Thống**: [`docs/SYSTEM_GUIDE.md`](./docs/SYSTEM_GUIDE.md)

---

## 🛠️ Xử Lý Lỗi Thường Gặp

- **`dbt: command not found`**: Chưa kích hoạt venv. Hãy chạy `source .venv/bin/activate`.
- **`Could not find profile named 'dimfact_profile'`**: Kiểm tra file `~/.dbt/profiles.yml` xem tên profile đã đúng là `dimfact_profile:` hay chưa.
- **Cổng 5050 bị chiếm**: Xóa tiến trình đang chạy bằng `fuser -k 5050/tcp` hoặc đổi cổng trong `scripts/dimfact_web.py`.
- **Lỗi phân quyền trên Linux**: Chạy `chmod +x scripts/*.sh` trước khi thực thi script bash.

---

## 📄 Giấy Phép

Nội bộ / Bản quyền thuộc về hệ thống Kimball Data Warehouse Automation.
