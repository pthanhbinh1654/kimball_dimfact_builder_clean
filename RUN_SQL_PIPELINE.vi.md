# Chạy Pipeline SQL Bằng CLI/dbt (Chi Tiết)

Tài liệu này là runbook vận hành để chạy các model `.sql` theo 2 cách:

1. `scripts/run_pipeline_cli.sh` (khuyến nghị production)
2. `dbt` trực tiếp (khuyến nghị debug/dev)

---

## 1) Điều kiện bắt buộc

### 1.1 Hỗ trợ chính thức

- Airbyte CDC source
- PostgreSQL warehouse

### 1.2 Raw CDC tối thiểu nên có

- `"_ab_cdc_log_file"`
- `"_ab_cdc_log_pos"`
- `"_ab_cdc_updated_at"`
- `"_airbyte_extracted_at"`
- `"_ab_cdc_deleted_at"` (nếu có delete)

### 1.3 Cấu hình dbt

- `~/.dbt/profiles.yml` đúng profile `dimfact_profile`
- `dbt_project.yml` đúng các schema:
  - `raw_schema`
  - `staging_schema`
  - `dim_schema`
  - `fact_schema`
  - `metadata_schema`

---

## 2) Chuẩn bị trước khi chạy

```bash
cd /home/ubuntu/stagingdimfact
source .venv/bin/activate
dbt debug
```

Mặc định runner dùng profile ở:

- `/home/ubuntu/.dbt/profiles.yml`

Có thể override:

```bash
DBT_PROFILES_DIR=/path/to/.dbt bash scripts/run_pipeline_cli.sh all
```

---

## 3) Chạy bằng `run_pipeline_cli.sh` (khuyến nghị)

Script chạy theo thứ tự: `staging -> dim -> fact`.

### 3.1 Cú pháp

```bash
bash scripts/run_pipeline_cli.sh [all|staging|dim|fact] [--cleanup]
```

### 3.2 Lệnh thường dùng

```bash
bash scripts/run_pipeline_cli.sh all
bash scripts/run_pipeline_cli.sh staging
bash scripts/run_pipeline_cli.sh dim
bash scripts/run_pipeline_cli.sh fact
```

### 3.3 Cleanup staging sau full run

```bash
bash scripts/run_pipeline_cli.sh all --cleanup
CLEANUP_DRY_RUN=1 bash scripts/run_pipeline_cli.sh all --cleanup
CLEANUP_ONLY_STG_PREFIX=1 bash scripts/run_pipeline_cli.sh all --cleanup
```

### 3.4 Biến môi trường quan trọng

```bash
DBT_THREADS=4 bash scripts/run_pipeline_cli.sh all
STAGE_TIMEOUT_SEC=3600 bash scripts/run_pipeline_cli.sh all

PROJECT_DIR=/opt/stagingdimfact DBT_PROFILES_DIR=/home/ubuntu/.dbt \
bash scripts/run_pipeline_cli.sh all

AUTO_BOOTSTRAP_DIM=0 bash scripts/run_pipeline_cli.sh dim

DBT_VARS_JSON='{"raw_schema":"w_173_raw","staging_schema":"w_173_staging","dim_schema":"w_173_dim","fact_schema":"w_173_fact"}' \
bash scripts/run_pipeline_cli.sh all
```

### 3.5 Cơ chế an toàn có sẵn trong runner

- Lock file tránh chạy chồng
- Timeout theo stage
- Tự đọc schema từ `dbt_project.yml`
- Tự đọc connection từ `profiles.yml`
- Có auto bootstrap cho DIM ở lần chạy đầu (khi cần)

---

## 4) Chạy bằng `dbt` trực tiếp

### 4.1 Chạy theo layer

```bash
dbt run --select path:models/staging
dbt run --select path:models/dimensions
dbt run --select path:models/facts
```

### 4.2 Chạy model cụ thể

```bash
dbt run --select stg_CTDT_DiemDanh
dbt run --select dim_sinh_vien
dbt run --select fact_diem_danh
```

### 4.3 Compile trước khi run

```bash
dbt compile --select stg_CTDT_DiemDanh
```

### 4.4 Liệt kê model theo selector

```bash
dbt ls --select path:models/staging
dbt ls --select stg_CTDT_DiemDanh+
```

### 4.5 Truyền vars thủ công

```bash
dbt run --select path:models/staging \
  --vars '{"raw_schema":"w_173_raw","staging_schema":"w_173_staging"}'
```

---

## 5) Nên dùng cách nào?

- Dùng `run_pipeline_cli.sh` cho vận hành định kỳ, cần ổn định.
- Dùng `dbt` trực tiếp khi debug/kiểm thử chọn lọc.

---

## 6) Lỗi thường gặp

- `dbt: command not found`
  - Chưa activate `.venv`.
- `Could not find profile named ...`
  - Sai profile name giữa `dbt_project.yml` và `profiles.yml`.
- Connect DB lỗi
  - Kiểm tra host/port/user/password/database.
- Chạy sai schema
  - Kiểm tra vars trong `dbt_project.yml` hoặc `DBT_VARS_JSON`.
- Báo job overlap
  - Có tiến trình cũ giữ lock file.

