"""Gate 2 Enterprise Benchmark Regression Suite (V2.1-B2) on live PG15 & MySQL8."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from backend.app import create_app


def _wait_run(client, run_id: str) -> dict:
    for _ in range(150):
        st = client.get(f"/api/runs/{run_id}").get_json()["run"]
        if st["status"] != "running":
            return st
        time.sleep(0.35)
    raise TimeoutError("Build timed out")


@pytest.mark.parametrize("db_type", ["postgres", "mysql"])
def test_v21b2_enterprise_bench_all_group_a_patterns(db_type: str, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DIMFACT_WORKSPACE_DIR", str(tmp_path))
    app = create_app()
    c = app.test_client()

    r = c.post(
        "/api/sources/connect",
        json={
            "db_type": db_type,
            "host": "127.0.0.1",
            "port": 5440 if db_type == "postgres" else 3309,
            "database": "shop_analytics" if db_type == "postgres" else "enterprise_bench",
            "user": "dimfact_v2",
            "password": "dimfact_v2_dev",
            "source_schema": "enterprise_bench",
            "staging_schema": "bench_stg",
            "target_schema": "bench_dw",
        },
    )
    assert r.status_code == 200, r.get_json()

    # P14: BIGINT > 2^53 serialized as exact string + strict JSONB preview
    cust_prev = c.get("/api/sources/table-detail?schema=enterprise_bench&table=customers&limit=10").get_json()["preview"]
    assert any(row[0] == "9007199254740993" for row in cust_prev["rows"]), f"Expected exact BIGINT string, got {cust_prev['rows']}"

    audit_prev = c.get("/api/sources/table-detail?schema=enterprise_bench&table=audit_events&limit=10").get_json()["preview"]
    parsed_json = json.loads(audit_prev["rows"][2][6])
    assert parsed_json["nested"]["ok"] is True

    # Bulk Staging (including P12 auto CDC 2-col ordering _ab_cdc_log_file + _ab_cdc_log_pos)
    r_bulk = c.post(
        "/api/models/staging/generate-bulk",
        json={
            "source_schema": "enterprise_bench",
            "source_name": "bench",
            "auto_dedup": True,
            "detect_soft_delete": True,
            "tables": [
                "org_regions",
                "org_branches",
                "org_departments",
                {"name": "employees", "pk_columns": ["emp_id"], "dedup_keys": ["emp_id"], "dedup_order_by": "updated_at"},
                {"name": "customers", "pk_columns": ["customer_id"], "dedup_keys": ["customer_id"], "dedup_order_by": "updated_at"},
                {"name": "contract_lines", "pk_columns": ["MaHopDong", "line_seq"], "dedup_keys": ["MaHopDong", "line_seq"], "dedup_order_by": "updated_at"},
                "shipments",
                "audit_events",
                "payments_bank",
                "payments_ewallet",
                "course_attendance",
                {"name": "fx_rates", "pk_columns": ["rate_date", "currency_code"]},
                "cdc_inventory_moves",
            ],
        },
    )
    assert r_bulk.status_code == 200, r_bulk.get_json()
    cdc_sql = c.get("/api/models/staging/stg_bench__cdc_inventory_moves").get_json()["sql"]
    assert "_ab_cdc_log_file" in cdc_sql and "_ab_cdc_log_pos" in cdc_sql

    # P01: Snowflake 3-level hierarchy (org_departments -> org_branches -> org_regions)
    r_dept = c.post(
        "/api/models/dimension/save",
        json={
            "name": "departments",
            "staging_model": "stg_bench__org_departments",
            "business_keys": ["dept_id"],
            "attributes": ["dept_name", "cost_center"],
            "joins": [
                {"left_source": "base", "model": "stg_bench__org_branches", "left_col": "branch_id", "right_col": "branch_id", "attributes": ["branch_name", "city"]},
                {"left_source": "stg_bench__org_branches", "model": "stg_bench__org_regions", "left_col": "region_id", "right_col": "region_id", "attributes": ["region_name"]},
            ],
            "include_unknown_row": True,
        },
    )
    assert r_dept.status_code == 200, r_dept.get_json()
    assert 'j1.' in r_dept.get_json()["sql"]

    # P02: Self-referencing employees -> manager (auto-aliases duplicate full_name -> j1_full_name)
    r_emp = c.post(
        "/api/models/dimension/save",
        json={
            "name": "employees",
            "staging_model": "stg_bench__employees",
            "business_keys": ["emp_id"],
            "attributes": ["emp_code", "full_name", "manager_id", "job_title", "is_deleted"],
            "joins": [
                {"left_source": "base", "model": "stg_bench__employees", "left_col": "manager_id", "right_col": "emp_id", "attributes": ["full_name"]},
            ],
            "include_unknown_row": True,
        },
    )
    assert r_emp.status_code == 200, r_emp.get_json()
    assert "j1_full_name" in r_emp.get_json()["sql"]

    # Core dims for Polymorphic & Role-Playing tests
    for payload in (
        {"name": "branches", "staging_model": "stg_bench__org_branches", "business_keys": ["branch_id"], "attributes": ["branch_name", "city"], "include_unknown_row": True},
        {"name": "customers", "staging_model": "stg_bench__customers", "business_keys": ["customer_id"], "attributes": ["ten_khach_hang", "tier", "city"], "include_unknown_row": True},
    ):
        assert c.post("/api/models/dimension/save", json=payload).status_code == 200

    # P05: Role-Playing Dimension (shipments -> dim_branches TWICE as sender_branch_sk & receiver_branch_sk)
    r_ship = c.post(
        "/api/models/fact/save",
        json={
            "name": "shipments",
            "staging_model": "stg_bench__shipments",
            "grain_columns": ["shipment_id"],
            "measures": ["shipping_cost"],
            "event_date_column": "order_date",
            "dim_lookups": [
                {"dim_model": "dim_branches", "dim_key": "branch_id", "dim_sk": "branches_sk", "output_alias": "sender_branch_sk", "fact_fk": "sender_branch_id", "fk_source": "base"},
                {"dim_model": "dim_branches", "dim_key": "branch_id", "dim_sk": "branches_sk", "output_alias": "receiver_branch_sk", "fact_fk": "receiver_branch_id", "fk_source": "base"},
            ],
            "coalesce_unknown_sk": True,
        },
    )
    assert r_ship.status_code == 200, r_ship.get_json()

    # P06: Polymorphic auto-match must now catch ALL 3 (Branch, Customer, Employee)!
    sug_audit = c.get("/api/models/suggest-joins?staging_model=stg_bench__audit_events").get_json()["suggestions"]
    matched = {s.get("constant_value") for s in sug_audit if s.get("constant_value")}
    assert matched == {"Branch", "Customer", "Employee"}, f"Expected all 3 polymorphic values, got {matched}"

    # P09: Factless Event Table (course_attendance — ZERO numeric measures!)
    r_att = c.post(
        "/api/models/fact/save",
        json={
            "name": "course_attendance",
            "staging_model": "stg_bench__course_attendance",
            "grain_columns": ["attendance_id"],
            "measures": [],
            "is_factless": True,
            "event_date_column": "attend_date",
            "dim_lookups": [
                {"dim_model": "dim_employees", "dim_key": "emp_id", "dim_sk": "employees_sk", "fact_fk": "emp_id", "fk_source": "base"},
                {"dim_model": "dim_branches", "dim_key": "branch_id", "dim_sk": "branches_sk", "fact_fk": "branch_id", "fk_source": "base"},
            ],
        },
    )
    assert r_att.status_code == 200, r_att.get_json()
    assert "event_count" in r_att.get_json()["sql"]

    # P10: Multi-column 2-key JOIN (contract_lines <-> fx_rates on currency_code AND created_date = rate_date)
    r_fx = c.post(
        "/api/models/fact/save",
        json={
            "name": "contract_lines_vnd",
            "staging_model": "stg_bench__contract_lines",
            "grain_columns": ["ma_hop_dong", "line_seq"],
            "measures": ["unit_price", "qty"],
            "joins": [
                {
                    "left_source": "base",
                    "model": "stg_bench__fx_rates",
                    "left_col": "currency_code",
                    "right_col": "currency_code",
                    "extra_on": [{"left_col": "created_date", "right_col": "rate_date"}],
                }
            ],
            "extra_columns": [{"alias": "gross_vnd", "expression": "base.unit_price * base.qty * sec.vnd_rate"}],
        },
    )
    assert r_fx.status_code == 200, r_fx.get_json()

    # P08: Manual SQL Edit (UNION ALL renaming bank_txn_id -> txn_id) must auto-prune stale YAML tests!
    assert c.post(
        "/api/models/fact/save",
        json={"name": "payments_all", "staging_model": "stg_bench__payments_bank", "grain_columns": ["bank_txn_id"], "measures": ["paid_amount"]},
    ).status_code == 200
    union_sql = (
        "{{ config(materialized='table', schema='bench_dw') }}\n"
        "with bank as (\n"
        "    select bank_txn_id as txn_id, contract_code, customer_id, paid_amount as amount_vnd, 'bank' as channel\n"
        "    from {{ ref('stg_bench__payments_bank') }}\n"
        "),\n"
        "ewallet as (\n"
        "    select wallet_txn_id as txn_id, contract_ref as contract_code, customer_id, amount_vnd, 'ewallet' as channel\n"
        "    from {{ ref('stg_bench__payments_ewallet') }}\n"
        ")\n"
        "select * from bank\nunion all\nselect * from ewallet\n"
    )
    assert c.put("/api/models/marts/fct_payments_all", json={"sql": union_sql}).status_code == 200

    # Execute REAL build across ALL models & tests on PG15 (dbt build) and MySQL8 (DAG Executor)
    rid = c.post("/api/runs/start", json={}).get_json()["run"]["run_id"]
    st = _wait_run(c, rid)
    assert st["status"] == "success", f"{db_type} failed: {st.get('error')} | failed_tests={[t for t in st['tests'] if t['status']!='pass']}"
    assert all(m["status"] == "pass" for m in st["models"])
    assert all(t["status"] == "pass" for t in st["tests"])

    rows = {m["name"]: m["row_count"] for m in st["models"]}
    assert rows["dim_departments"] == 4  # 3 real + Unknown -1 (3-level Snowflake!)
    assert rows["dim_employees"] == 6  # 5 deduped + Unknown -1 (self-join manager!)
    assert rows["fct_shipments"] == 3  # Role-playing sender_branch_sk + receiver_branch_sk!
    assert rows["fct_course_attendance"] == 3  # Factless!
    assert rows["fct_contract_lines_vnd"] == 6  # 2-col FX join!
    assert rows["fct_payments_all"] == 4  # UNION ALL manual SQL with pruned YAML!

    # Verify Role-Playing shipments orphan receiver_branch_id=888 -> '-1'
    ship_out = c.get("/api/runs/preview-output?schema=bench_dw&table=fct_shipments&limit=10").get_json()
    assert "sender_branch_sk" in ship_out["columns"]
    assert "receiver_branch_sk" in ship_out["columns"]
    recv_idx = ship_out["columns"].index("receiver_branch_sk")
    assert "-1" in [row[recv_idx] for row in ship_out["rows"]]
