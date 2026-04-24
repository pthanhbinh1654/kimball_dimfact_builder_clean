# 6 sơ đồ tuần tự (PlantUML) — Dimfact (đồng bộ mã nguồn hiện tại)

Mỗi khối copy nguyên từ `@startuml` đến `@enduml`, dán vào [PlantUML Editor](https://editor.plantuml.com/).

**Thành phần chung trong dự án**

| Trên sơ đồ | Thực tế |
|-------------|---------|
| **Người dùng** | Người thao tác trên trình duyệt |
| **Ứng dụng web (Vue)** | `web/` — gọi API qua `web/src/api/index.ts` |
| **Máy chủ API (Flask)** | `scripts/dimfact_web.py` — tiền tố `/api` |
| **PostgreSQL** | DB mục tiêu (metadata bảng, chạy dbt) |
| **dbt** | `dbt run` / compile — gọi từ API |
| **Thư mục dự án** | `models/staging`, `models/dimensions`, `models/facts`, `macros/`, `dbt_project.yml` |

**Điều kiện vào builder:** `router.ts` chặn `/staging`, `/dimension`, `/fact`, `/models`, `/dbt-runner` nếu chưa **kết nối DB** + `workspaceReady` (store: `connection.ts`).

---

## 1. Dashboard — hai bước: danh sách database → kết nối

Luồng thật: `DashboardView.vue` → `POST /api/db/list-databases` → bước 2 chọn DB → `connectManual` → `POST /api/connect` → `GET /api/connection/status` → `workspaceReady = true`.

```plantuml
@startuml
skinparam sequenceMessageAlign center
skinparam responseMessageBelowArrow true

actor "Người dùng" as U
participant "Ứng dụng web\n(Vue)" as WEB
participant "API Flask\n/api" as API
participant "PostgreSQL" as PG

U -> WEB : Nhập host, port, user, password\n(nhập thêm admin DB nếu cần)
WEB -> API : POST /api/db/list-databases
API -> PG : Session tạm: liệt kê database
PG --> API : Danh sách tên DB
API --> WEB : { success, databases[] }

U -> WEB : Chọn một database, bấm kết nối
WEB -> API : POST /api/connect\n(host, port, database, user, password, …)
API -> PG : Mở kết nối, lưu cấu hình\n(db_config.yml / session)
PG --> API : OK
API --> WEB : connected + config

WEB -> API : GET /api/connection/status
API --> WEB : workspaceReady\n(có thể vào Staging / Dim / Fact / Model Files / dbt-runner)

note over WEB
Schema **nguồn / đích** không bắt buộc chỉnh ở Dashboard;
từng màn **Staging / Dimension / Fact** có PATCH
`/api/connection/output-config` theo context.
end note
@enduml
```

---

## 2. Staging Builder — xem trước SQL → (tùy chọn) lưu file + chạy dbt

Luồng thật: `previewStaging` → `POST /api/staging/preview` (DWGen sinh SQL + validation). Lưu/chạy: `dbtWriteAndRun` → `POST /api/dbt/write-and-run` với `kind: "staging"` (ghi `models/staging/*.sql`, conflict 409 nếu trùng file, có `overwrite_models`).

```plantuml
@startuml
skinparam sequenceMessageAlign center

actor "Người dùng" as U
participant "Ứng dụng web" as WEB
participant "API Flask" as API
participant "DWGen\n(staging)" as GEN
participant "Thư mục\nmodels/staging" as FS
participant "dbt" as DBT
participant "PostgreSQL" as PG

U -> WEB : Chọn bảng nguồn, grain, CDC, …
WEB -> API : POST /api/staging/preview
API -> GEN : Sinh SQL từ template\n(staging_latest / …)
GEN --> API : sql + validation[]
API --> WEB : Preview + INFO/WARN/ERROR

alt Chỉ xem, chưa lưu
  U -> WEB : Chỉnh sửa, preview lại
  WEB -> API : POST /api/staging/preview
else Lưu và chạy trên DB
  U -> WEB : Ghi file + chạy dbt
  WEB -> API : POST /api/dbt/write-and-run\n{ kind: "staging", name/sql hoặc models[] }
  alt File đã tồn tại và chưa overwrite
    API --> WEB : 409 + conflicts\n(modal ghi đè / đổi tên — UI)
  else Ghi được
    API -> FS : Ghi .sql (persist_models mặc định true)
    API -> DBT : dbt run --select …
    DBT -> PG : Tạo/cập nhật bảng staging
    PG --> DBT : Kết quả
    DBT --> API : stdout/stderr, exit code
    API --> WEB : success / error + log
  end
end
@enduml
```

---

## 3. Dimension — xem trước → lưu + dbt (SCD, join, ref staging)

Luồng thật: `POST /api/dimension/preview` → `POST /api/dbt/write-and-run` với `kind: "dimension"`. Generator ưu tiên `ref('stg_*')` khi có file `models/staging/stg_*.sql` để tránh lệch `sources.yml`.

```plantuml
@startuml
skinparam sequenceMessageAlign center

actor "Người dùng" as U
participant "Ứng dụng web" as WEB
participant "API Flask" as API
participant "DWGen\n(dimension)" as GEN
participant "models/\ndimensions" as FS
participant "dbt" as DBT
participant "PostgreSQL" as PG

U -> WEB : Chọn BK, SCD, join, hash, …
WEB -> API : POST /api/dimension/preview
API -> GEN : dimension.sql.j2 + validator\n(vd. SCDConsistency → INFO)
GEN --> API : sql + validation[]
API --> WEB : Preview

U -> WEB : Lưu + chạy (nếu cần)
WEB -> API : POST /api/dbt/write-and-run\n{ kind: "dimension", name, sql, … }
API -> FS : Ghi dim_*.sql
API -> DBT : dbt run
DBT -> PG : Materialize dimension
PG --> DBT : OK / lỗi
DBT --> API : log
API --> WEB : Kết quả
@enduml
```

---

## 4. Fact Table — grain, join dim, preview → lưu + dbt

Luồng thật: `POST /api/fact/preview` → `POST /api/dbt/write-and-run` với `kind: "fact"`. `fact.sql.j2`: join dim có lọc SCD2 (`is_current`…), chọn LEFT/INNER/RIGHT theo UI, SK fact theo grain.

```plantuml
@startuml
skinparam sequenceMessageAlign center

actor "Người dùng" as U
participant "Ứng dụng web" as WEB
participant "API Flask" as API
participant "DWGen\n(fact)" as GEN
participant "models/facts" as FS
participant "dbt" as DBT
participant "PostgreSQL" as PG

U -> WEB : Chọn grain, staging/dim nguồn,\nmeasure, lookup dim, loại JOIN…
WEB -> API : POST /api/fact/preview
API -> GEN : fact.sql.j2
GEN --> API : sql + validation[]
API --> WEB : Preview

U -> WEB : Lưu + chạy
WEB -> API : POST /api/dbt/write-and-run\n{ kind: "fact", name, sql, … }
API -> FS : Ghi fact_*.sql
API -> DBT : dbt run
DBT -> PG : Materialize fact
PG --> DBT : OK / lỗi
DBT --> API : log
API --> WEB : Kết quả
@enduml
```

---

## 5. Model Files — duyệt & xóa file SQL (cần đã kết nối DB)

Luồng thật: `GET /api/models/files` (nhóm staging / dimension / fact), `POST /api/models/files/delete`. **Backend trả 400 nếu chưa `db_service`** — tức phải đã connect như các màn builder.

```plantuml
@startuml
skinparam sequenceMessageAlign center

actor "Người dùng" as U
participant "Ứng dụng web" as WEB
participant "API Flask" as API
participant "models/\n(staging|dimensions|facts)" as FS

U -> WEB : Mở trang Model Files\n(sau khi đã kết nối DB)
WEB -> API : GET /api/models/files
API -> FS : Đọc danh sách *.sql theo topic
FS --> API : paths, tên file, …
API --> WEB : JSON topics[]

U -> WEB : Xóa một file
WEB -> API : POST /api/models/files/delete\n{ topic, filename }
API -> FS : unlink file an toàn\n(chặn path traversal)
FS --> API : OK
API --> WEB : success + deleted path
@enduml
```

---

## 6. Chạy dbt SQL — hai chế độ: file có sẵn / dán SQL

Luồng thật:

- **File có sẵn:** `GET /api/dbt/existing-files`, `POST /api/dbt/run` (chọn model, vars schema).
- **Dán SQL:** `POST /api/dbt/run-sql` → gọi `scripts/sql_runner.py --dbt` (model tạm `models/.runtime/adhoc_*`, tùy `relation_mode`: safe / overwrite / append).

```plantuml
@startuml
skinparam sequenceMessageAlign center

actor "Người dùng" as U
participant "Ứng dụng web" as WEB
participant "API Flask" as API
participant "sql_runner.py\n(tuỳ chọn)" as RUN
participant "dbt CLI" as DBT
participant "PostgreSQL" as PG

== Chế độ A: chạy model có sẵn trong project ==
U -> WEB : Chọn topic + file / model name
WEB -> API : GET /api/dbt/existing-files
API --> WEB : Danh sách staging|dimension|fact

U -> WEB : Bấm chạy dbt
WEB -> API : POST /api/dbt/run\n(--select, vars: input_schema/output_schema…)
API -> DBT : subprocess dbt run
DBT -> PG : Thực thi SQL model
PG --> DBT : Kết quả
DBT --> API : stdout/stderr
API --> WEB : Hiển thị log theo file

== Chế độ B: dán SQL / dbt jinja ==
U -> WEB : Dán SQL, chọn schema vars,\nrelation_mode (an toàn/ghi đè/…)
WEB -> API : POST /api/dbt/run-sql
API -> RUN : Python sql_runner.py\nstdin = sql_text
RUN -> DBT : dbt run --select adhoc_*
DBT -> PG : Materialize (alias theo relation_mode)
PG --> DBT : OK / lỗi
DBT --> RUN : log
RUN --> API : exit_code + stdout/stderr
API --> WEB : Kết quả
@enduml
```

---

## Gợi ý thêm (không thuộc 6 tab chính)

- **Pipeline:** `POST /api/pipeline/run`, `GET /api/pipeline/logs/<run_id>` — chạy nhiều bước / theo dõi batch (xem `PipelineView.vue` + contract trong mã).

Nếu cần, có thể tách thêm 1 sơ đồ riêng cho Pipeline hoặc Test Lab (`/api/test-lab/*`).
