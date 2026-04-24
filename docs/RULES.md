# RULES.md — Dimfact Project Coding Rules (Enterprise V3 & AI Workflow)

> **Mục đích**: Quy tắc bắt buộc khi sinh code, sửa code, chạy code trong dự án Dimfact.
> AI agent và developer PHẢI tuân thủ file này.

---

## 0. QUY TRÌNH PHÁT TRIỂN VỚI AI AGENT (AI Workflow)

Bắt buộc tuân thủ quy trình 6 bước để tránh Feature Drift và code lộn xộn:

1. **Đóng băng kiến trúc & Specs**: Dựa trên 4 tài liệu cốt lõi:
   - `ARCHITECTURE_DESIGN_V3_ADVANCED.md` (Đã có)
   - `SYSTEM_MODULES.md`
   - `API_CONTRACT.md`
   - `UI_SCREENS.md`
2. **Task Graph**: Chia nhỏ công việc (`TASK_GRAPH.md`) và thực hiện TỪNG TASK MỘT. KHÔNG yêu cầu "build whole system" trong một prompt.
3. **Write Test First (TDD)**: Trước khi code module backend/SQL, phải xác định Input/Output rõ ràng và test patterns.
4. **Validation Checklist**: Trước khi merge/hoàn thành task, AI phải check: Architecture compliance, feature completeness, SQL correctness, UI match specs.
5. **Context Reading**: Luôn đọc các file docs liên quan trước khi code.
6. **Feature Check**: Luôn tự hỏi "What features from the architecture are implemented? What are missing?".

---

## 1. PIPELINE TỔNG QUAN (Enterprise Kimball)

```text
RAW DB              ← 100% source fidelity, không cleanse
   ↓ (Staging Engine)
STAGING DB          ← technical normalization, soft delete, CDC history & dedup latest
   ↓ (Dim/Fact Engine)
DIM / FACT DB       ← Kimball Enterprise (Type 6 SCD, Late Arriving Queue, Snapshot Spine)
   ↓ 
SEMANTIC LAYER      ← Metrics, Dimensions cho BI Headless
```

**Nguyên tắc phân layer:**
* KHÔNG có tầng Integration vật lý. Logic nghiệp vụ đẩy về Staging (map 1-1) hoặc CTE của Dim/Fact (phức tạp, JOIN).
* Thay đổi nhanh (volatile) KHÔNG nằm ở Dimension (vd: Age). Dùng Mini-dimension cho phân mảnh demographic.

---

## 2. KIẾN TRÚC DỰ ÁN

```text
Dimfact/
├── config/           # YAML cấu hình DB
├── macros/           # dbt macros (Jinja2 SQL)
├── models/
│   ├── staging/      # stg_* (join-safe) và stg_*_history (full CDC history)
│   ├── dimensions/   # dim_* (SCD1, SCD2, SCD6, Mini-dim)
│   └── facts/        # fact_* (Transaction, Periodic, Accumulating)
├── scripts/
│   ├── dwgen/        # Code generator package (Dimension Engine, Fact Engine, v.v.)
│   └── dimfact_web.py# Flask API server
├── web/              # Frontend (Hệ thống UI Screens)
└── dbt_project.yml   # dbt project config
```

---

## 3. QUY TẮC STAGING LAYER
Mục tiêu: Làm sạch kỹ thuật, giữ 100% lịch sử để phục vụ SCD2.

- **Bắt buộc 2 views**: 
  - `stg_table`: Giữ nguyên toàn bộ sự kiện CDC (insert/update/delete). KHÔNG `ROW_NUMBER() = 1`.
  - `stg_table`: Join-safe (dedup, ưu tiên `ORDER BY _ab_cdc_log_pos DESC`) dành cho Dim/Fact lookup trực tiếp.
  - `stg_table_history`: Full CDC history (không dedup) dành cho SCD2/SCD6.
- **Normalize Soft Delete**: Chuyển `_ab_cdc_deleted_at` thành boolean `is_deleted` và timestamp `deleted_at`.
- **An toàn Data**: Chỉ `TRIM()`, `CAST` type chuẩn, rename cột về `snake_case`. Không lọc mất history.

---

## 4. QUY TẮC DIMENSION LAYER
Mục tiêu: Thực thể, Trạng thái chậm thay đổi (SCD).

