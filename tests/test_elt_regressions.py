"""Regression tests for real E2E ELT bugs caught against PostgreSQL 15 + dbt."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from dwgen.generator.dimension import DimensionGenerator
from dwgen.generator.fact import FactGenerator


class TestEltRegressions(unittest.TestCase):
    def test_scd2_dimension_projects_explicit_change_ts_when_omitted_from_output(self):
        gen = DimensionGenerator()
        sql, _ = gen.generate_from_raw(
            dim_name="dim_products",
            source_tables=["stg_raw_products", "stg_raw_categories"],
            natural_key="product_id",
            scd_type=2,
            all_columns=[
                ("product_id", "integer"),
                ("product_name", "varchar"),
                ("list_price", "numeric"),
                ("is_deleted", "boolean"),
                ("deleted_at", "timestamp"),
                ("category_name", "varchar"),
            ],
            column_sources=[
                ("product_id", "raw_products", "product_id"),
                ("product_name", "raw_products", "product_name"),
                ("list_price", "raw_products", "list_price"),
                ("is_deleted", "raw_products", "is_deleted"),
                ("deleted_at", "raw_products", "deleted_at"),
                ("category_name", "raw_categories", "category_name"),
            ],
            join_conditions=[
                {
                    "left_table": "stg_raw_products",
                    "right_table": "stg_raw_categories",
                    "join_type": "LEFT",
                    "conditions": [
                        {"type": "column", "left_column": "category_id", "right_column": "category_id"}
                    ],
                }
            ],
            change_timestamp_column="cdc_updated_at",
            surrogate_key_strategy="sequence",
            source_name="stg",
            db_type="postgres",
        )
        self.assertIn('raw_products."cdc_updated_at" as "cdc_updated_at"', sql)
        self.assertIn('coalesce(cast("cdc_updated_at" as timestamp)) as _effective_ts', sql)

    def test_scd2_single_table_does_not_hijack_signup_date_when_change_ts_set(self):
        gen = DimensionGenerator()
        sql, _ = gen.generate_from_raw(
            dim_name="dim_customers",
            source_tables=["stg_raw_customers"],
            natural_key="customer_id",
            scd_type=2,
            all_columns=[
                ("customer_id", "integer"),
                ("full_name", "varchar"),
                ("signup_date", "date"),
                ("is_deleted", "boolean"),
                ("deleted_at", "timestamp"),
            ],
            column_sources=[
                ("customer_id", "raw_customers", "customer_id"),
                ("full_name", "raw_customers", "full_name"),
                ("signup_date", "raw_customers", "signup_date"),
                ("is_deleted", "raw_customers", "is_deleted"),
                ("deleted_at", "raw_customers", "deleted_at"),
            ],
            change_timestamp_column="cdc_updated_at",
            surrogate_key_strategy="sequence",
            source_name="stg",
            db_type="postgres",
        )
        self.assertIn('raw_customers."cdc_updated_at" as "cdc_updated_at"', sql)
        self.assertIn('cast("cdc_updated_at" as timestamp)', sql)
        self.assertNotIn('cast("signup_date" as timestamp)) as _effective_ts', sql)

    def test_scd1_unknown_record_matches_sequence_sk_and_boolean_types(self):
        gen = DimensionGenerator()
        sql, _ = gen.generate_from_raw(
            dim_name="dim_branches",
            source_tables=["stg_raw_branches"],
            natural_key="branch_id",
            scd_type=1,
            all_columns=[
                ("branch_id", "integer"),
                ("branch_name", "varchar"),
                ("is_active", "boolean"),
            ],
            surrogate_key_strategy="sequence",
            source_name="stg",
            db_type="postgres",
        )
        self.assertIn('cast(-1 as bigint) as "sk_branches"', sql)
        self.assertIn('cast(null as boolean) as "is_active"', sql)

    def test_fact_scd1_lookup_omits_is_current_and_is_deleted_filters(self):
        gen = FactGenerator()
        sql, _ = gen.generate_from_raw(
            fact_name="fact_order_items",
            source_tables=["stg_raw_order_items"],
            grain_columns=["order_item_id"],
            measure_columns=["line_total"],
            dimension_mappings=[
                {
                    "dim_name": "dim_customers",
                    "dim_sk_column": "sk_customers",
                    "dim_lookup_column": "customer_id_nk",
                    "source_column": "customer_id",
                    "sk_strategy": "sequence",
                    "is_scd2": True,
                },
                {
                    "dim_name": "dim_branches",
                    "dim_sk_column": "sk_branches",
                    "dim_lookup_column": "branch_id_nk",
                    "source_column": "branch_id",
                    "sk_strategy": "sequence",
                    "is_scd2": False,
                },
            ],
            dimension_schema="dw",
            source_schema="stg",
            staging_snapshot_pipeline=True,
            db_type="postgres",
        )
        self.assertIn('coalesce(dim_customers."is_current", false) is true', sql)
        self.assertNotIn('dim_branches."is_current"', sql)
        self.assertNotIn('dim_branches."is_deleted"', sql)
        self.assertIn('left join "dw"."dim_branches" dim_branches', sql)
        self.assertIn("cast(-1 as bigint)", sql)

    def test_dimfact_web_context_dbt_vars_and_metadata_schema(self):
        try:
            import flask  # noqa: F401
        except ImportError:
            self.skipTest("flask not installed")
        import dimfact_web  # type: ignore

        saved = dict(dimfact_web._schema_config_by_context)
        try:
            dimfact_web._schema_config_by_context.clear()
            dimfact_web._schema_config_by_context.update(
                {
                    "staging": {"source_schema": "raw_cdc", "schema": "stg"},
                    "dimension": {"source_schema": "stg", "schema": "dw"},
                    "fact": {"source_schema": "stg", "schema": "dw"},
                }
            )
            fact_vars = dimfact_web._build_dbt_vars("fact", req_source_schema="stg", req_schema="dw")
            self.assertEqual(fact_vars["raw_schema"], "raw_cdc")
            self.assertEqual(fact_vars["staging_schema"], "stg")
            self.assertEqual(fact_vars["dim_schema"], "dw")
            self.assertEqual(fact_vars["fact_schema"], "dw")
            self.assertEqual(dimfact_web._resolve_metadata_schema(), "pipeline_state")
        finally:
            dimfact_web._schema_config_by_context.clear()
            dimfact_web._schema_config_by_context.update(saved)

    def test_fact_snapshot_pipeline_does_not_force_nonexistent_loaded_at(self):
        from scripts.dwgen.validator.engine import ValidationEngine
        from scripts.dwgen.models import FactConfig

        gen = FactGenerator()
        sql, results = gen.generate_from_raw(
            fact_name="fact_test_audit",
            source_tables=["stg_raw_order_items", "stg_raw_orders"],
            grain_columns=["order_item_id"],
            measure_columns=["quantity", "line_total"],
            join_conditions=[
                {
                    "left_table": "stg_raw_order_items",
                    "right_table": "stg_raw_orders",
                    "join_type": "LEFT",
                    "conditions": [
                        {"type": "column", "left_column": "order_id", "right_column": "order_id"}
                    ],
                }
            ],
            event_date_column="updated_at",
            incremental=True,
            incremental_column="updated_at",
            incremental_strategy="delete+insert",
            staging_snapshot_pipeline=True,
            source_schema="stg",
            dimension_schema="dw",
            db_type="postgres",
        )
        self.assertFalse(
            ValidationEngine.has_fatal(results),
            f"Snapshot pipeline fact should not be blocked by FATAL rules: {results}",
        )
        self.assertNotIn('"_loaded_at"', sql)
        self.assertIn("delete+insert", sql)

        # Legacy CDC mode (staging_snapshot_pipeline=False) must still enforce IncrementalRequiresColumn.
        legacy_cfg = FactConfig(
            name="fact_legacy_cdc",
            grain_columns=["id"],
            source_tables=["raw_orders"],
            incremental=True,
            incremental_column="",
            staging_snapshot_pipeline=False,
        )
        legacy_results = ValidationEngine().validate_fact(legacy_cfg, {})
        self.assertTrue(
            any(r.rule_name == "IncrementalRequiresColumn" for r in legacy_results),
            f"Expected IncrementalRequiresColumn FATAL for legacy CDC mode, got: {legacy_results}",
        )


if __name__ == "__main__":
    unittest.main()
