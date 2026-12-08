# Dimfact V2.0 — Visual dbt Studio Đa Hệ thống

Công cụ trực quan gọn nhẹ giúp chuyển cơ sở dữ liệu phổ biến (**PostgreSQL**, **MySQL**) thành dự án **dbt chuẩn công nghiệp** (`Staging → Dimension → Fact`) qua đúng **4 bước thống nhất** — không phụ thuộc macro độc quyền hay cột CDC.

## 4 Bước Thống nhất
1. **Nguồn dữ liệu (`/sources`):** Kết nối DB bằng `SQLAlchemy`, tự gợi ý khóa chính/cột ngày, xem trước dữ liệu thật (hỗ trợ 1 bấm kết nối DB mẫu).
2. **Mô hình (`/models`):** Sinh hàng loạt Staging 1-1 (tự chuẩn hóa `snake_case`, thêm test `unique`/`not_null`), tạo Dimension (+ nút tạo nhanh `dim_date`), tạo Fact kèm tự gợi ý nối Dimension. Kiểm tra cú pháp bằng **SQLGlot**.
3. **Chạy & Kiểm tra (`/run`):** 1 bấm chạy toàn bộ theo thứ tự phụ thuộc (`dbt build` cho PostgreSQL, DAG Executor chuẩn cho MySQL), hiển thị số dòng thực tế & xem trước bảng kết quả.
4. **Sơ đồ (`/lineage`):** Sơ đồ luồng dữ liệu 4 tầng tự sinh từ AST bằng **SQLGlot**.

## Khởi chạy nhanh
```bash
# 1. Bật bộ DB mẫu PostgreSQL 15 (5440) + MySQL 8 (3309)
docker compose -f docker-compose.v2-test.yml up -d

# 2. Cài thư viện Python & build giao diện Vue 3
pip install -r requirements.txt
cd web && npm install && npm run build && cd ..

# 3. Khởi động Dimfact V2 (http://127.0.0.1:5050)
python run_v2.py
```

## Kiểm thử tự động
```bash
pytest tests_v2 -v
```

## Giấy phép
MIT — xem [LICENSE](LICENSE).