- **SCD Surrogate Key**: Bắt buộc tạo từ `[nk, effective_timestamp]` hoặc mã Sequence. Việc sinh SK chỉ dựa trên `nk` qua hàm hash sẽ làm trùng SK qua các version.
- **Normalized Hash Diff (SCD2)**: Triệt tiêu false change bằng padding và strip: `MD5(CONCAT_WS('||', UPPER(TRIM(COALESCE(col, ''))), ...))`.
- **SCD Type 6 (Hybrid)**: Hỗ trợ lưu thuộc tính hiện tại `current_state` và thuộc tính cũ `previous_state` ngay trên cấu trúc SCD2 để query BI nhanh.
- **Inferred Dimension (Early Fact)**: Nếu có Fact mà chưa có khách hàng, Fact tự động sinh 1 dòng Inferred Row vào Dim (`is_inferred = true`, `NK = mã đó`, `SK mới`). Lần nạp Dim tiếp theo sẽ update dòng giả định thành data thật.
- **Unknown Record Protocol**:
  - **SCD2/6 (incremental)**: Bắt buộc dùng `post-hook` MERGE (`insert_unknown_member`) để tránh duplicate. **CẤM `UNION ALL`**.
  - **SCD1/0 (table materialization)**: `UNION ALL` chấp nhận được vì bảng rebuild toàn bộ mỗi lần chạy.
- **Mini & Outrigger Dimensions**: Tách các thuộc tính biến thiên liên tục (lương nhóm, credit score) ra bảng Mini-Dimension độc lập. Fact trỏ 2 FK: 1 ra Dim chính, 1 ra Mini-dim. Outrigger: Dimension JOIN Dimension (Vd: `dim_product` LEFT JOIN `dim_category`).

---

## 5. QUY TẮC FACT LAYER
Mục tiêu: Giao dịch, Đo lường và Late Arriving Data.

- **Idempotent Incremental**: Tuyệt đối KHÔNG chạy incremental theo `event_date >= max()`. Trọng yếu dùng `_ab_cdc_log_pos > max_loaded` hoặc thời gian nạp `_loaded_at > max_loaded` để không lọt Late Arriving Facts. Generator phải auto-override nếu user truyền event_date.
- **Late Arriving Queue**: Đưa lập tức các dòng Fact mất Lookup (-1) vào `fact_reprocess_queue` để xử lý lại, tuyệt đối tránh Full Table Scan bảng fact cũ khổng lồ.
- **Xử lý Ngoại tệ / Đơn vị**: Cấm hardcode công thức trên line. Bắt buộc `LEFT JOIN dim_exchange_rate` bằng `date_sk` để bám tỷ giá lịch sử.
- **Snapshot Spine (Periodic Fact)**: Periodic fact phải CROSS JOIN `date_spine` (hoặc left join `entity_spine`) để không gãy ngắt quãng các chu kỳ. Dùng `generate_snapshot()` method.
- **Accumulating Snapshot Fact**: Fact lưu vòng đời (Ngày Đặt → Ngày Giao → Ngày Nhận). Setup `materialized='incremental'` với `unique_key = order_id`, `incremental_strategy='merge'`. Milestone dates cập nhật tự động qua MERGE.
- **Bridge Table (Multi-valued FK)**: Quản lý Array FK. JOIN qua bảng Bridge để ánh xạ 1 Fact → N Dimension (vd: nhiều bác sĩ cùng khám 1 bệnh án). Template hỗ trợ `bridge_fks` param.
- **FK Lookup**: Luôn `COALESCE(sk, -1)`. SCD2 lookup: `event_date >= effective_date AND < expiry_date`.

---

## 6. DATA QUALITY & SEMANTIC
Mục tiêu: Chống đứt gãy, thiu lệch data và quản trị Metadata.

- **Quality Tests**: Test coverage `unique`, `not_null`, `relationships` (Orphan FK check), và SCD2 Overlap là bắt buộc với pipeline production.
- **Freshness & Anomaly**: dbt `warn_after` / `error_after` trên cờ thời gian nạp (`_loaded_at`). Áp rule check Volume sụt giảm.
- **Metadata Logger**: Tất cả tiến trình sinh và chạy sql được báo xuất về bảng `etl_run_history` (run_id, model_name, rows_affected).
- **Semantic Layer**: Báo cáo UI phải xuất ra được Metrics, Dimensions thông qua `metrics.yml` / Semantic files theo chuẩn Headless BI.

---

## 7. QUY TẮC CODE CHUNG & UI
- **Backend/Python**: Cấu trúc thành các module rõ ràng như Spec. Không hardcode, xử lý Error handling chuẩn (try-except return specific JSON errors). Validation Engine chặn SQL độc hoặc cấu trúc hỏng. 
- **DBT SQL**: Jinja2 xử lý cross-db (PG/MySQL). 
- **Frontend/UI**: Không framework JS (Vanilla), xây giao diện mapping từng screen chuẩn hóa nằm trong spec `UI_SCREENS.md`.