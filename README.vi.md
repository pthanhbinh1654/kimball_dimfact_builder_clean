# Dimfact Studio (`v1.6.0`) — Visual dbt Studio cho Cơ sở dữ liệu Thực tế

[🇺🇸 English](README.md) · [📦 Nhật ký phiên bản](CHANGELOG.md) · [⚙️ Cài đặt](docs/SETUP.md) · [🧭 Hướng dẫn sử dụng](docs/USER_GUIDE.md) · [🏛 Kiến trúc](docs/ARCHITECTURE.md) · [🔒 Bảo mật](docs/SECURITY.md)

**Dimfact Studio** là công cụ **Visual dbt Studio** gọn nhẹ chạy cục bộ (`localhost`), giúp chuyển đổi các cơ sở dữ liệu OLTP thực tế (**PostgreSQL** & **MySQL 8** — kể cả bảng bẩn không có khóa ngoại, trùng dòng, xóa mềm, khóa ghép, đa hình) thành **Kimball Star Schema** chuẩn ngành (`Staging → Dimension → Fact`) — **không phụ thuộc macro độc quyền**, **toàn quyền chỉnh tay mọi bước**, theo dõi chạy pipeline thời gian thực và xem **ERD / Star Schema / DAG / Ma trận Bus Kimball** tương tác trực quan.

> **Lịch sử phiên bản:** Bản gốc V1 nguyên khối (`dimfact_web.py`) được giữ nguyên vẹn tại Git tag **`v1.0.0`**. Phiên bản **`v1.6.0`** hoàn thiện trọn bộ **`15/15` dạng `enterprise_bench`** (bổ sung SCD Type 2 `dbt snapshot`, Fact Incremental an toàn theo `updated_at`, trình dựng `UNION ALL` trực quan), tối ưu lazy-loading giảm 92% JS tải đầu và giữ 100% file mô-đun gọn nhẹ (`<= 350` dòng Python, `<= 500` dòng Vue/TS).

---

## Điểm mới nổi bật ở `v1.6.0`

| Hạng mục | `v1.0.0` (Bản cũ) | `v1.6.0` (Hiện tại) |
|---|---|---|
| **Quy trình & Giao diện** | 9 trang rời rạc, file backend > 6.100 dòng | **4 bước thống nhất** (`Nguồn → Mô hình → Chạy & Kiểm tra → Sơ đồ`), Vue 3 + TypeScript chia chunk lazy (`37 kB` JS tải đầu) |
| **Hệ quản trị CSDL** | Phụ thuộc PostgreSQL + Airbyte CDC | **PostgreSQL 15** (`dbt Core`) + **MySQL 8** (`DAG Executor` tích hợp), cô lập workspace theo từng DB |
| **Xử lý DB doanh nghiệp (`15/15`)** | Giả định có sẵn PK/FK hoặc cột CDC | **SCD Type 2 (`dbt snapshot`)**, **Fact Incremental (`updated_at`)**, **Gộp `UNION ALL` trực quan**, **Khóa ghép**, **Dedup 1–2 cột**, **Xóa mềm**, **Polymorphic**, **Role-Playing**, **Snowflake 3+ cấp**, **Factless**, **Orphan `-1`** |
| **Toàn quyền chỉnh tay** | Cứng theo gợi ý tự động | Tùy chỉnh từng bảng nguồn, nối nhiều bảng phụ, chỉnh khóa nối Dim, **trình sửa SQL trực tiếp qua SQLGlot** kèm tự dọn test YAML cũ |
| **Sơ đồ Lineage & ERD** | Danh sách tĩnh đơn giản | **Canvas `@xyflow/vue` + `dagre`** (kéo thả tự do, toàn màn hình, zoom chuột, Minimap, tô màu Input/Output) + **Ma trận Kimball** + **xuất Mermaid** |

---

## Khi nào nên dùng Dimfact Studio?

- **Phù hợp:** Data/Analytics Engineer, BI Developer và đội dữ liệu vừa–nhỏ muốn xây nhanh kho dữ liệu Star Schema trên PostgreSQL/MySQL (bao gồm lịch sử SCD Type 2, nạp tăng dần Incremental và gộp đa kênh `UNION ALL`), xuất thẳng dự án `dbt Core` chuẩn ngành mà vẫn giữ 100% quyền kiểm soát thủ công.
- **Chưa phù hợp ở bản này (lộ trình `v1.7+`):** Nhu cầu dùng **SQL Server (`mssql`)**, **DuckDB** (phân tích CSV/Excel/Parquet cục bộ), xuất dự án dbt ZIP 1 chạm hoặc xác thực nhiều người dùng trên cloud.

---

## Khởi chạy nhanh (3 phút)

```bash
# 1. Môi trường Python backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r requirements.txt

# 2. Biên dịch giao diện Vue 3
cd web && npm install && npm run build && cd ..

# 3. Chạy Studio tại http://127.0.0.1:5050
python run_v2.py
```

Để dựng nhanh bộ Docker test song song **PostgreSQL 15 + MySQL 8** (có sẵn bộ 17 bảng `enterprise_bench`), xem [docs/SETUP.md](docs/SETUP.md#docker-dual-db-test-environment).

---

## Mục lục tài liệu

| Tài liệu | Nội dung chính |
|---|---|
| [docs/SETUP.md](docs/SETUP.md) | Cài đặt trên Windows/macOS/Linux, dựng Docker Dual-DB, biến môi trường và xử lý lỗi thường gặp |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Hướng dẫn từng bước 4 màn hình, xử lý DB bẩn, chỉnh SQL tay và kịch bản test `enterprise_bench` |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Sơ đồ kiến trúc, cấu trúc backend mô-đun (`<= 350` dòng/file), cơ chế Dual-Engine và các đánh đổi kỹ thuật |
| [docs/SECURITY.md](docs/SECURITY.md) | Mô hình bảo mật `localhost`, phòng chống injection/path traversal, giữ độ chính xác `BIGINT > 2^53` và giới hạn đã biết |
| [CHANGELOG.md](CHANGELOG.md) | Nhật ký thay đổi chi tiết đã kiểm chứng cho `v1.6.0`, `v1.5.0` và `v1.0.0` |

## Giấy phép

MIT — xem [LICENSE](LICENSE).
