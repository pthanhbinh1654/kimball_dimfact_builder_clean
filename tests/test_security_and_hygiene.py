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


if __name__ == "__main__":
    unittest.main()
