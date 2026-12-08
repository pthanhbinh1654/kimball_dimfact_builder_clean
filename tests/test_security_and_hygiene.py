"""Security, hygiene, and safe-defaults regression tests for Dimfact."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"


class TestSecurityAndHygiene(unittest.TestCase):
    def test_no_personal_paths_or_cursor_debug_log_in_scripts(self):
        forbidden = [
            re.compile(r"/home/[A-Za-z0-9._-]+/"),
            re.compile(r"\.cursor[/\\]debug\.log"),
            re.compile(r"def _agent_debug_log\b"),
        ]
        for py_file in SCRIPTS_DIR.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8", errors="ignore")
            for pat in forbidden:
                self.assertIsNone(
                    pat.search(text),
                    f"Forbidden pattern {pat.pattern!r} found in {py_file.relative_to(PROJECT_ROOT)}",
                )

    def test_no_unused_templatehtml_bloat(self):
        self.assertFalse((PROJECT_ROOT / "templatehtml").exists())

    def test_mysql_cleanup_requires_explicit_config_without_hardcoded_creds(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("MYSQL_")}
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "mysql_cleanup.py")],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("MYSQL_USER", proc.stderr)

    def test_dimfact_web_safe_bind_and_debug_defaults(self):
        web_text = (SCRIPTS_DIR / "dimfact_web.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"app\.run\([^)]*debug\s*=\s*True", web_text))
        self.assertIn('os.environ.get("DIMFACT_HOST", "127.0.0.1")', web_text)
        self.assertIn("DIMFACT_ALLOW_UNSAFE_DEBUG", web_text)

    def test_dimfact_web_imports_and_status_endpoint_when_flask_available(self):
        try:
            import flask  # noqa: F401
        except ImportError:
            self.skipTest("flask not installed in current interpreter")

        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        import dimfact_web  # type: ignore

        client = dimfact_web.app.test_client()
        resp = client.get("/api/connection/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("connected", data)

        # Path traversal & invalid rerun id must be rejected cleanly (no 500)
        resp_rerun = client.post("/api/pipeline/rerun-failed/nonexistent-id")
        self.assertEqual(resp_rerun.status_code, 404)

        # Unknown /api/* must return JSON 404 (never HTML or 500)
        resp_unknown_api = client.get("/api/non-existent-endpoint")
        self.assertEqual(resp_unknown_api.status_code, 404)
        self.assertIsInstance(resp_unknown_api.get_json(), dict)
        self.assertIn("error", resp_unknown_api.get_json())

        # Static route must not expose raw web/package.json outside web/dist
        resp_pkg = client.get("/package.json")
        self.assertNotIn(b'"devDependencies"', resp_pkg.data)

        # Path traversal on model delete must be rejected safely
        resp_del = client.post(
            "/api/models/files/delete",
            json={"path": "../../scripts/dimfact_web.py"},
        )
        self.assertIn(resp_del.status_code, (400, 403, 404))
        self.assertTrue((SCRIPTS_DIR / "dimfact_web.py").exists())

        # Governance & Pipeline read endpoints work without DB connection
        for endpoint in (
            "/api/lineage",
            "/api/model-graph",
            "/api/semantic/registry",
            "/api/metadata",
        ):
            r = client.get(endpoint)
            self.assertEqual(r.status_code, 200, f"{endpoint} returned {r.status_code}")
            self.assertIsInstance(r.get_json(), dict)

        # P0-2: Path traversal blocked on browse, connect(config_file), write-and-run
        self.assertEqual(client.get("/api/browse?path=..").status_code, 400)
        self.assertEqual(
            client.post("/api/connect", json={"config_file": "../dbt_project.yml"}).status_code,
            400,
        )
        self.assertEqual(
            client.post(
                "/api/dbt/write-and-run",
                json={"kind": "dimension", "name": "../../evil_model", "sql": "select 1"},
            ).status_code,
            400,
        )

        # P0-3: dbt CLI command/flag injection blocked on /api/pipeline/run & /api/dbt/run-sql
        for bad_cmd in (
            "dbt run-operation evil_macro",
            "dbt run --profiles-dir /tmp/evil",
            "dbt run --project-dir /tmp/evil",
            "dbt run --select ../secret",
            "dbt run; whoami",
        ):
            r_bad = client.post("/api/pipeline/run", json={"command": bad_cmd})
            self.assertEqual(r_bad.status_code, 400, f"Expected 400 for {bad_cmd!r}, got {r_bad.status_code}")

        self.assertEqual(
            client.post(
                "/api/dbt/run-sql",
                json={"sql_text": "select 1", "input_schema": "--evil-flag"},
            ).status_code,
            400,
        )

        # P0-1: Valid pipeline command returns non-null run_id, starts bg thread, and finishes cleanly
        import time as _time
        from unittest.mock import patch

        with patch.object(dimfact_web, "_run_command_live", return_value=(0, "Done. PASS=1 WARN=0 ERROR=0")):
            r_pipe = client.post("/api/pipeline/run", json={"command": "dbt ls"})
            self.assertEqual(r_pipe.status_code, 200)
            pipe_data = r_pipe.get_json() or {}
            run_id = pipe_data.get("run_id")
            self.assertTrue(run_id, "Expected non-null run_id from /api/pipeline/run")
            status = "running"
            for _ in range(50):
                log_resp = client.get(f"/api/pipeline/logs/{run_id}")
                self.assertEqual(log_resp.status_code, 200)
                status = (log_resp.get_json() or {}).get("status", "")
                if status != "running":
                    break
                _time.sleep(0.05)
            self.assertEqual(status, "done")

        # P0-4: _safe_sql_literal escapes both backslashes and single quotes
        self.assertEqual(dimfact_web._safe_sql_literal("a\\'b"), "a\\\\''b")

    def test_fact_hash_sk_preserves_orphan_facts(self):
        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        from dwgen.generator.fact import FactGenerator

        sql, _ = FactGenerator().generate_from_raw(
            fact_name="fact_sales",
            source_tables=["stg_raw_orders"],
            grain_columns=["order_id"],
            measure_columns=["total_amount"],
            dimension_mappings=[
                {
                    "dim_name": "dim_customers",
                    "dim_sk_column": "sk_customers",
                    "dim_lookup_column": "customer_id_nk",
                    "source_column": "customer_id",
                    "sk_strategy": "hash",
                    "is_scd2": True,
                }
            ],
            dimension_schema="dw",
            source_schema="stg",
            staging_snapshot_pipeline=True,
            db_type="postgres",
        )
        self.assertIn("cast('ffffffffffffffffffffffffffffffff' as varchar)", sql)
        self.assertNotIn("<> cast('ffffffffffffffffffffffffffffffff'", sql)


if __name__ == "__main__":
    unittest.main()
