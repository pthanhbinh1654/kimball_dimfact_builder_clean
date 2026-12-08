"""Unified async dbt build runner with real-time per-model progress streaming."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import text

from backend.adapters.dialects import quote_ident, write_dbt_profile
from backend.config import app_state, get_dbt_profiles_dir, get_dbt_project_dir
from backend.security import sanitize_error, validate_identifier
from backend.services.dag_executor import plan_execution_order, run_dag_build
from backend.services.dbt_stream_parser import parse_dbt_line


class RunManager:
    """Thread-safe manager tracking background build executions with live step updates."""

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
        project_dir = get_dbt_project_dir()
        queued = plan_execution_order(
            project_dir=project_dir,
            default_staging_schema=str(conn.get("staging_schema") or "analytics_stg"),
            default_target_schema=str(conn.get("target_schema") or "analytics_dw"),
            select_models=clean_select or None,
        )
        run_id = uuid.uuid4().hex[:10]
        record: dict[str, Any] = {
            "run_id": run_id,
            "status": "running",
            "db_type": conn["db_type"],
            "execution_mode": conn.get("execution_mode", "builtin_dag"),
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": None,
            "duration_sec": 0.0,
            "progress": {
                "completed": 0,
                "total": len(queued),
                "percent": 0,
                "current_item": "Đang khởi tạo pipeline...",
            },
            "models": queued,
            "tests": [],
            "logs": [f"Đã lên hàng đợi {len(queued)} mô hình..."],
            "error": None,
        }
        with self._lock:
            self._runs[run_id] = record
            self._latest_id = run_id

        thread = threading.Thread(
            target=self._execute_worker,
            args=(run_id, engine, dict(conn), project_dir, get_dbt_profiles_dir(), clean_select),
            daemon=True,
        )
        thread.start()
        return copy.deepcopy(record)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._runs.get(run_id)
            return copy.deepcopy(rec) if rec else None

    def get_latest(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._latest_id:
                return None
            rec = self._runs.get(self._latest_id)
            return copy.deepcopy(rec) if rec else None

    def _apply_live_event(self, run_id: str, ev: dict[str, Any], started_t0: float) -> None:
        with self._lock:
            rec = self._runs.get(run_id)
            if not rec:
                return
            rec["duration_sec"] = round(time.perf_counter() - started_t0, 1)
            if ev.get("log"):
                rec["logs"].append(str(ev["log"]))
                rec["logs"] = rec["logs"][-120:]

            kind = ev.get("kind")
            event = ev.get("event")
            name = str(ev.get("name") or "")

            if kind == "model":
                target = next((m for m in rec["models"] if m["name"] == name), None)
                if event == "start":
                    if target:
                        target["status"] = "running"
                    rec["progress"]["current_item"] = f"Đang xây bảng: {name}"
                elif event == "done":
                    if target:
                        target["status"] = ev.get("status", "pass")
                        target["duration_sec"] = ev.get("duration_sec", 0.0)
                        if "row_count" in ev:
                            target["row_count"] = ev["row_count"]
                        if ev.get("error"):
                            target["error"] = ev["error"]
                    done_count = sum(1 for m in rec["models"] if m["status"] in ("pass", "fail"))
                    total = max(1, len(rec["models"]))
                    rec["progress"]["completed"] = done_count
                    rec["progress"]["total"] = len(rec["models"])
                    rec["progress"]["percent"] = min(99, round((done_count / total) * 100))
                    rec["progress"]["current_item"] = f"Xong {name} ({done_count}/{len(rec['models'])})"
            elif kind == "test":
                if event == "start":
                    rec["progress"]["current_item"] = f"Đang kiểm tra: {name}"
                elif event == "done":
                    rec["tests"].append(
                        {
                            "name": name,
                            "status": ev.get("status", "pass"),
                            "failures": ev.get("failures", 0),
                            "duration_sec": ev.get("duration_sec", 0.0),
                            "error": ev.get("error"),
                        }
                    )

    def _finish(self, run_id: str, patch: dict[str, Any]) -> None:
        with self._lock:
            rec = self._runs.get(run_id)
            if not rec:
                return
            rec.update(patch)
            total = len(rec.get("models") or [])
            done_count = sum(1 for m in (rec.get("models") or []) if m.get("status") in ("pass", "fail"))
            rec["progress"] = {
                "completed": done_count,
                "total": total,
                "percent": 100 if rec.get("status") == "success" else round((done_count / max(1, total)) * 100),
                "current_item": "Hoàn tất!" if rec.get("status") == "success" else "Kết thúc có lỗi",
            }

    def _execute_worker(
        self,
        run_id: str,
        engine: Any,
        conn: dict[str, Any],
        project_dir: Path,
        profiles_dir: Path,
        select_models: list[str],
    ) -> None:
        t0 = time.perf_counter()
        write_dbt_profile(profiles_dir, conn)
        on_event = lambda ev: self._apply_live_event(run_id, ev, t0)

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
                    on_event=on_event,
                )
            else:
                outcome = run_dag_build(
                    engine=engine,
                    db_type=conn["db_type"],
                    project_dir=project_dir,
                    default_staging_schema=str(conn.get("staging_schema") or "analytics_stg"),
                    default_target_schema=str(conn.get("target_schema") or "analytics_dw"),
                    select_models=select_models or None,
                    on_event=on_event,
                )
            self._finish(
                run_id,
                {
                    **outcome,
                    "duration_sec": round(time.perf_counter() - t0, 2),
                    "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            )
        except Exception as exc:
            self._finish(
                run_id,
                {
                    "status": "failed",
                    "duration_sec": round(time.perf_counter() - t0, 2),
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
    on_event: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["DBT_PROFILES_DIR"] = str(profiles_dir)
    env["PATH"] = str(Path(sys.executable).resolve().parent) + os.pathsep + env.get("PATH", "")

    if not (project_dir / "dbt_packages" / "dbt_utils").exists():
        subprocess.run(
            [dbt_bin, "deps", "--project-dir", str(project_dir), "--profiles-dir", str(profiles_dir)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
        )

    cmd = [dbt_bin, "build", "--project-dir", str(project_dir), "--profiles-dir", str(profiles_dir), "--no-use-colors"]
    if select_models:
        cmd.extend(["--select", *[f"+{m}" for m in select_models]])

    raw_logs: list[str] = []
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        clean = line.rstrip()
        if not clean:
            continue
        raw_logs.append(clean)
        parsed = parse_dbt_line(clean)
        if parsed:
            on_event({**parsed, "log": clean})
        else:
            on_event({"kind": "log", "log": clean})
    proc.wait(timeout=300)

    models_out, tests_out = _parse_dbt_artifacts(project_dir, engine, conn)
    any_fail = proc.returncode != 0 or any(m["status"] == "fail" for m in models_out) or any(
        t["status"] == "fail" for t in tests_out
    )
    return {
        "status": "failed" if any_fail else "success",
        "execution_mode": "native_dbt",
        "models": models_out,
        "tests": tests_out,
        "logs": raw_logs[-100:],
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
        ok = str(res.get("status") or "").lower() in ("success", "pass")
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
                    "name": name, "layer": layer, "schema": schema, "materialized": mat,
                    "status": "pass" if ok else "fail", "duration_sec": dur,
                    "row_count": row_count, "error": None if ok else str(res.get("message") or "Lỗi chạy model"),
                }
            )
        elif uid.startswith("test."):
            tests_out.append(
                {
                    "name": name, "status": "pass" if ok else "fail",
                    "failures": int(res.get("failures") or (0 if ok else 1)),
                    "duration_sec": dur, "error": None if ok else str(res.get("message") or "Test không đạt"),
                }
            )
    return models_out, tests_out


def _safe_count(engine: Any, db_type: str, schema: str, table: str) -> int | None:
    try:
        fqn = f"{quote_ident(schema, db_type)}.{quote_ident(table, db_type)}"
        with engine.connect() as c:
            return int(c.execute(text(f"SELECT COUNT(*) FROM {fqn}")).scalar() or 0)
    except Exception:
        return None


def _extract_error_hint(lines: list[str]) -> str:
    for ln in reversed(lines):
        if "error" in ln.lower() or "fail" in ln.lower():
            return ln[:240]
    return "Pipeline kết thúc với lỗi. Bấm 'Xem log chi tiết' để kiểm tra."
