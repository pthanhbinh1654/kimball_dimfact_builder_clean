#!/usr/bin/env python3
"""
Simple SQL runner for Dimfact.

Usage:
  python scripts/sql_runner.py path/to/file.sql
  python scripts/sql_runner.py -    # đọc SQL từ stdin
"""

from __future__ import annotations
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import yaml

from dimfact_service import DbConfig, DatabaseService, load_config_from_file


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _load_project_schema_vars(root: Path) -> dict[str, str]:
    """Read central schema vars from dbt_project.yml with safe defaults."""
    defaults = {
        "raw_schema": "raw",
        "staging_schema": "staging",
        "dim_schema": "dim",
        "fact_schema": "fact",
    }
    try:
        project = yaml.safe_load((root / "dbt_project.yml").read_text(encoding="utf-8")) or {}
        vars_obj = project.get("vars") if isinstance(project, dict) else {}
        if isinstance(vars_obj, dict):
            for k in list(defaults.keys()):
                v = vars_obj.get(k)
                if isinstance(v, str) and v.strip():
                    defaults[k] = v.strip()
            # backward-compat legacy vars only when new keys are absent
            in_s = vars_obj.get("input_schema")
            out_s = vars_obj.get("output_schema")
            if (not vars_obj.get("staging_schema")) and isinstance(in_s, str) and in_s.strip():
                defaults["staging_schema"] = in_s.strip()
            if (not vars_obj.get("dim_schema")) and isinstance(out_s, str) and out_s.strip():
                defaults["dim_schema"] = out_s.strip()
    except Exception:
        pass
    return defaults


def _load_db_config(config_path: str | None = None) -> DbConfig:
    """
    Đọc cấu hình DB từ db_config.yml (hoặc file bạn chỉ định).
    Mặc định dùng config/db_config.yml giống web.
    """
    root = _project_root()
    default_cfg = root / "config" / "db_config.yml"
    cfg_path = Path(config_path) if config_path else default_cfg
    if not cfg_path.exists():
        print(f"[ERROR] Không tìm thấy file cấu hình DB: {cfg_path}", file=sys.stderr)
        sys.exit(1)
    return load_config_from_file(str(cfg_path))


def _read_sql_from_file(path: str) -> str:
    p = Path(path)
    if not p.exists():
        print(f"[ERROR] File SQL không tồn tại: {p}", file=sys.stderr)
        sys.exit(1)
    return p.read_text(encoding="utf-8")


def _read_sql_from_stdin() -> str:
    print("Nhập/paste SQL, kết thúc bằng Ctrl+D (Linux/macOS) hoặc Ctrl+Z rồi Enter (Windows):", file=sys.stderr)
    data = sys.stdin.read()
    return data


