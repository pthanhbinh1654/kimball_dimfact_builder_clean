# Cài Đặt Server Mới (2 Cách)

Tài liệu này hướng dẫn cài đặt Dimfact từ đầu trên server Linux mới.

- **Cách 1**: cài thủ công từng bước
- **Cách 2**: dùng script bootstrap `scripts/package_deploy.sh`

> Thư mục khuyến nghị: `/home/ubuntu/stagingdimfact`

---

## 1) Phạm vi hỗ trợ

- Ingest: Airbyte CDC từ DBMS
- Warehouse: PostgreSQL (`dbt-postgres`)
- Runtime: UI web + CLI (`dbt`, `scripts/run_pipeline_cli.sh`)

---

## 2) Điều kiện bắt buộc

### 2.1 Công cụ hệ thống

- `python3`
- `pip`
- `npm`
- `bash`
- `unzip`
- `git`
- `psql` (khuyến nghị)
- `sudo`, `systemd` (nếu chạy service nền)

Kiểm tra nhanh:

```bash
python3 --version
pip --version
npm --version
psql --version
```

### 2.2 Quyền và kết nối

- Có quyền ghi vào thư mục deploy
- Có mạng từ server tới PostgreSQL
- User DB có quyền tạo/chỉnh bảng trong các schema pipeline

---

## 3) Cách 1: Cài thủ công

### Bước 1: Giải nén source

```bash
mkdir -p /home/ubuntu/stagingdimfact
cd /home/ubuntu/stagingdimfact
unzip ~/stagingdimfact_v*.zip -d .
```

### Bước 2: Tạo venv và cài dependencies

```bash
cd /home/ubuntu/stagingdimfact
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r scripts/requirements.txt dbt-postgres
```

### Bước 3: Build frontend

```bash
cd /home/ubuntu/stagingdimfact/web
npm install
npm run build
```

### Bước 4: Cài dbt packages

```bash
cd /home/ubuntu/stagingdimfact
source .venv/bin/activate
dbt deps
```

### Bước 5: Tạo service systemd (khuyến nghị)

```bash
sudo nano /etc/systemd/system/stagingdimfact.service
```

```ini
[Unit]
Description=DimFact Web
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/stagingdimfact
Environment="PATH=/home/ubuntu/stagingdimfact/.venv/bin:/usr/bin"
Environment="VIRTUAL_ENV=/home/ubuntu/stagingdimfact/.venv"
ExecStart=/home/ubuntu/stagingdimfact/.venv/bin/python /home/ubuntu/stagingdimfact/scripts/dimfact_web.py
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable stagingdimfact
sudo systemctl restart stagingdimfact
sudo systemctl status stagingdimfact
```

---

## 4) Cách 2: Dùng script bootstrap

### Bước 1: Giải nén source

```bash
mkdir -p /home/ubuntu/stagingdimfact
cd /home/ubuntu/stagingdimfact
unzip ~/stagingdimfact_v*.zip -d .
```

### Bước 2: Cấp quyền và chạy

```bash
cd /home/ubuntu/stagingdimfact
chmod +x scripts/package_deploy.sh
bash scripts/package_deploy.sh
```

Script tự động:

- Tạo `.venv`, cài dependencies
- Build frontend
- Chạy `dbt deps`
- Tạo runtime folders
- Tạo/cập nhật systemd service (nếu bật)

Biến tùy chọn:

```bash
SETUP_SYSTEMD=0 bash scripts/package_deploy.sh
RUN_DBT_DEBUG=1 bash scripts/package_deploy.sh
SERVICE_NAME=dimfact-web bash scripts/package_deploy.sh
```

---

## 5) Cấu hình bắt buộc sau cài đặt

### 5.1 Tạo `~/.dbt/profiles.yml`

```bash
mkdir -p /home/ubuntu/.dbt
nano /home/ubuntu/.dbt/profiles.yml
```

```yaml
dimfact_profile:
  target: dev
  outputs:
    dev:
      type: postgres
      host: 127.0.0.1
      port: 5432
      user: your_user
      password: your_password
      dbname: kimball
      schema: public
      threads: 4
```

### 5.2 Cập nhật `dbt_project.yml`

Kiểm tra các biến schema:

- `raw_schema`
- `staging_schema`
- `dim_schema`
- `fact_schema`
- `metadata_schema`

---

## 6) Verify sau cài đặt

```bash
cd /home/ubuntu/stagingdimfact
source .venv/bin/activate
dbt debug
dbt deps
dbt compile
```

Nếu pass, chuyển sang vận hành pipeline: `RUN_SQL_PIPELINE.vi.md`.

