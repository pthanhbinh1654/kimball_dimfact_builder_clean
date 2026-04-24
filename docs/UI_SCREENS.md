# UI_SCREENS.md — UI Components Contract cho Dimfact V3

Đây là bản mô tả cấu trúc Giao diện Người dùng (Vanilla HTML/CSS/JS) trên Frontend. **AI Code Generator MUST NOT deviate from these components.**

## Khái Quát (Layout Chung)
- **Top Navigation Bar**: Menu Tabs chuyển đổi nhanh giữa `Dashboard | Staging | Dimension | Fact | Pipeline Run`.
- **Sidebar**: Hiện trạng thái các model đã thiết kế tương ứng từng Tab.
- **Main Editor Area**: Bảng form nhập liệu, cấu hình Mapping.
- **Preview Panel (Bottom / Overlay)**: Khối chứa Collapse/Accordion để xem kết quả SQL sinh ra trước khi lưu.

---

## 1. Project Dashboard Screen
- **Project List**: Hiển thị bảng dbt hiện tại (DB config: host, port, db).
- **Run History Widget**: Bảng tóm tắt lịch sử chạy `dbt run` (Thành công/Lỗi, số dòng affected, run time).
- **Status Cards**: Tổng số bảng Staging, Dimension, Fact hiện có.

---

## 2. Staging Builder
- **Source Table Selector**: Dropdown chọn bảng thô từ DB.
- **Column Mapper Table**:
  - `Checkbox` (Chọn giữ/bỏ cột). Cột hệ thống Airbyte mặc định ẩn.
  - `Input Text` (Đổi tên cột - Rename).
  - `Type Dropdown` (Ép kiểu type: text/number/timestamp).
  - Khối check: Bật `Soft Delete Normalization` (is_deleted).
- **Preview Data**: Modal hoặc bảng nhỏ đếm (Row Count, Null%, Distinct).
- **Action Buttons**: Bấm "Generate Staging SQL" $\rightarrow$ Lưu `stg_xxx.sql` và `stg_latest_xxx.sql`.

---

## 3. Dimension Builder (Trái Tim Kimball)
- **Model Info**: Nhập `Model Name` (`dim_...`), Mô tả.
- **Entity Assembly (Multi-Staging)**: Nút `Add Source Table`, tạo khối `JOIN Condition` (Left, Inner) giữa các bảng staging.
- **Business Key Selector**: Dropdown chọn Primary Key nghiệp vụ để sinh Surrogate Key.
- **SCD Type Config**:
  - Radio `SCD0 (Fixed)`, `SCD1 (Overwrite)`, `SCD2 (History)`, `SCD6 (Hybrid)`.
  - Vùng kéo thả: `Effective Date column`, `CDC Updated column`.
- **Derived Logic Builder**: Form "thêm cột ảo" với công thức `CASE WHEN` hoặc Regex.
- **Checkboxes**:
  - Bật "Unknown Member (-1)".
  - Bật "Inferred Rows".
- **Action Buttons**: "Preview SQL" $\rightarrow$ Collapse Box gập/mở xem code dbt. "Save Model".

---

## 4. Fact Builder (Đo lường sự kiện)
- **Model Info**: Nhập tên Fact (transaction, periodic, accumulating).
- **Grain Definition Box**: Chọn cột đại diện duy nhất (Grain).
- **Base Event Table**: Chọn bảng sự kiện gốc (VD: Điểm danh).
- **Dimension Lookup Table**:
  - Add liên kết: `<Fact Column> -> <Dim Model>`.
  - Checkbox: "Bật Late Arriving Queue".
- **Measures Config**: Nhập định nghĩa chỉ số đo lường (Kèo thêm SUM, AVG, Currency Rate JOIN).
- **Action Buttons**: "Preview SQL" $\rightarrow$ Collapse Box. "Save Fact".

---

## 5. Pipeline Runner (Execution Check)
- **Run Buttons**: `Run Staging`, `Run Dimensions`, `Run Facts`, `Run All`.
- **Test Matrix Checkbox**: `Include Unique Tests`, `Include Freshness`.
- **Terminal Emulator Box**: `<pre><code>` block mô phỏng real-time stdout từ Python service. Hiển thị chữ dbt xanh rờn.
- **Lineage View (Dự kiến)**: Vẽ sơ đồ khối (Boxes and Arrows) từ Staging $\rightarrow$ Dim/Fact.
