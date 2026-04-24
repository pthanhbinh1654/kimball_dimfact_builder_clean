# API_CONTRACT.md — REST APIs for Dimfact AI Agents

Tài liệu này định nghĩa cấu trúc API Contract giữa Frontend (UI) và Backend (Flask App) của hệ thống Dimfact V3. Để code an toàn và tránh gãy API, **AI Agent MUST respect these contracts**.

## 1. Project Management
### `POST /api/project/load`
- **Request**: `{ "project_name": "String" }`
- **Response**: `{ "success": boolean, "config": object, "session_data": object }`

### `POST /api/project/save`
- **Request**: `{ "session_data": object }`
- **Response**: `{ "success": boolean }`

---

## 2. Database Connection & Schema
### `GET /api/db/test_connection`
- **Response**: `{ "status": "success|error", "message": "String" }`

### `GET /api/db/tables`
- **Response**: `{ "tables": ["String"] }`

### `POST /api/db/schema`
- **Request**: `{ "table": "String" }`
- **Response**: `{ "columns": [{"name": "String", "type": "String", "is_primary": boolean}] }`

---

## 3. Staging Engine
### `POST /api/staging/preview`
- **Request**:
  ```json
  {
    "source_table": "stg_CTDT_DiemDanh",
    "rename_cols": {"old_col": "new_col"},
    "selected_cols": ["col1", "col2"]
  }
  ```
- **Response**: 
  ```json
  { 
    "sql_full_history": "SELECT ...",
    "sql_latest_dedup": "SELECT ...",
    "validation": [{"status": "success|error", "msg": "String"}]
  }
  ```

---

## 4. Dimension Engine & SCD Engine
### `POST /api/dimension/preview`
- **Request**:
  ```json
  {
    "model_name": "dim_student",
    "source_tables": ["stg_A", "stg_B"],
    "join_conditions": [{"left": "col_A", "right": "col_B", "type": "inner"}],
    "business_key": "studentId",
    "scd_type": "2",
    "attributes": [{"name": "status", "derived_expr": "CASE WHEN..."}]
  }
  ```
- **Response**:
  ```json
  {
    "sql": "WITH source AS ... \n transformed AS ...",
    "validation": [{"status": "success", "msg": "String"}]
  }
  ```

---

## 5. Fact Engine
### `POST /api/fact/preview`
- **Request**:
  ```json
  {
    "model_name": "fact_enrollment",
    "grain": ["studentId", "classId"],
    "source_tables": ["stg_enroll"],
    "dimensions": [
      {"dim_model": "dim_student", "fk_col": "studentId", "date_key": "enroll_date"}
    ],
    "measures": [{"name": "amount", "agg": "sum"}],
    "fact_type": "transaction"
  }
  ```
- **Response**:
  ```json
  {
    "sql": "WITH ... \n LEFT JOIN dim_student ON ...",
    "validation": [{"status": "success", "msg": "String"}]
  }
  ```

---

## 6. Execution & Runner
### `POST /api/pipeline/run`
- **Request**: 
  ```json
  { 
    "command": "dbt run --select dim_student",
    "run_tests": true 
  }
  ```
- **Response**:
  ```json
  {
    "run_id": "uuid",
    "status": "started"
  }
  ```

### `GET /api/pipeline/logs/<run_id>`
- **Response**:
  ```json
  {
    "status": "running|done|error",
    "stdout": "String",
    "models_passed": 5,
    "models_failed": 0
  }
  ```