def _build_temp_profile(cfg: DbConfig) -> tempfile.TemporaryDirectory:
    """
    Tạo profiles.yml tạm cho dbt, dùng cùng DbConfig với web.
    """
    tmp_dir = tempfile.TemporaryDirectory(prefix="dimfact_dbt_profile_")
    profile_path = Path(tmp_dir.name) / "profiles.yml"

    dev_cfg: dict = {}
    if cfg.dbtype == "mysql":
        dev_cfg = {
            "type": "mysql",
            "server": cfg.host,
            "port": cfg.port,
            "username": cfg.user,
            "password": cfg.password,
            "schema": cfg.schema or cfg.database,
            "threads": 1,
        }
    elif cfg.dbtype == "postgres":
        dev_cfg = {
            "type": "postgres",
            "host": cfg.host,
            "port": cfg.port,
            "user": cfg.user,
            "password": cfg.password,
            "dbname": cfg.database,
            "schema": cfg.schema,
            "threads": 4,
        }
    else:
        dev_cfg = {
            "type": cfg.dbtype,
            "host": cfg.host,
            "port": cfg.port,
            "user": cfg.user,
            "password": cfg.password,
            "dbname": cfg.database,
            "schema": cfg.schema,
            "threads": 4,
        }

    profile = {"dimfact_profile": {"target": "dev", "outputs": {"dev": dev_cfg}}}
    profile_path.write_text(yaml.dump(profile, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return tmp_dir


def _infer_adhoc_relation_alias(sql_text: str, stems: set[str] | None = None) -> str | None:
    """
    Nếu SQL chỉ tham chiếu đúng một model (ref) hoặc một bảng source (source name thứ 2),
    dùng tên đó làm alias bảng vật lý — tránh w_xxx__adhoc_abc trong DB khi chạy runner.
    """
    # -- dimfact-runner-alias: stg_cfla_phong_2
    m = re.search(r"(?im)^\s*--\s*dimfact-runner-alias:\s*([a-zA-Z0-9_]+)\s*$", sql_text)
    if m:
        return m.group(1).strip()
    # {{ ref('stg_cfla_phong_2') }} hoặc ref("x")
    refs = re.findall(
        r"""(?i)\bref\s*\(\s*['"]([a-zA-Z_][a-zA-Z0-9_]*)['"]\s*\)""",
        sql_text,
    )
    uniq_ref = list(dict.fromkeys(refs))
    if len(uniq_ref) == 1:
        return uniq_ref[0]
    # dimfact_input_table('raw_table') — align alias with models/staging/stg_<raw_table>.sql
    macro_tbls = re.findall(
        r"""(?i)\bdimfact_input_table\s*\(\s*['"]([a-zA-Z_][a-zA-Z0-9_]*)['"]\s*\)""",
        sql_text,
    )
    uniq_macro = list(dict.fromkeys(macro_tbls))
    if len(uniq_macro) == 1:
        t = uniq_macro[0]
        if stems is not None:
            stg = f"stg_{t}"
            if stg in stems:
                return stg
            if t in stems:
                return t
        return f"stg_{t}"
    # source('staging', 'stg_...') / source("temp", "cfla_phong_2")
    src_tables = re.findall(
        r"""(?i)\bsource\s*\(\s*['"]([^'"]+)['"]\s*,\s*['"]([a-zA-Z_][a-zA-Z0-9_]*)['"]\s*\)""",
        sql_text,
    )
    if not src_tables:
        return None
    uniq_pairs = list(dict.fromkeys(src_tables))
    if len(uniq_pairs) != 1:
        return None
    src_name, tbl = uniq_pairs[0]
    tbl_l = tbl.lower()
    # Landing temp/raw thường map sang bảng staging stg_<raw_table>
    if src_name.strip().lower() == "temp" and not tbl_l.startswith("stg_"):
        return f"stg_{tbl}"
    return tbl


def _project_model_name_stems(project_root: Path) -> set[str]:
    """Tên model dbt (stem file .sql) — không gồm .runtime; dùng phát hiện trùng relation."""
    out: set[str] = set()
    models = project_root / "models"
    if not models.is_dir():
        return out
    for path in models.rglob("*.sql"):
        if ".runtime" in path.parts:
            continue
        stem = path.stem
        if stem:
            out.add(stem)
    return out


def _disambiguate_runner_table_alias(
    candidate: str,
    project_root: Path,
    batch_id: str | None,
    relation_mode: str = "safe",
    stems: set[str] | None = None,
) -> tuple[str, bool]:
    """
    Nếu alias trùng stem model .sql đã có trong project → dbt có thể lỗi duplicate relation.

    relation_mode:
      - safe: thêm hậu tố __adhoc_<ngẫu nhiên> (mặc định).
      - overwrite: giữ nguyên alias (ghi đè cùng tên bảng với model; có thể lỗi duplicate nếu dbt không cho).
      - append: thêm hậu tố cố định __adhoc_paste (cùng bảng mỗi lần chạy, materialized table = ghi đè nội dung bảng phụ).
    """
    c = candidate.strip()
    if not c:
        return c, False
    stems = stems if stems is not None else _project_model_name_stems(project_root)
    if c not in stems:
        return c, False
    mode = (relation_mode or "safe").strip().lower()
    if mode == "overwrite":
        return c, False
    if mode == "append":
        return f"{c}__adhoc_paste", True
    # safe
    tag = (batch_id or uuid4().hex).strip() or uuid4().hex[:8]
    tag = re.sub(r"[^a-zA-Z0-9_]", "_", tag)[:16]
    return f"{c}__adhoc_{tag}", True


def _run_with_dbt(
    sql_text: str,
    cfg: DbConfig | None,
    input_schema_override: str | None = None,
    output_schema_override: str | None = None,
    table_name_override: str | None = None,
    relation_mode: str = "safe",
) -> None:
    """
    Thực thi SQL bằng dbt:
    - Ghi SQL thành 1 model tạm trong models/.runtime/adhoc_*.sql
    - Chạy `dbt run --select <model_name>` với profile tạm sinh từ db_config.yml
    """
    root = _project_root()
    runtime_dir = root / "models" / ".runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)

    model_name = f"adhoc_{uuid4().hex[:8]}"
    model_path = runtime_dir / f"{model_name}.sql"

    # CLI default: follow central dbt_project.yml vars.
    project_schemas = _load_project_schema_vars(root)
    raw_schema = project_schemas["raw_schema"]
    staging_schema = input_schema_override or project_schemas["staging_schema"]
    dim_schema = output_schema_override or project_schemas["dim_schema"]
    fact_schema = project_schemas["fact_schema"]
    input_schema = staging_schema
    output_schema = dim_schema

    stems = _project_model_name_stems(root)
    inferred_alias = _infer_adhoc_relation_alias(sql_text, stems=stems)
    raw_alias = (table_name_override or "").strip() or inferred_alias
    effective_alias, alias_renamed = _disambiguate_runner_table_alias(
        raw_alias or "",
        root,
        None,
        relation_mode=relation_mode,
        stems=stems,
    )
    safe_alias = (effective_alias or "").replace("'", "''")
    safe_out_schema = (output_schema or "").replace("'", "''")

    # Bọc SQL bằng config:
    # - materialized='table'
    # - schema = output_schema (luôn gắn khi có — tránh .runtime model rơi sai schema)
    # - alias = tên bảng DB (ưu tiên --table-name, không thì suy từ ref()/source() đơn)
    cfg_parts: list[str] = ["materialized='table'"]
    if safe_out_schema:
        cfg_parts.append(f"schema='{safe_out_schema}'")
    if safe_alias:
        cfg_parts.append(f"alias='{safe_alias}'")
    cfg_expr = ", ".join(cfg_parts)
    wrapped_sql = "{{ config(" + cfg_expr + ") }}\n" + (sql_text.strip() + "\n")
    model_path.write_text(wrapped_sql, encoding="utf-8")

    tmp_profile = None
    env = os.environ.copy()
    existing_profiles_dir = env.get("DBT_PROFILES_DIR", "").strip()
    if existing_profiles_dir and (Path(existing_profiles_dir) / "profiles.yml").is_file():
        # Reuse active profile directory supplied by Web UI / caller (no config/db_config.yml needed)
        pass
    else:
        if cfg is None:
            cfg = _load_db_config()
        tmp_profile = _build_temp_profile(cfg)
        env["DBT_PROFILES_DIR"] = tmp_profile.name

    # Keep backward-compat vars while exposing full 4-schema mapping.
    vars_obj = {
        "raw_schema": raw_schema,
        "staging_schema": staging_schema,
        "dim_schema": dim_schema,
        "fact_schema": fact_schema,
        "input_schema": input_schema,
        "output_schema": dim_schema,
    }
    vars_arg = json.dumps(vars_obj)

    cmd = ["dbt", "run", "--select", model_name, "--project-dir", str(root), "--vars", vars_arg]
    print(f"👉 Đang chạy dbt: {' '.join(cmd)}")
    mode_l = (relation_mode or "safe").strip().lower()
    raw_stem = (raw_alias or "").strip()
    if mode_l == "overwrite" and raw_stem and raw_stem in stems:
        print(
            f"ℹ️  relation_mode=overwrite: dùng alias '{raw_stem}' trùng model trong project. "
            "Nếu dbt báo duplicate database representation, dùng chế độ an toàn hoặc đổi tên bảng.",
            file=sys.stderr,
        )
    elif alias_renamed and raw_alias:
        if mode_l == "append":
            print(
                f"ℹ️  Alias trùng model trong project: '{raw_alias}' → '{effective_alias}' "
                "(bảng phụ cố định cho paste; mỗi lần chạy ghi đè nội dung bảng này).",
                file=sys.stderr,
            )
        else:
            print(
                f"ℹ️  Alias trùng model trong project: '{raw_alias}' → '{effective_alias}' "
                f"(tránh lỗi duplicate relation với dbt model cùng tên).",
                file=sys.stderr,
            )
    start = perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        elapsed = (perf_counter() - start) * 1000
        sys.stdout.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        if proc.returncode == 0:
            if safe_out_schema and safe_alias:
                rel_hint = f"{safe_out_schema}.{safe_alias}"
            elif safe_alias:
                rel_hint = safe_alias
            else:
                rel_hint = model_name
            print(
                f"✅ dbt run thành công (~{elapsed:.1f} ms). "
                f"Model file: {model_name} → relation: {rel_hint}"
            )
        else:
            print(f"❌ dbt run lỗi (exit_code={proc.returncode})", file=sys.stderr)
            sys.exit(proc.returncode)
    finally:
        try:
            model_path.unlink(missing_ok=True)
        except Exception:
            pass
        if tmp_profile is not None:
            try:
                tmp_profile.cleanup()
            except Exception:
                pass


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage:", file=sys.stderr)
        print("  python scripts/sql_runner.py <file.sql | ->", file=sys.stderr)
        print("      # chạy trực tiếp SQL trên DB (DatabaseService)", file=sys.stderr)
        print("  python scripts/sql_runner.py --dbt [--input-schema S] [--output-schema S] <file.sql | ->", file=sys.stderr)
        print("      # sinh model tạm và chạy bằng dbt (vars input_schema/output_schema)", file=sys.stderr)
        print(
            "      # --relation-mode safe|overwrite|append (mặc định safe; overwrite = cùng tên bảng model)",
            file=sys.stderr,
        )
        sys.exit(1)

    args = sys.argv[1:]
    input_schema_override: str | None = None
    output_schema_override: str | None = None
    table_name_override: str | None = None
    relation_mode = "safe"
    use_dbt = False
    if args[0] in ("--dbt", "-d"):
        use_dbt = True
        # Parse optional overrides: --input-schema / --output-schema / --table-name
        idx = 1
        while idx < len(args) and args[idx].startswith("--"):
            flag = args[idx]
            if flag in ("--input-schema", "-i") and idx + 1 < len(args):
                input_schema_override = args[idx + 1]
                idx += 2
            elif flag in ("--output-schema", "-o") and idx + 1 < len(args):
                output_schema_override = args[idx + 1]
                idx += 2
            elif flag in ("--table-name", "-t") and idx + 1 < len(args):
                table_name_override = args[idx + 1]
                idx += 2
            elif flag in ("--relation-mode", "-r") and idx + 1 < len(args):
                relation_mode = args[idx + 1].strip() or "safe"
                idx += 2
            else:
                break
        if idx >= len(args):
            print("Thiếu đường dẫn file SQL sau --dbt", file=sys.stderr)
            sys.exit(1)
        sql_arg = args[idx]
    else:
        sql_arg = args[0]

    if sql_arg == "-":
        sql_text = _read_sql_from_stdin().strip()
    else:
        sql_text = _read_sql_from_file(sql_arg).strip()

    if not sql_text:
        print("[ERROR] Không có SQL để thực thi.", file=sys.stderr)
        sys.exit(1)

    if use_dbt:
        existing_profiles_dir = os.environ.get("DBT_PROFILES_DIR", "").strip()
        has_env_profile = bool(existing_profiles_dir and (Path(existing_profiles_dir) / "profiles.yml").is_file())
        cfg = None if has_env_profile else _load_db_config()
        _run_with_dbt(
            sql_text,
            cfg,
            input_schema_override,
            output_schema_override,
            table_name_override,
            relation_mode=relation_mode,
        )
        return

    cfg = _load_db_config()

    # Đơn giản: chạy nguyên khối SQL trực tiếp qua DatabaseService.
    db = DatabaseService(cfg)
    print(f"👉 Đang thực thi SQL trực tiếp trên {cfg.dbtype} {cfg.host}:{cfg.port}/{cfg.database} (schema={cfg.schema})")
    start = perf_counter()
    try:
        rows = db._execute(sql_text)
        elapsed = (perf_counter() - start) * 1000
        if rows and isinstance(rows, list) and len(rows) and not isinstance(rows[0], int):
            print(f"✅ Thực thi thành công ({len(rows)} dòng, {elapsed:.1f} ms):")
            for r in rows:
                print(r)
        else:
            print(f"✅ Thực thi thành công (non-SELECT), thời gian ~{elapsed:.1f} ms.")
    except Exception as e:
        print(f"❌ Lỗi khi chạy SQL trực tiếp: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()