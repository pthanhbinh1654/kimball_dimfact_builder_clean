#!/usr/bin/env python3
"""
MySQL Cleanup + Diagnostics Script
Kiểm tra tiến trình treo, table engine và dọn bảng tạm dbt (*__dbt_tmp*, *__dbt_backup*).
Đọc cấu hình từ CLI arguments hoặc biến môi trường (không đóng cứng mật khẩu/IP):
  MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, MYSQL_SOURCE_DB, MYSQL_TARGET_DB
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path


def _quote_ident(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def _connect(host: str, port: int, user: str, password: str, db: str | None = None):
    try:
        import pymysql  # type: ignore

        return pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=db,
            connect_timeout=10,
            read_timeout=30,
            write_timeout=30,
        )
    except ImportError:
        try:
            import mysql.connector  # type: ignore

            kwargs = {
                "host": host,
                "port": port,
                "user": user,
                "password": password,
                "connection_timeout": 10,
            }
            if db:
                kwargs["database"] = db
            return mysql.connector.connect(**kwargs)
        except ImportError as exc:
            raise RuntimeError(
                "Thiếu driver MySQL. Cài `mysql-connector-python` (trong scripts/requirements.txt) hoặc `pymysql`."
            ) from exc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MySQL dbt temp-table cleanup & diagnostics")
    parser.add_argument("--host", default=os.environ.get("MYSQL_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MYSQL_PORT") or "3306"))
    parser.add_argument("--user", default=os.environ.get("MYSQL_USER", ""))
    parser.add_argument("--password", default=os.environ.get("MYSQL_PASSWORD", ""))
    parser.add_argument("--source-db", default=os.environ.get("MYSQL_SOURCE_DB", ""))
    parser.add_argument("--target-db", default=os.environ.get("MYSQL_TARGET_DB", ""))
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ liệt kê bảng tạm/backup, không thực hiện DROP TABLE.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.user or not args.source_db or not args.target_db:
        print(
            "Thiếu cấu hình bắt buộc. Truyền qua CLI (--user, --source-db, --target-db) "
            "hoặc biến môi trường MYSQL_USER, MYSQL_PASSWORD, MYSQL_SOURCE_DB, MYSQL_TARGET_DB.",
            file=sys.stderr,
        )
        return 2

    print("=== MySQL Cleanup + Diagnostics ===\n")

    # 1. Check processlist for stuck processes
    print("--- 1. Active processes ---")
    conn = _connect(args.host, args.port, args.user, args.password)
    try:
        cur = conn.cursor()
        cur.execute("SHOW PROCESSLIST")
        rows = cur.fetchall()
        if len(rows) <= 2:
            print("OK: Processlist clean (chỉ có kết nối hiện tại)")
        else:
            for r in rows:
                info = str(r[7])[:60] if len(r) > 7 and r[7] else ""
                print(f"  PID={r[0]} CMD={r[4]} TIME={r[5]}s STATE={r[6]} INFO={info}")
        cur.close()
    finally:
        conn.close()

    # 2. Check table engines in source DB
    print(f"\n--- 2. Table engines trong {args.source_db} ---")
    conn = _connect(args.host, args.port, args.user, args.password, args.source_db)
    try:
        cur = conn.cursor()
        cur.execute("SHOW TABLE STATUS")
        rows = cur.fetchall()
        myisam_tables = []
        for r in rows:
            name, engine, rows_count = r[0], r[1], r[4]
            print(f"  {name}: ENGINE={engine}, ~{rows_count} rows")
            if engine and str(engine).upper() == "MYISAM":
                myisam_tables.append(name)
        if myisam_tables:
            print(f"\nWARN: MyISAM tables: {myisam_tables}")
            print("  MyISAM dùng file-level locking -> CREATE TABLE AS SELECT có thể bị System lock")
        else:
            print("\nOK: Tất cả tables đều không dùng MyISAM")
        cur.close()
    finally:
        conn.close()

    # 3. Check target DB and cleanup temp/backup tables
    print(f"\n--- 3. Cleanup temp tables trong {args.target_db} ---")
    try:
        conn = _connect(args.host, args.port, args.user, args.password, args.target_db)
        try:
            cur = conn.cursor()
            for pattern, label in (("%__dbt_tmp%", "temp"), ("%__dbt_backup%", "backup")):
                cur.execute("SHOW TABLES LIKE %s", (pattern,))
                matched = [r[0] for r in cur.fetchall()]
                if not matched:
                    print(f"  OK: Không có {label} tables")
                    continue
                print(f"  Tìm thấy {len(matched)} {label} tables:")
                for tbl in matched:
                    if args.dry_run:
                        print(f"    [DRY-RUN] Would drop: {tbl}")
                    else:
                        print(f"    Dropping: {tbl}")
                        cur.execute(f"DROP TABLE IF EXISTS {_quote_ident(tbl)}")
                if not args.dry_run:
                    conn.commit()
                    print(f"  OK: Đã xóa {len(matched)} {label} tables")
            cur.close()
        finally:
            conn.close()
    except Exception as exc:
        print(f"  WARN: Không kết nối được {args.target_db}: {exc}")

    # 4. Test simple query on each source table
    print(f"\n--- 4. Test query từng table trong {args.source_db} ---")
    conn = _connect(args.host, args.port, args.user, args.password, args.source_db)
    try:
        cur = conn.cursor()
        cur.execute("SHOW TABLES")
        tables = [r[0] for r in cur.fetchall()]
        cur.close()

        for table in tables:
            try:
                cur = conn.cursor()
                t0 = time.time()
                cur.execute(f"SELECT COUNT(*) FROM {_quote_ident(table)}")
                count = cur.fetchone()[0]
                elapsed = round(time.time() - t0, 2)
                status = "SLOW" if elapsed > 5 else "OK"
                print(f"  [{status}] {table}: {count} rows ({elapsed}s)")
                cur.close()
            except Exception as exc:
                print(f"  [ERR] {table}: {exc}")
    finally:
        conn.close()

    project_root = Path(__file__).resolve().parent.parent
    print("\n=== Cleanup hoàn tất ===")
    print(f"Tiếp theo (từ {project_root}):")
    print("  1. dbt run --select staging.*")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
