"""Real-time parser for `dbt build --no-use-colors` stdout lines."""

from __future__ import annotations

import re
from typing import Any

# Example dbt Core stdout lines:
# 14:01:02  1 of 9 START sql view model analytics_stg.stg_shop__customers ... [RUN]
# 14:01:02  1 of 9 OK created sql view model analytics_stg.stg_shop__customers ... [CREATE VIEW in 0.14s]
# 14:01:03  2 of 9 ERROR creating sql table model analytics_dw.dim_customers ... [ERROR in 0.12s]
# 14:01:04  3 of 9 START test unique_dim_customers_customers_sk ... [RUN]
# 14:01:04  3 of 9 PASS unique_dim_customers_customers_sk ... [PASS in 0.08s]
# 14:01:04  3 of 9 FAIL 2 unique_dim_customers_customers_sk ... [FAIL 2 in 0.09s]

_START_MODEL_RE = re.compile(
    r"\bSTART\s+(?:sql\s+(?:view|table|incremental)\s+model|snapshot)\s+(?:[\w\"`]+\.)?([\w]+)\b"
)
_DONE_MODEL_RE = re.compile(
    r"\b(OK\s+(?:created|snapshotted)|ERROR\s+(?:creating|snapshotting))\s+(?:sql\s+(?:view|table|incremental)\s+model|snapshot)\s+(?:[\w\"`]+\.)?([\w]+)\b.*?in\s+([0-9.]+)s"
)
_START_TEST_RE = re.compile(r"\bSTART\s+test\s+([\w]+)\b")
_DONE_TEST_RE = re.compile(
    r"\b(PASS|FAIL(?:\s+(\d+))?|ERROR)\s+([\w]+)\s+\.+\s+\[.*?in\s+([0-9.]+)s"
)


def parse_dbt_line(line: str) -> dict[str, Any] | None:
    """Parse a single line of dbt stdout into a structured live progress event."""
    text = (line or "").strip()
    if not text:
        return None

    m = _START_MODEL_RE.search(text)
    if m:
        return {"kind": "model", "event": "start", "name": m.group(1)}

    m = _DONE_MODEL_RE.search(text)
    if m:
        ok = m.group(1).startswith("OK")
        return {
            "kind": "model",
            "event": "done",
            "name": m.group(2),
            "status": "pass" if ok else "fail",
            "duration_sec": round(float(m.group(3)), 2),
        }

    m = _START_TEST_RE.search(text)
    if m:
        return {"kind": "test", "event": "start", "name": m.group(1)}

    m = _DONE_TEST_RE.search(text)
    if m:
        raw_status = m.group(1)
        ok = raw_status == "PASS"
        failures = int(m.group(2)) if m.group(2) else (0 if ok else 1)
        return {
            "kind": "test",
            "event": "done",
            "name": m.group(3),
            "status": "pass" if ok else "fail",
            "failures": failures,
            "duration_sec": round(float(m.group(4)), 2),
        }

    return None
