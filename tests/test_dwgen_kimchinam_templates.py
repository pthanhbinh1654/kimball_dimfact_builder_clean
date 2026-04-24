"""Contract checks: Kimchinam staging buffer + dim/fact template shape."""
from __future__ import annotations

import unittest
from pathlib import Path

_DEPLOY = Path(__file__).resolve().parent.parent


class TestKimchinamTemplates(unittest.TestCase):
    def test_staging_latest_event_buffer_and_current_state_branches(self):
        text = (_DEPLOY / "scripts/dwgen/templates/staging_latest.sql.j2").read_text(encoding="utf-8")
        self.assertIn("staging_row_semantics", text)
        self.assertIn("default('current_state')", text)
        self.assertIn("event_buffer' and use_snapshot_bootstrap", text)
        self.assertIn("use_cs", text)
        self.assertIn("from cleaned", text)
        self.assertIn("raw_source", text)
        # current_state: incremental raw + latest row per grain
        self.assertIn("cdc_state as", text)
        self.assertIn("cdc_bounds as", text)
        self.assertIn("_df_cdc_file_key", text)
        self.assertIn("bound_file_key", text)
        self.assertIn("source_data as", text)
        self.assertIn("ranked as", text)
        self.assertIn("deduped as", text)
        self.assertIn(".pipeline_state s", text)
        self.assertIn("incremental_strategy='delete+insert'", text)
        self.assertIn("create_pipeline_state()", text)
        self.assertIn("init_etl_metadata_schema()", text)
        self.assertIn("post_hook", text)
        self.assertIn("commit_pipeline_state_from_this()", text)
        self.assertIn("dimfact_pipeline_state_key_default_sql_literal()", text)
        # event_buffer: full CDC stream + optional snapshot
        self.assertIn("_ingest_rn", text)
        self.assertIn("for gc in grain_columns", text)
        self.assertNotIn("partition by rs.\"_ab_cdc_cursor\"", text)
        self.assertIn("cdc_data", text)
        self.assertIn("snapshot_data", text)
        self.assertIn("cdc_dedup", text)
        self.assertNotIn("not exists (select 1 from cdc_dedup)", text)
        self.assertIn("src.{{ q }}_ab_cdc_log_file{{ q }}", text)
        self.assertIn("src.{{ q }}_ab_cdc_log_pos{{ q }}", text)
        self.assertIn("dimfact_staging_snapshot_guard_model", text)
        self.assertIn("_dimfact_snap_guard", text)

    def test_etl_metadata_has_commit_pipeline_state_from_this(self):
        text = (_DEPLOY / "macros/etl_metadata.sql").read_text(encoding="utf-8")
        self.assertIn("{% macro commit_pipeline_state_from_this(state_pipeline_key=none) %}", text)
        self.assertIn("this.schema ~ '__' ~ this.identifier", text)
        self.assertIn("dimfact_commit_adhoc_pipeline_state", text)
        self.assertIn("dimfact_pipeline_state_key_default_sql_literal", text)
        self.assertIn("from {{ this }}", text)
        self.assertIn("on conflict (pipeline_name)", text)

    def test_dimension_uses_staging_buf_not_deduped_cte(self):
        text = (_DEPLOY / "scripts/dwgen/templates/dimension.sql.j2").read_text(encoding="utf-8")
        self.assertNotIn("_deduped", text)
        self.assertIn("stg_", text)
        self.assertIn("_buf", text)
        self.assertNotIn("staging_delta", text)
        self.assertNotIn("max(coalesce(t.", text)
        self.assertIn("lead(", text.lower())
        self.assertIn("use_pg_window_scd2", text)
        self.assertIn("is distinct from", text.lower())
        self.assertIn("s.hash_diff", text)
        self.assertIn("use_ref_for_staging", text)
        self.assertNotIn("run_query", text)

    def test_fact_reads_staging_buf_only(self):
        text = (_DEPLOY / "scripts/dwgen/templates/fact.sql.j2").read_text(encoding="utf-8")
        self.assertNotIn("_deduped", text)
        self.assertIn("stg_", text)
        self.assertIn("_buf", text)

    def test_fact_scd2_snapshot_joins_dim_is_current_without_event_date(self):
        text = (_DEPLOY / "scripts/dwgen/templates/fact.sql.j2").read_text(encoding="utf-8")
        self.assertIn("System-time join: luôn lấy current dimension", text)
        self.assertIn("is_current", text)
        self.assertIn("is_deleted", text)

    def test_fact_system_time_join_not_event_date_range(self):
        text = (_DEPLOY / "scripts/dwgen/templates/fact.sql.j2").read_text(encoding="utf-8")
        self.assertNotIn("is_scd2 and _has_evt", text)
        self.assertIn("System-time join", text)
        self.assertNotIn("cdc_updated_at", text)
        self.assertIn("dimfact_fact_disable_cdc_watermark", text)
        self.assertIn("Lexicographic", text)
        self.assertIn("__w2", text)
        self.assertIn("__fact_cdc_log_file", text)
        self.assertIn("is_deleted", text)
        self.assertIn("_inc_strategy", text)
        self.assertIn("cdc_log_file", text)
        self.assertIn("unique_key", text)

    def test_fact_snapshot_grain_dedup_and_identity_sk_single_grain(self):
        text = (_DEPLOY / "scripts/dwgen/templates/fact.sql.j2").read_text(encoding="utf-8")
        self.assertIn("_grain_dedup", text)
        self.assertIn("grain_dedup_rn", text)
        self.assertIn("row_number() over", text)
        self.assertIn("(grain_columns | length) == 1 and not _use_fact_cdc", text)


if __name__ == "__main__":
    unittest.main()
