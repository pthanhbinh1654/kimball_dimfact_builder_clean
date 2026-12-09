"""Gate 2 tests for V2.1-A: real-world messy DB (no FKs, duplicates, soft delete, composite keys, orphan -1, polymorphic)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from backend.app import create_app


@pytest.mark.parametrize("db_type", ["postgres", "mysql"])
def test_v21a_messy_erp_end_to_end_both_dbs(db_type: str, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DIMFACT_WORKSPACE_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()

    # 1. Connect to messy_erp schema/database
    if db_type == "postgres":
        conn_payload = {
            "db_type": "postgres",
            "host": "127.0.0.1",
            "port": 5440,
            "database": "shop_analytics",
            "user": "dimfact_v2",
            "password": "dimfact_v2_dev",
            "source_schema": "messy_erp",
            "staging_schema": "analytics_stg",
            "target_schema": "analytics_dw",
        }
    else:
        conn_payload = {
            "db_type": "mysql",
            "host": "127.0.0.1",
            "port": 3309,
            "database": "messy_erp",
            "user": "dimfact_v2",
            "password": "dimfact_v2_dev",
            "source_schema": "messy_erp",
            "staging_schema": "analytics_stg",
            "target_schema": "analytics_dw",
        }

    r = client.post("/api/sources/connect", json=conn_payload)
    assert r.status_code == 200, r.get_json()

    # 2. Verify soft-delete & polymorphic auto-discovery on live messy tables
    u_meta = client.get("/api/sources/table-detail?schema=messy_erp&table=users&limit=5").get_json()
    assert u_meta["suggested_soft_delete"] == "deleted_at"

    a_meta = client.get("/api/sources/table-detail?schema=messy_erp&table=activity_logs&limit=5").get_json()
    assert len(a_meta["polymorphic_candidates"]) == 1
    poly = a_meta["polymorphic_candidates"][0]
    assert poly["type_column_snake"] == "class_name"
    assert poly["fk_column_snake"] == "class_pk"
    assert set(poly["distinct_values"]) == {"User", "Project"}

    # 3. Bulk Staging with Dedup + Soft Delete + Composite PK on invoice_lines
    bulk = client.post(
        "/api/models/staging/generate-bulk",
        json={
            "source_schema": "messy_erp",
            "source_name": "messy",
            "auto_dedup": True,
            "detect_soft_delete": True,
            "tables": [
                {"name": "users", "pk_columns": ["userId"], "dedup_keys": ["userId"], "dedup_order_by": "updatedAt"},
                {"name": "projects", "pk_columns": ["projectId"]},
                {
                    "name": "invoice_lines",
                    "pk_columns": ["invoice_code", "line_no"],
                    "dedup_keys": ["invoice_code", "line_no"],
                    "dedup_order_by": "updatedAt",
                },
                {"name": "activity_logs", "pk_columns": ["log_id"]},
            ],
        },
    )
    assert bulk.status_code == 200, bulk.get_json()
    assert bulk.get_json()["count"] == 4

    # 4. Dimensions with Unknown Member '-1'
    r_du = client.post(
        "/api/models/dimension/save",
        json={
            "name": "users",
            "staging_model": "stg_messy__users",
            "business_keys": ["user_id"],
            "attributes": ["full_name", "department_code", "is_deleted"],
            "include_unknown_row": True,
        },
    )
    assert r_du.status_code == 200, r_du.get_json()

    r_dp = client.post(
        "/api/models/dimension/save",
        json={
            "name": "projects",
            "staging_model": "stg_messy__projects",
            "business_keys": ["project_id"],
            "attributes": ["project_name", "region"],
            "include_unknown_row": True,
        },
    )
    assert r_dp.status_code == 200, r_dp.get_json()

    # 5. Fact with Composite Grain + Orphan FK protection (user_id=9999 -> '-1')
    sug_inv = client.get("/api/models/suggest-joins?staging_model=stg_messy__invoice_lines").get_json()["suggestions"]
    assert len(sug_inv) == 2

    r_finv = client.post(
        "/api/models/fact/save",
        json={
            "name": "invoice_lines",
            "staging_model": "stg_messy__invoice_lines",
            "grain_columns": ["invoice_code", "line_no"],
            "measures": ["amount", "qty"],
            "event_date_column": "ngay_lap",
            "dim_lookups": sug_inv,
            "coalesce_unknown_sk": True,
        },
    )
    assert r_finv.status_code == 200, r_finv.get_json()

    # 6. Polymorphic Fact: auto-suggest must discover User -> dim_users & Project -> dim_projects!
    sug_act_resp = client.get("/api/models/suggest-joins?staging_model=stg_messy__activity_logs").get_json()
    sug_act = sug_act_resp["suggestions"]
    assert len(sug_act) == 2
    assert {s["constant_value"] for s in sug_act} == {"User", "Project"}

    r_fact = client.post(
        "/api/models/fact/save",
        json={
            "name": "activity_logs",
            "staging_model": "stg_messy__activity_logs",
            "grain_columns": ["log_id"],
            "measures": ["duration_sec"],
            "event_date_column": "created_at",
            "dim_lookups": sug_act,
            "coalesce_unknown_sk": True,
        },
    )
    assert r_fact.status_code == 200, r_fact.get_json()

    # 7. Run REAL build on PG15 (dbt build) and MySQL8 (DAG Executor)
    run_id = client.post("/api/runs/start", json={}).get_json()["run"]["run_id"]
    final = None
    for _ in range(120):
        final = client.get(f"/api/runs/{run_id}").get_json()["run"]
        if final["status"] != "running":
            break
        time.sleep(0.4)

    assert final is not None
    assert final["status"] == "success", f"{db_type} failed: {final.get('error')} | {final.get('logs', [])[-20:]}"
    assert all(m["status"] == "pass" for m in final["models"])
    assert all(t["status"] == "pass" for t in final["tests"]), f"Failed tests: {[t for t in final['tests'] if t['status'] != 'pass']}"

    rows = {m["name"]: m["row_count"] for m in final["models"]}
    assert rows["stg_messy__users"] == 3  # 4 raw -> 3 after dedup!
    assert rows["stg_messy__invoice_lines"] == 4  # 5 raw -> 4 after composite-key dedup!
    assert rows["dim_users"] == 4  # 3 real + 1 Unknown (-1)
    assert rows["dim_projects"] == 3  # 2 real + 1 Unknown (-1)
    assert rows["fct_invoice_lines"] == 4  # Orphan user_id=9999 preserved!
    assert rows["fct_activity_logs"] == 5  # Polymorphic User + Project + orphan preserved!

    # 8. Verify Orphan FK actually resolved to '-1' (not NULL, not dropped!)
    prev_inv = client.get("/api/runs/preview-output?schema=analytics_dw&table=fct_invoice_lines&limit=10").get_json()
    sk_idx = prev_inv["columns"].index("users_sk")
    sk_vals = [row[sk_idx] for row in prev_inv["rows"]]
    assert "-1" in sk_vals
    assert all(v is not None for v in sk_vals)

    prev_act = client.get("/api/runs/preview-output?schema=analytics_dw&table=fct_activity_logs&limit=10").get_json()
    u_idx = prev_act["columns"].index("users_sk")
    p_idx = prev_act["columns"].index("projects_sk")
    # 2 valid User rows + 2 valid Project rows + 1 orphan User row:
    assert sum(1 for row in prev_act["rows"] if row[u_idx] != "-1") == 2
    assert sum(1 for row in prev_act["rows"] if row[p_idx] != "-1") == 2
