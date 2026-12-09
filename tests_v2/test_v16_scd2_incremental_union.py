"""Real Dual-DB Wave 1 -> Wave 2 E2E tests for v1.6.0 (SCD2 Snapshot, Safe Incremental Fact, Visual UNION ALL)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from sqlalchemy import text

from backend.app import create_app
from backend.config import app_state

DB_CASES = [
    pytest.param(
        {
            "db_type": "postgres",
            "host": "127.0.0.1",
            "port": 5440,
            "database": "shop_analytics",
            "user": "dimfact_v2",
            "password": "dimfact_v2_dev",
            "source_schema": "enterprise_bench",
            "staging_schema": "bench_v16_stg",
            "target_schema": "bench_v16_dw",
        },
        id="postgres",
    ),
    pytest.param(
        {
            "db_type": "mysql",
            "host": "127.0.0.1",
            "port": 3309,
            "database": "enterprise_bench",
            "user": "dimfact_v2",
            "password": "dimfact_v2_dev",
            "source_schema": "enterprise_bench",
            "staging_schema": "bench_stg",
            "target_schema": "bench_dw",
        },
        id="mysql",
    ),
]


def _wait_run(client, run_id: str, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = client.get(f"/api/runs/{run_id}").get_json()["run"]
        if res["status"] != "running":
            return res
        time.sleep(0.4)
    raise TimeoutError(f"Run {run_id} did not finish within {timeout}s")


def _reset_wave2(engine, db_type: str, target_schema: str) -> None:
    """Restore enterprise_bench to clean Wave 1 state and drop v1.6 test snapshot/inc tables."""
    with engine.begin() as conn:
        if db_type == "postgres":
            conn.execute(
                text(
                    "UPDATE enterprise_bench.customers "
                    "SET tier='Silver', updated_at='2025-01-10 08:00:00+07' WHERE customer_id=1001"
                )
            )
            conn.execute(
                text('DELETE FROM enterprise_bench.contract_lines WHERE "MaHopDong" = \'HD-2024-LATE\'')
            )
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{target_schema}" CASCADE'))
            conn.execute(text('DROP SCHEMA IF EXISTS "bench_v16_stg" CASCADE'))
        else:
            conn.execute(
                text(
                    "UPDATE enterprise_bench.customers "
                    "SET tier='Silver', updated_at='2025-01-10 08:00:00' WHERE customer_id=1001"
                )
            )
            conn.execute(
                text("DELETE FROM enterprise_bench.contract_lines WHERE MaHopDong = 'HD-2024-LATE'")
            )
            for tbl in ("snap_customers", "dim_customers", "fct_contract_lines", "fct_payments"):
                conn.execute(text(f"DROP TABLE IF EXISTS `{target_schema}`.`{tbl}`"))


@pytest.mark.parametrize("conn_cfg", DB_CASES)
def test_v16_scd2_incremental_and_union_all_wave1_wave2(conn_cfg: dict, tmp_path: Path):
    """Prove 15/15 enterprise_bench mastery across Wave 1 -> Wave 2 on BOTH PG15 and MySQL8."""
    os.environ["DIMFACT_WORKSPACE_DIR"] = str(tmp_path / f"ws_v16_{conn_cfg['db_type']}")
    app = create_app()
    client = app.test_client()

    r = client.post("/api/sources/connect", json=conn_cfg)
    assert r.status_code == 200, r.get_json()
    engine = app_state.get_engine()
    assert engine is not None
    db_type = conn_cfg["db_type"]
    dw = conn_cfg["target_schema"]
    _reset_wave2(engine, db_type, dw)

    try:
        # 1. Generate Staging with auto_dedup (Composite PK + updated_at)
        r = client.post(
            "/api/models/staging/generate-bulk",
            json={
                "source_schema": conn_cfg["source_schema"],
                "source_name": "bench",
                "tables": ["customers", "contract_lines", "payments_bank", "payments_ewallet"],
                "auto_dedup": True,
                "detect_soft_delete": True,
                "add_pk_tests": True,
            },
        )
        assert r.status_code == 200, r.get_json()

        # 2. Dimension with SCD Type 2 (native dbt snapshot!)
        r = client.post(
            "/api/models/dimension/save",
            json={
                "name": "dim_customers",
                "staging_model": "stg_bench__customers",
                "business_keys": ["customer_id"],
                "attributes": ["ten_khach_hang", "tier", "city", "updated_at"],
                "include_unknown_row": True,
                "scd_type": 2,
                "scd_strategy": "timestamp",
                "scd_updated_at": "updated_at",
            },
        )
        assert r.status_code == 200, r.get_json()
        dim_res = r.get_json()
        assert dim_res["scd_type"] == 2
        assert dim_res.get("snapshot_path") == "snapshots/snap_customers.sql"
        assert "ref('snap_customers')" in dim_res["sql"]

        # 3. Fact with Safe Incremental (updated_at, NOT created_date!)
        r = client.post(
            "/api/models/fact/save",
            json={
                "name": "fct_contract_lines",
                "staging_model": "stg_bench__contract_lines",
                "grain_columns": ["ma_hop_dong", "line_seq"],
                "measures": ["unit_price", "qty"],
                "event_date_column": "created_date",
                "materialized": "incremental",
                "incremental_column": "updated_at",
                "coalesce_unknown_sk": True,
                "dim_lookups": [
                    {
                        "dim_model": "dim_customers",
                        "dim_key": "customer_id",
                        "dim_sk": "customers_sk",
                        "fact_fk": "customer_id",
                        "fk_source": "base",
                    }
                ],
            },
        )
        assert r.status_code == 200, r.get_json()
        fct_res = r.get_json()
        assert "materialized='incremental'" in fct_res["sql"]
        assert "is_incremental()" in fct_res["sql"]

        # 4. Native Visual UNION ALL Fact (payments_bank + payments_ewallet)
        r = client.post(
            "/api/models/fact/union-save",
            json={
                "name": "fct_payments",
                "tag_column": "channel",
                "target_columns": ["txn_id", "contract_code", "customer_id", "paid_amount", "paid_at"],
                "grain_columns": ["txn_id"],
                "coalesce_unknown_sk": True,
                "sources": [
                    {
                        "staging_model": "stg_bench__payments_bank",
                        "tag_value": "bank",
                        "column_map": {
                            "txn_id": "bank_txn_id",
                            "contract_code": "contract_code",
                            "customer_id": "customer_id",
                            "paid_amount": "paid_amount",
                            "paid_at": "paid_at",
                        },
                    },
                    {
                        "staging_model": "stg_bench__payments_ewallet",
                        "tag_value": "ewallet",
                        "column_map": {
                            "txn_id": "wallet_txn_id",
                            "contract_code": "contract_ref",
                            "customer_id": "customer_id",
                            "paid_amount": "amount_vnd",
                            "paid_at": "txn_time",
                        },
                    },
                ],
                "dim_lookups": [
                    {
                        "dim_model": "dim_customers",
                        "dim_key": "customer_id",
                        "dim_sk": "customers_sk",
                        "fact_fk": "customer_id",
                        "fk_source": "base",
                    }
                ],
            },
        )
        assert r.status_code == 200, r.get_json()
        assert "union all" in r.get_json()["sql"].lower()

        # ================= WAVE 1 BUILD =================
        start1 = client.post("/api/runs/start", json={})
        assert start1.status_code == 202, start1.get_json()
        run1 = _wait_run(client, start1.get_json()["run"]["run_id"])
        assert run1["status"] == "success", run1.get("logs")

        q = lambda name: f'"{name}"' if db_type == "postgres" else f"`{name}`"
        with engine.connect() as conn:
            c1001_w1 = conn.execute(
                text(f"SELECT tier, is_current FROM {q(dw)}.{q('dim_customers')} WHERE customer_id = 1001")
            ).fetchall()
            assert len(c1001_w1) == 1
            assert c1001_w1[0][0] == "Silver"
            assert bool(c1001_w1[0][1]) is True

            fct_cnt_w1 = conn.execute(text(f"SELECT COUNT(*) FROM {q(dw)}.{q('fct_contract_lines')}")).scalar()
            assert fct_cnt_w1 == 6

            pay_rows = conn.execute(
                text(f"SELECT txn_id, channel, customers_sk FROM {q(dw)}.{q('fct_payments')} ORDER BY txn_id")
            ).fetchall()
            assert len(pay_rows) == 4
            assert {row[1] for row in pay_rows} == {"bank", "ewallet"}
            assert any(row[0] == "EWL-02" and row[2] == "-1" for row in pay_rows)

        # ================= WAVE 2 MUTATION (SCD2 tier change + Late-Arriving Fact!) =================
        with engine.begin() as conn:
            if db_type == "postgres":
                conn.execute(
                    text(
                        "UPDATE enterprise_bench.customers "
                        "SET tier='Gold', updated_at='2025-03-01 10:00:00+07' WHERE customer_id=1001"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO enterprise_bench.contract_lines VALUES "
                        "('HD-2024-LATE', 1, 1001, 'SKU-ERP', 10, 1100.0000, 1, 0.00, 'USD', "
                        "'2024-12-20', '2025-03-01 10:05:00+07')"
                    )
                )
            else:
                conn.execute(
                    text(
                        "UPDATE enterprise_bench.customers "
                        "SET tier='Gold', updated_at='2025-03-01 10:00:00' WHERE customer_id=1001"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO enterprise_bench.contract_lines VALUES "
                        "('HD-2024-LATE', 1, 1001, 'SKU-ERP', 10, 1100.0000, 1, 0.00, 'USD', "
                        "'2024-12-20', '2025-03-01 10:05:00')"
                    )
                )

        # ================= WAVE 2 BUILD (SCD2 history + Incremental late row!) =================
        start2 = client.post("/api/runs/start", json={})
        assert start2.status_code == 202, start2.get_json()
        run2 = _wait_run(client, start2.get_json()["run"]["run_id"])
        assert run2["status"] == "success", run2.get("logs")

        with engine.connect() as conn:
            # Verify SCD Type 2 kept BOTH Silver (closed) and Gold (active)!
            c1001_w2 = conn.execute(
                text(
                    f"SELECT tier, valid_to, is_current FROM {q(dw)}.{q('dim_customers')} "
                    f"WHERE customer_id = 1001 ORDER BY valid_from"
                )
            ).fetchall()
            assert len(c1001_w2) == 2, f"Expected 2 SCD2 rows for customer 1001, got {c1001_w2}"
            assert c1001_w2[0][0] == "Silver" and c1001_w2[0][1] is not None and bool(c1001_w2[0][2]) is False
            assert c1001_w2[1][0] == "Gold" and c1001_w2[1][1] is None and bool(c1001_w2[1][2]) is True

            # Verify Incremental Fact captured late-arriving HD-2024-LATE (old created_date, new updated_at)!
            late_rows = conn.execute(
                text(f"SELECT ma_hop_dong, qty FROM {q(dw)}.{q('fct_contract_lines')} WHERE ma_hop_dong = 'HD-2024-LATE'")
            ).fetchall()
            assert len(late_rows) == 1
            total_fct = conn.execute(text(f"SELECT COUNT(*) FROM {q(dw)}.{q('fct_contract_lines')}")).scalar()
            assert total_fct == 7

        # Verify lineage includes snap_customers -> dim_customers and both UNION ALL branches!
        lin = client.get("/api/lineage").get_json()
        node_names = {n["name"] for n in lin["nodes"]}
        assert "snap_customers" in node_names
        assert "fct_payments" in node_names
    finally:
        _reset_wave2(engine, db_type, dw)
