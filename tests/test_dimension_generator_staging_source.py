"""Regression: dimension reads persisted staging via source(), not ref(stg_*)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_DEPLOY = Path(__file__).resolve().parent.parent
_SCRIPTS = _DEPLOY / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from dwgen.generator.dimension import DimensionGenerator  # noqa: E402


class TestDimensionStagingRead(unittest.TestCase):
    def test_dim_name_suffix_does_not_force_ref_to_missing_stg_model(self) -> None:
        """Saving dim as dim_*_new while staging model stays stg_cfla_phong_2 must compile."""
        gen = DimensionGenerator()
        sql, results = gen.generate_from_raw(
            dim_name="dim_cfla_phong_2_new",
            source_tables=["stg_cfla_phong_2"],
            all_columns=[("phongId", "int"), ("modifiedDate", "timestamp")],
            natural_key="phongId",
            scd_type=2,
            source_name="staging",
            change_timestamp_column="modifiedDate",
        )
        fatals = [r for r in results if r.severity.value == "fatal"]
        self.assertEqual(len(fatals), 0, msg=getattr(fatals[0], "message", "") if fatals else "")
        self.assertIn("source('staging', 'stg_cfla_phong_2')", sql)
        self.assertNotIn("ref('stg_", sql)

    def test_stale_column_source_alias_single_source_normalized(self) -> None:
        """Wrong table alias in column_sources is aligned to raw_tables[0] for one staging table."""
        gen = DimensionGenerator()
        sql, results = gen.generate_from_raw(
            dim_name="dim_cfla_phong_2_new",
            source_tables=["stg_cfla_phong_2"],
            all_columns=[("phongId", "int"), ("modifiedDate", "timestamp")],
            column_sources=[
                ("phongId", "cfla_phong_2_new", "phongId"),
                ("modifiedDate", "cfla_phong_2_new", "modifiedDate"),
            ],
            natural_key="phongId",
            scd_type=2,
            source_name="staging",
            change_timestamp_column="modifiedDate",
            source_ref_map={"cfla_phong_2_new": "stg_cfla_phong_2"},
        )
        fatals = [r for r in results if r.severity.value == "fatal"]
        self.assertEqual(len(fatals), 0, msg=getattr(fatals[0], "message", "") if fatals else "")
        self.assertIn("cfla_phong_2.\"phongId\"", sql)
        self.assertNotIn("cfla_phong_2_new.\"phongId\"", sql)


if __name__ == "__main__":
    unittest.main()
