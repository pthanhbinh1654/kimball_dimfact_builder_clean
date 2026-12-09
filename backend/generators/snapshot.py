"""Standard dbt Snapshot (SCD Type 2) SQL generator & file manager."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.adapters.dialects import quote_ident
from backend.security import validate_identifier


def snapshot_name_for(dim_name: str) -> str:
    bare = dim_name[4:] if dim_name.startswith("dim_") else dim_name
    return validate_identifier(f"snap_{bare}", "snapshot")


def build_snapshot_sql(
    *,
    dim_name: str,
    staging_model: str,
    business_keys: list[str],
    target_schema: str,
    db_type: str,
    strategy: str = "timestamp",
    updated_at_col: str = "",
    check_cols: list[str] | None = None,
    invalidate_hard_deletes: bool = True,
) -> dict[str, Any]:
    """Generate a standard dbt `{% snapshot %}` SQL file for SCD Type 2 tracking."""
    snap_name = snapshot_name_for(dim_name)
    validate_identifier(staging_model, "staging_model")
    validate_identifier(target_schema, "target_schema")
    bks = [validate_identifier(k, "khóa nghiệp vụ") for k in business_keys if k]
    if not bks:
        raise ValueError("SCD Type 2 cần ít nhất 1 cột Khóa nghiệp vụ (Business Key).")

    strat = "check" if strategy == "check" else "timestamp"
    if strat == "timestamp":
        if not updated_at_col:
            raise ValueError("Chiến lược SCD2 'timestamp' cần chọn cột ngày cập nhật (vd: updated_at).")
        validate_identifier(updated_at_col, "cột updated_at")

    cfg_lines = [
        f"        target_schema='{target_schema}',",
    ]
    if len(bks) == 1:
        cfg_lines.append(f"        unique_key='{bks[0]}',")
        select_body = f"select * from {{{{ ref('{staging_model}') }}}}"
    else:
        sk_inputs = ", ".join(f"'{k}'" for k in bks)
        q_uk = quote_ident("_snap_unique_key", db_type)
        cfg_lines.append("        unique_key='_snap_unique_key',")
        select_body = (
            "select\n"
            f"    {{{{ dbt_utils.generate_surrogate_key([{sk_inputs}]) }}}} as {q_uk},\n"
            "    *\n"
            f"from {{{{ ref('{staging_model}') }}}}"
        )

    cfg_lines.append(f"        strategy='{strat}',")
    if strat == "timestamp":
        cfg_lines.append(f"        updated_at='{updated_at_col}',")
    else:
        clean_checks = [validate_identifier(c, "cột theo dõi SCD2") for c in (check_cols or []) if c]
        if clean_checks:
            cols_lit = ", ".join(f"'{c}'" for c in clean_checks)
            cfg_lines.append(f"        check_cols=[{cols_lit}],")
        else:
            cfg_lines.append("        check_cols='all',")
    cfg_lines.append(f"        invalidate_hard_deletes={'True' if invalidate_hard_deletes else 'False'}")

    sql = (
        f"{{% snapshot {snap_name} %}}\n\n"
        f"{{{{\n"
        f"    config(\n"
        f"{chr(10).join(cfg_lines)}\n"
        f"    )\n"
        f"}}}}\n\n"
        f"{select_body}\n\n"
        f"{{% endsnapshot %}}\n"
    )
    return {
        "snapshot_name": snap_name,
        "strategy": strat,
        "updated_at": updated_at_col if strat == "timestamp" else "",
        "unique_keys": bks,
        "sql": sql,
    }


def save_snapshot_model(project_dir: Path, snapshot_name: str, sql: str) -> str:
    validate_identifier(snapshot_name, "snapshot")
    snap_path = project_dir / "snapshots" / f"{snapshot_name}.sql"
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    snap_path.write_text(sql, encoding="utf-8")
    return f"snapshots/{snapshot_name}.sql"


def remove_snapshot_if_exists(project_dir: Path, dim_name: str) -> None:
    snap_name = snapshot_name_for(dim_name)
    snap_path = project_dir / "snapshots" / f"{snap_name}.sql"
    if snap_path.exists():
        snap_path.unlink()
