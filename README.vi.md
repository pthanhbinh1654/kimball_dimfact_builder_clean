# Dimfact — Hướng Dẫn Triển Khai Tổng Hợp

Tài liệu này mô tả cách triển khai Dimfact trên máy chủ Linux theo hướng thực dụng, dễ vận hành.

- **UI**: Người dùng cấu hình kết nối trực tiếp trên giao diện.
- **CLI/dbt**: Dùng `~/.dbt/profiles.yml` và biến schema trong `dbt_project.yml`.

---

## Phạm vi hỗ trợ chính thức

- Nguồn dữ liệu: Airbyte CDC từ DBMS.
- Warehouse: PostgreSQL (`dbt-postgres`).

Nếu cần triển khai server mới hoặc chạy pipeline SQL chi tiết, dùng 2 tài liệu chính:

- `INSTALL_SERVER.vi.md`
- `RUN_SQL_PIPELINE.vi.md`
- `SECURITY_PUBLIC_GITHUB.vi.md` (bắt buộc đọc trước khi push repo public)

---

## Hai cách triển khai

- **Cách 1 (thủ công)**: Làm lần lượt theo các bước bên dưới (venv, dependencies, build web, systemd).
- **Cách 2 (tự động)**: Chạy script `scripts/package_deploy.sh` để bootstrap nhanh.

### Cách 2: cấp quyền và chạy script deploy

```bash
cd /home/ubuntu/stagingdimfact
chmod +x scripts/package_deploy.sh
bash scripts/package_deploy.sh
```

Script này sẽ:
- Tạo `.venv`, cài Python packages + adapter dbt.
- Cài frontend và build UI production.
- Chạy `dbt deps`.
- Tạo thư mục runtime (`logs`, `models/.runtime`).
- Tạo/cập nhật `systemd service` (mặc định bật nếu có `sudo`).

Biến tùy chọn thường dùng:

```bash
# Dùng MySQL adapter
DBT_ADAPTER=dbt-mysql bash scripts/package_deploy.sh

# Bỏ qua systemd
SETUP_SYSTEMD=0 bash scripts/package_deploy.sh

# Chạy thêm dbt debug sau bootstrap
RUN_DBT_DEBUG=1 bash scripts/package_deploy.sh

# Đổi tên service
SERVICE_NAME=dimfact-web bash scripts/package_deploy.sh
```

Lưu ý: script **không tự sửa** `~/.dbt/profiles.yml` và `dbt_project.yml`, bạn vẫn cần cấu hình 2 file này trước khi chạy pipeline.

---

## 1) Chuẩn bị thư mục và giải nén

Thống nhất thư mục triển khai: `/home/ubuntu/stagingdimfact`.

```bash
mkdir -p /home/ubuntu/stagingdimfact
cd /home/ubuntu/stagingdimfact
unzip ~/stagingdimfact_v*.zip -d .
```

Nếu zip tạo thêm một cấp thư mục, hãy `cd` vào đúng nơi có `scripts/`, `models/`, `dbt_project.yml`.

---

## 2) Thiết lập môi trường Python và dependencies

```bash
cd /home/ubuntu/stagingdimfact

python3 -m venv .venv
source .venv/bin/activate

pip install --upgrade pip
pip install -r scripts/requirements.txt dbt-postgres
# Nếu dùng MySQL/MariaDB:
# pip install -r scripts/requirements.txt dbt-mysql

dbt deps
```

---

## 3) Cấu hình dbt CLI (profiles + dbt_project)

### 3.1 Cấu hình `~/.dbt/profiles.yml` (bắt buộc cho CLI)

```bash
mkdir -p ~/.dbt
nano ~/.dbt/profiles.yml
```

Ví dụ PostgreSQL:

```yaml
dimfact_utils:
  target: dev
  outputs:
    dev:
      type: postgres
      host: 127.0.0.1
      port: 5432
      user: your_user
      password: your_password
      dbname: your_database
      schema: public
      threads: 4
```

Ví dụ MySQL:

```yaml
dimfact_utils:
  target: dev
  outputs:
    dev:
      type: mysql
      server: 127.0.0.1
      port: 3306
      user: your_user
      password: your_password
      schema: your_database
      threads: 4
```

### 3.2 Cấu hình schema trong `dbt_project.yml`

Phần `vars` là quy ước schema cho pipeline:

- `raw_schema`: schema dữ liệu đầu vào
- `staging_schema`: schema cho `stg_*`
- `dim_schema`: schema cho `dim_*`
- `fact_schema`: schema cho `fact_*`
- `metadata_schema`: schema metadata/watermark (`pipeline_state`, ...)

Kiểm tra nhanh:

```bash
cd /home/ubuntu/stagingdimfact
source .venv/bin/activate
dbt debug
```

---

## 4) Cài frontend và build UI

```bash
cd /home/ubuntu/stagingdimfact/web
npm install
npm run build
```

Sau khi build xong, Flask sẽ phục vụ UI đã build từ `web/dist`.

---

## 5) Chạy Web Service bằng systemd

Tạo service:

```bash
sudo nano /etc/systemd/system/stagingdimfact.service
```

Nội dung mẫu:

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

Kích hoạt:

```bash
sudo systemctl daemon-reload
sudo systemctl enable stagingdimfact
sudo systemctl start stagingdimfact
sudo systemctl status stagingdimfact
```

Xem log:

```bash
journalctl -u stagingdimfact -f
```

---

## 6) Cách dùng UI và CLI theo vai trò

### UI (Dashboard / Staging / Dimension / Fact / dbt Runner)

- UI hiện tại dùng kết nối trực tiếp.
- Người dùng cuối không cần sửa `config/db_config.yml` trong vận hành hằng ngày.
- Có thể chọn schema nguồn/đích ngay trên giao diện.

### CLI (`dbt` / `run_pipeline_cli.sh`)

CLI sử dụng:

- `~/.dbt/profiles.yml` để kết nối DB
- `dbt_project.yml` để quy ước schema nguồn/đích

Ví dụ chạy:

```bash
cd /home/ubuntu/stagingdimfact
source .venv/bin/activate

# Chạy từng lớp
dbt run --select models/staging
dbt run --select models/dimensions
dbt run --select models/facts

# Hoặc script tổng hợp
bash scripts/run_pipeline_cli.sh all
```

Tài liệu CLI ngắn gọn để đọc nhanh trên server:

- `RUN_PIPELINE_CLI.md`

---

## 7) Checklist sau triển khai

```bash
cd /home/ubuntu/stagingdimfact
source .venv/bin/activate

dbt debug
dbt deps
dbt compile
```

Nếu `compile` thành công, có thể vào UI để sinh/chạy model.

---

## Troubleshooting nhanh

- `dbt: command not found`
  - Chưa `source .venv/bin/activate` hoặc chưa cài adapter phù hợp.
- UI mở được nhưng `dbt run` lỗi
  - Kiểm tra lại `~/.dbt/profiles.yml` và `dbt_project.yml`.
- Service không lên
  - Xem log: `journalctl -u stagingdimfact -f`.
- Port `5050` bị chiếm
  - Dùng: `fuser -k 5050/tcp`.

