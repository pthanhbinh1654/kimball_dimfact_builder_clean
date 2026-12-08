"""Unified async dbt build runner (native dbt CLI + automatic cross-DB DAG fallback)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import text

from backend.adapters.dialects import quote_ident, write_dbt_profile
from backend.config import app_state, get_dbt_profiles_dir, get_dbt_project_dir
from backend.security import sanitize_error, validate_identifier
from backend.services.dag_executor import run_dag_build


class RunManager:
    """Thread-safe manager tracking background build executions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._runs: dict[str, dict[str, Any]] = {}
        self._latest_id: str | None = None

    def start_build(self, select_models: list[str] | None = None) -> dict[str, Any]:
        engine = app_state.get_engine()
        conn = app_state.get_connection()
        if engine is None or conn is None:
            raise ValueError("Vui lòng kết nối cơ sở dữ liệu trước khi chạy pipeline.")

        clean_select = [validate_identifier(m, "model") for m in (select_models or []) if str(m).strip()]
        run_id = uuid.uuid4().hex[:10]
        record: dict[str, Any] = {
            "run_id": run_id,
            "status": "running",
            "db_type": conn["db_type"],
            "execution_mode": conn.get("execution_mode", "builtin_dag"),
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": None,
            "duration_sec": 0.0,
            "models": [],
            "tests": [],
            "logs": ["Đang khởi chạy pipeline..."],
            "error": None,
        }
        with self._lock:
            self._runs[run_id] = record
            self._latest_id = run_id

        thread = threading.Thread(
            target=self._execute_worker,
            args=(run_id, engine, dict(conn), clean_select),
            daemon=True,
        )
        thread.start()
        return dict(record)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._runs.get(run_id)
            return dict(rec) if rec else None

    def get_latest(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._latest_id:
                return None
            rec = self._runs.get(self._latest_id)
            return dict(rec) if rec else None

    def _update(self, run_id: str, patch: dict[str, Any]) -> None:
        with self._lock:
            if run_id in self._runs:
                self._runs[run_id].update(patch)

    def _execute_worker(
        self,
        run_id: str,
        engine: Any,
        conn: dict[str, Any],
        select_models: list[str],
    ) -> None:
        t0 = time.perf_counter()
        project_dir = get_dbt_project_dir()
        profiles_dir = get_dbt_profiles_dir()
        write_dbt_profile(profiles_dir, conn)

        try:
            dbt_bin = find_dbt_executable()
            use_native = bool(dbt_bin) and conn.get("execution_mode") == "native_dbt"
            if use_native and dbt_bin:
                outcome = _run_native_dbt_build(
                    dbt_bin=dbt_bin,
                    engine=engine,
                    conn=conn,
                    project_dir=project_dir,
                    profiles_dir=profiles_dir,
                    select_models=select_models,
                )
            else:
                outcome = run_dag_build(
                    engine=engine,
                    db_type=conn["db_type"],
                    project_dir=project_dir,
                    default_staging_schema=str(conn.get("staging_schema") or "analytics_stg"),
                    default_target_schema=str(conn.get("target_schema") or "analytics_dw"),
                    select_models=select_models or None,
                )

            dur = round(time.perf_counter() - t0, 2)
            self._update(
                run_id,
                {
                    **outcome,
                    "duration_sec": dur,
                    "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            )
        except Exception as exc:
            dur = round(time.perf_counter() - t0, 2)
            self._update(
                run_id,
                {
                    "status": "failed",
                    "duration_sec": dur,
                    "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "error": sanitize_error(exc),
                    "logs": [f"Lỗi thực thi: {sanitize_error(exc)}"],
                },
            )


run_manager = RunManager()


def find_dbt_executable() -> str | None:
    venv_dir = Path(sys.executable).resolve().parent
    for name in ("dbt.exe", "dbt.EXE", "dbt"):
        cand = venv_dir / name
        if cand.exists():
            return str(cand)
    return shutil.which("dbt")


def _run_native_dbt_build(
    *,
    dbt_bin: str,
    engine: Any,
    conn: dict[str, Any],
    project_dir: Path,
    profiles_dir: Path,
    select_models: list[str],
) -> dict[str, Any]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["DBT_PROFILES_DIR"] = str(profiles_dir)
    venv_bin = str(Path(sys.executable).resolve().parent)
    env["PATH"] = venv_bin + os.pathsep + env.get("PATH", "")

    # Install dbt_utils once if missing.
    if not (project_dir / "dbt_packages" / "dbt_utils").exists():
        subprocess.run(
            [dbt_bin, "deps", "--project-dir", str(project_dir), "--profiles-dir", str(profiles_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=120,
        )

    cmd = [
        dbt_bin,
        "build",
        "--project-dir",
        str(project_dir),
        "--profiles-dir",
        str(profiles_dir),
        "--no-use-colors",
    ]
    if select_models:
        cmd.extend(["--select", *[f"+{m}" for m in select_models]])

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=300,
    )
    raw_logs = [ln for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
    models_out, tests_out = _parse_dbt_artifacts(project_dir, engine, conn)
    any_fail = proc.returncode != 0 or any(m["status"] == "fail" for m in models_out) or any(
        t["status"] == "fail" for t in tests_out
    )
    return {
        "status": "failed" if any_fail else "success",
        "execution_mode": "native_dbt",
        "models": models_out,
        "tests": tests_out,
        "logs": raw_logs[-80:],
        "error": None if not any_fail else _extract_error_hint(raw_logs),
    }


def _parse_dbt_artifacts(project_dir: Path, engine: Any, conn: dict[str, Any]) -> tuple[list[dict], list[dict]]:
    rr_path = project_dir / "target" / "run_results.json"
    mf_path = project_dir / "target" / "manifest.json"
    if not rr_path.exists():
        return [], []

    rr = json.loads(rr_path.read_text(encoding="utf-8"))
    mf_nodes = (json.loads(mf_path.read_text(encoding="utf-8")).get("nodes") or {}) if mf_path.exists() else {}
    models_out: list[dict[str, Any]] = []
    tests_out: list[dict[str, Any]] = []

    for res in rr.get("results", []) or []:
        uid = str(res.get("unique_id") or "")
        status_raw = str(res.get("status") or "").lower()
        ok = status_raw in ("success", "pass")
        dur = round(float(res.get("execution_time") or 0.0), 2)
        node = mf_nodes.get(uid, {})
        name = str(node.get("name") or uid.split(".")[-1])

        if uid.startswith("model."):
            schema = str(node.get("schema") or conn.get("target_schema") or "analytics_dw")
            mat = str((node.get("config") or {}).get("materialized") or "view")
            layer = "staging" if "/staging/" in str(node.get("path") or "").replace("\\", "/") or name.startswith("stg_") else "marts"
            row_count = _safe_count(engine, conn["db_type"], schema, name) if ok else None
            models_out.append(
                {
                    "name": name,
                    "layer": layer,
                    "schema": schema,
                    "materialized": mat,
                    "status": "pass" if ok else "fail",
                    "duration_sec": dur,
                    "row_count": row_count,
                    "error": None if ok else str(res.get("message") or "Lỗi chạy model"),
                }
            )
        elif uid.startswith("test."):
            tests_out.append(
                {
                    "name": name,
                    "status": "pass" if ok else "fail",
                    "failures": int(res.get("failures") or (0 if ok else 1)),
                    "duration_sec": dur,
                    "error": None if ok else str(res.get("message") or "Test không đạt"),
                }
            )
    return models_out, tests_out


def _safe_count(engine: Any, db_type: str, schema: str, table: str) -> int | None:
    try:
        fqn = f"{quote_ident(schema, db_type)}.{quote_ident(table, db_type)}"
        with engine.connect() as c:
            val = c.execute(text(f"SELECT COUNT(*) FROM {fqn}")).scalar()
            return int(val or 0)
    except Exception:
        return None


def _extract_error_hint(lines: list[str]) -> str:
    for ln in reversed(lines):
        if "error" in ln.lower() or "fail" in ln.lower():
            return ln[:240]
    return "Pipeline kết thúc với lỗi. Bấm 'Xem log chi tiết' để kiểm tra."
