"""Gate 1 tests for Dimfact V2: security, SQLGlot validation, file budget, and generators."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.app import create_app
from backend.config import PROJECT_ROOT
from backend.generators.dimension import build_dim_date_sql, build_dimension_sql, normalize_dim_name
from backend.generators.fact import build_fact_sql, normalize_fact_name
from backend.generators.staging import build_staging_sql
from backend.security import safe_resolve_path, sanitize_error, to_snake_case, validate_identifier


def test_backend_file_size_budget_max_350_lines():
    backend_dir = PROJECT_ROOT / "backend"
    oversized = []
    for py_file in backend_dir.rglob("*.py"):
        lines = len(py_file.read_text(encoding="utf-8").splitlines())
        if lines > 350:
            oversized.append((str(py_file.relative_to(PROJECT_ROOT)), lines))
    assert not oversized, f"Backend files exceeding 350-line budget: {oversized}"


def test_identifier_and_path_traversal_security(tmp_path: Path):
    assert validate_identifier("orders_2025") == "orders_2025"
    for bad in ("", "1abc", "a; DROP TABLE x", "../secret", "col name", "a'b"):
        with pytest.raises(ValueError):
            validate_identifier(bad)

    safe = safe_resolve_path(tmp_path, "staging/stg_a.sql")
    assert str(safe).startswith(str(tmp_path.resolve()))
    for bad_path in ("../outside.txt", "../../etc/passwd", "a/\x00b"):
        with pytest.raises(ValueError):
            safe_resolve_path(tmp_path, bad_path)


def test_snake_case_and_prefix_normalization():
    assert to_snake_case("CategoryName") == "category_name"
    assert to_snake_case("SKU") == "sku"
    assert to_snake_case("FullName") == "full_name"
    assert normalize_dim_name("dim_dim_customers") == "dim_customers"
    assert normalize_fact_name("fct_fact_orders") == "fct_orders"
    assert "***" in sanitize_error("postgresql://user:supersecret@127.0.0.1:5432/db")
    assert "supersecret" not in sanitize_error("postgresql://user:supersecret@127.0.0.1:5432/db")


@pytest.mark.parametrize("db_type", ["postgres", "mysql"])
def test_generators_produce_valid_sqlglot_for_both_dialects(db_type: str):
    stg = build_staging_sql(
        source_name="shop",
        table_name="customers",
        columns=[
            {"name": "customer_id", "include": True},
            {"name": "FullName", "include": True},
            {"name": "Email", "include": True},
        ],
        db_type=db_type,
    )
    assert stg["validation"]["valid"]
    assert stg["output_columns"] == ["customer_id", "full_name", "email"]

    dim = build_dimension_sql(
        name="customers",
        staging_model="stg_shop__customers",
        business_key="customer_id",
        attributes=["full_name", "email"],
        db_type=db_type,
    )
    assert dim["validation"]["valid"]
    assert "dbt_utils.generate_surrogate_key" in dim["sql"]

    dd = build_dim_date_sql(db_type=db_type, start_date="2025-01-01", end_date="2025-01-31")
    assert dd["validation"]["valid"]

    fct = build_fact_sql(
        name="order_items",
        staging_model="stg_shop__order_items",
        grain_column="order_item_id",
        measures=["quantity", "unit_price"],
        db_type=db_type,
        dim_lookups=[
            {
                "dim_model": "dim_products",
                "dim_key": "product_id",
                "dim_sk": "products_sk",
                "fact_fk": "product_id",
            }
        ],
    )
    assert fct["validation"]["valid"]


def test_api_blocks_path_traversal_and_unknown_api_routes(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DIMFACT_WORKSPACE_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/nonexistent").status_code == 404
    assert client.get("/api/models/staging/..%2F..%2Fsecret").status_code in (400, 404)
    assert client.delete("/api/models/invalid_layer/foo").status_code == 400


def test_workspace_isolates_dbt_projects_per_db_dialect(tmp_path: Path, monkeypatch):
    from backend.config import app_state, get_dbt_project_dir

    monkeypatch.setenv("DIMFACT_WORKSPACE_DIR", str(tmp_path))
    app_state.set_connection(None, {"db_type": "postgres", "database": "shop_analytics"})  # type: ignore[arg-type]
    pg_dir = get_dbt_project_dir()
    app_state.set_connection(None, {"db_type": "mysql", "database": "shop_analytics"})  # type: ignore[arg-type]
    mysql_dir = get_dbt_project_dir()
    app_state.clear_connection()

    assert pg_dir != mysql_dir
    assert "postgres__shop_analytics" in str(pg_dir)
    assert "mysql__shop_analytics" in str(mysql_dir)


def test_dbt_stream_parser_extracts_live_model_and_test_events():
    from backend.services.dbt_stream_parser import parse_dbt_line

    e1 = parse_dbt_line("14:01:02  1 of 9 START sql view model analytics_stg.stg_shop__customers ... [RUN]")
    assert e1 == {"kind": "model", "event": "start", "name": "stg_shop__customers"}

    e2 = parse_dbt_line("14:01:02  1 of 9 OK created sql view model analytics_stg.stg_shop__customers ... [CREATE VIEW in 0.14s]")
    assert e2 == {"kind": "model", "event": "done", "name": "stg_shop__customers", "status": "pass", "duration_sec": 0.14}

    e3 = parse_dbt_line("14:01:04  3 of 9 PASS unique_dim_customers_customers_sk .... [PASS in 0.08s]")
    assert e3 == {"kind": "test", "event": "done", "name": "unique_dim_customers_customers_sk", "status": "pass", "failures": 0, "duration_sec": 0.08}


def test_manual_sql_edit_validates_with_sqlglot_and_blocks_bad_syntax(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DIMFACT_WORKSPACE_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()

    # Save a valid dimension first
    r = client.post(
        "/api/models/dimension/date",
        json={"start_date": "2025-01-01", "end_date": "2025-01-05"},
    )
    assert r.status_code == 200

    # Reject broken SQL syntax
    bad = client.put("/api/models/marts/dim_date", json={"sql": "SELECT FROM WHERE ???"})
    assert bad.status_code == 400

    # Reject path traversal & invalid identifiers
    trav = client.put("/api/models/marts/..%2Fevil", json={"sql": "SELECT 1 AS a"})
    assert trav.status_code in (400, 404, 405)
    bad_name = client.put("/api/models/marts/..evil", json={"sql": "SELECT 1 AS a"})
    assert bad_name.status_code == 400

    # Accept valid manual SQL edit
    custom_sql = (
        "{{ config(materialized='table', schema='analytics_dw') }}\n"
        "select 20250101 as date_sk, date '2025-01-01' as full_date, 'manual' as note\n"
    )
    ok = client.put("/api/models/marts/dim_date", json={"sql": custom_sql})
    assert ok.status_code == 200, ok.get_json()
    assert "note" in ok.get_json()["columns"]
