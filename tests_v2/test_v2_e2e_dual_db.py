"""Gate 2 tests for Dimfact V2: real E2E pipeline on live PostgreSQL 15 & MySQL 8 Docker DBs."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from backend.app import create_app


@pytest.mark.parametrize("db_type", ["postgres", "mysql"])
def test_real_dual_db_end_to_end_pipeline(db_type: str, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DIMFACT_WORKSPACE_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()

    # 1. Connect to real Docker DB (PG15 on 5440 or MySQL8 on 3309)
    r = client.post("/api/sources/quick-demo", json={"db_type": db_type})
    assert r.status_code == 200, f"{db_type} demo connect failed: {r.get_json()}"
    conn = r.get_json()["connection"]
    assert "password" not in conn

    # 2. Inspect & preview raw table
    src_schema = conn["source_schema"]
    detail = client.get(f"/api/sources/table-detail?schema={src_schema}&table=customers&limit=5")
    assert detail.status_code == 200
    djson = detail.get_json()
    assert djson["suggested_pk"] == "customer_id"
    assert djson["preview"]["row_count"] == 6

    # 3. Bulk generate 5 Staging models
    bulk = client.post(
        "/api/models/staging/generate-bulk",
        json={
            "source_name": "shop",
            "tables": ["categories", "products", "customers", "orders", "order_items"],
        },
    )
    assert bulk.status_code == 200, bulk.get_json()
    assert bulk.get_json()["count"] == 5

    # 4. Save Dimensions (customers, products joined with categories, and dim_date)
    r_cust = client.post(
        "/api/models/dimension/save",
        json={
            "name": "customers",
            "staging_model": "stg_shop__customers",
            "business_key": "customer_id",
            "attributes": ["full_name", "email", "city", "segment", "signup_date"],
        },
    )
    assert r_cust.status_code == 200, r_cust.get_json()

    r_prod = client.post(
        "/api/models/dimension/save",
        json={
            "name": "products",
            "staging_model": "stg_shop__products",
            "business_key": "product_id",
            "attributes": ["sku", "product_name", "unit_price", "cost_price", "is_active"],
            "join_model": "stg_shop__categories",
            "join_left_col": "category_id",
            "join_right_col": "category_id",
            "join_attributes": ["category_name", "department"],
        },
    )
    assert r_prod.status_code == 200, r_prod.get_json()

    r_date = client.post(
        "/api/models/dimension/date",
        json={"start_date": "2025-01-01", "end_date": "2025-12-31"},
    )
    assert r_date.status_code == 200, r_date.get_json()

    # 5. Auto-suggest joins & Save Fact
    sug = client.get(
        "/api/models/suggest-joins?staging_model=stg_shop__order_items&join_model=stg_shop__orders"
    ).get_json()["suggestions"]
    assert len(sug) == 2

    r_fct = client.post(
        "/api/models/fact/save",
        json={
            "name": "order_items",
            "staging_model": "stg_shop__order_items",
            "grain_column": "order_item_id",
            "measures": ["quantity", "unit_price", "discount_amount"],
            "join_model": "stg_shop__orders",
            "join_left_col": "order_id",
            "join_right_col": "order_id",
            "event_date_column": "order_date",
            "event_date_source": "sec",
            "dim_lookups": sug,
        },
    )
    assert r_fct.status_code == 200, r_fct.get_json()

    # 6. Verify Lineage graph via SQLGlot
    lin = client.get("/api/lineage").get_json()
    assert lin["summary"] == {"source": 5, "staging": 5, "dimension": 3, "fact": 1}
    assert len(lin["edges"]) >= 10

    # 7. Execute REAL build (native dbt build on PG15, built-in DAG executor on MySQL8)
    start = client.post("/api/runs/start", json={})
    assert start.status_code == 202
    run_id = start.get_json()["run"]["run_id"]

    final = None
    for _ in range(120):
        final = client.get(f"/api/runs/{run_id}").get_json()["run"]
        if final["status"] != "running":
            break
        time.sleep(0.5)

    assert final is not None
    assert final["status"] == "success", f"{db_type} build failed: {final.get('error')} | {final.get('logs', [])[-15:]}"
    assert len(final["models"]) == 9
    assert all(m["status"] == "pass" for m in final["models"])
    assert len(final["tests"]) >= 12
    assert all(t["status"] == "pass" for t in final["tests"])

    rows_by_model = {m["name"]: m["row_count"] for m in final["models"]}
    assert rows_by_model["dim_customers"] == 6
    assert rows_by_model["dim_products"] == 6
    assert rows_by_model["dim_date"] == 365
    assert rows_by_model["fct_order_items"] == 12

    # 8. Preview real materialized output table
    out = client.get("/api/runs/preview-output?schema=analytics_dw&table=fct_order_items&limit=5")
    assert out.status_code == 200
    ojson = out.get_json()
    assert ojson["row_count"] == 12
    assert "products_sk" in ojson["columns"]
    assert "customers_sk" in ojson["columns"]
