"""Security utilities: identifier validation, path confinement, and error scrubbing."""

from __future__ import annotations

import re
from pathlib import Path

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_URL_CRED_RE = re.compile(r"://([^:/@\s]+):([^@\s]+)@")


def validate_identifier(name: str, label: str = "identifier") -> str:
    """Validate a SQL / dbt identifier against a strict allowlist."""
    val = (name or "").strip()
    if not val or not _IDENT_RE.match(val):
        raise ValueError(
            f"Tên {label} '{name}' không hợp lệ. Chỉ dùng chữ cái, số và dấu gạch dưới (_), bắt đầu bằng chữ cái hoặc _."
        )
    return val


def safe_resolve_path(base_dir: Path, relative_path: str) -> Path:
    """Resolve a path strictly confined inside base_dir (blocks path traversal)."""
    if not relative_path or "\x00" in relative_path:
        raise ValueError("Đường dẫn tệp không hợp lệ.")
    base = base_dir.resolve()
    target = (base / relative_path).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError("Truy cập ngoài phạm vi thư mục dự án bị từ chối.") from exc
    return target


def to_snake_case(name: str) -> str:
    """Convert CamelCase / PascalCase / spaced names into clean SQL snake_case."""
    raw = (name or "").strip()
    if not raw:
        return "col"
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", raw)
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1)
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", s2).strip("_").lower()
    if not cleaned:
        return "col"
    if cleaned[0].isdigit():
        cleaned = f"c_{cleaned}"
    return cleaned[:64]


def sanitize_error(exc: Exception | str) -> str:
    """Strip embedded database passwords from error messages before returning to UI."""
    text = str(exc)
    return _URL_CRED_RE.sub(r"://\1:***@", text)


def safe_sql_literal(value: str) -> str:
    """Escape a string value into a safe SQL single-quoted literal."""
    raw = str(value)
    if "\x00" in raw or ";" in raw:
        raise ValueError("Giá trị điều kiện hằng số không hợp lệ.")
    escaped = raw.replace("\\", "\\\\").replace("'", "''")
    return f"'{escaped}'"
