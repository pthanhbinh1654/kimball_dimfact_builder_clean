#!/usr/bin/env python3
"""
MySQL Cleanup + Diagnostics Script
Chạy sau khi MySQL server recover từ System lock deadlock.
"""
import pymysql
import sys

HOST = '192.168.100.83'
PORT = 3306
USER = 'b2203708'
PASS = 'b2203708'
SOURCE_DB = 'giaviet'
TARGET_DB = 'giaviet_clean'

def connect(db=None):
    return pymysql.connect(
        host=HOST, port=PORT, user=USER, password=PASS,
        database=db, connect_timeout=10, read_timeout=30, write_timeout=30
    )

def main():
    print("=== MySQL Cleanup + Diagnostics ===\n")

    # 1. Check processlist for stuck processes
    print("--- 1. Active processes ---")
    conn = connect()
    cur = conn.cursor()
    cur.execute('SHOW PROCESSLIST')
    rows = cur.fetchall()
    if len(rows) <= 2:
        print("✅ Processlist clean (chỉ có kết nối hiện tại)")
    else:
        for r in rows:
            print(f"  PID={r[0]} CMD={r[4]} TIME={r[5]}s STATE={r[6]} INFO={str(r[7])[:60] if r[7] else ''}")
    cur.close(); conn.close()

    # 2. Check table engines in giaviet
    print("\n--- 2. Table engines trong giaviet ---")
    conn = connect(SOURCE_DB)
    cur = conn.cursor()
    cur.execute("SHOW TABLE STATUS")
    rows = cur.fetchall()
    myisam_tables = []
    for r in rows:
        engine = r[1]
        name = r[0]
        rows_count = r[4]
        print(f"  {name}: ENGINE={engine}, ~{rows_count} rows")
        if engine and engine.upper() == 'MYISAM':
            myisam_tables.append(name)
    if myisam_tables:
        print(f"\n⚠️  MyISAM tables: {myisam_tables}")
        print("   MyISAM dùng file-level locking → CREATE TABLE AS SELECT có thể bị System lock")
    else:
        print("\n✅ Tất cả tables đều là InnoDB (hoặc không phải MyISAM)")
    cur.close(); conn.close()

    # 3. Check giaviet_clean schema và cleanup temp tables
    print(f"\n--- 3. Cleanup temp tables trong {TARGET_DB} ---")
    try:
        conn = connect(TARGET_DB)
        cur = conn.cursor()
        cur.execute("SHOW TABLES LIKE '%__dbt_tmp%'")
        tmp_tables = [r[0] for r in cur.fetchall()]
        if tmp_tables:
            print(f"  Tìm thấy {len(tmp_tables)} temp tables:")
            for t in tmp_tables:
                print(f"    Dropping: {t}")
                cur.execute(f"DROP TABLE IF EXISTS `{t}`")
                conn.commit()
            print(f"  ✅ Đã xóa {len(tmp_tables)} temp tables")
        else:
            print(f"  ✅ Không có temp tables trong {TARGET_DB}")

        # Also check for backup tables left by dbt
        cur.execute("SHOW TABLES LIKE '%__dbt_backup%'")
        bak_tables = [r[0] for r in cur.fetchall()]
        for t in bak_tables:
            print(f"    Dropping backup: {t}")
            cur.execute(f"DROP TABLE IF EXISTS `{t}`")
            conn.commit()

        cur.close(); conn.close()
    except Exception as e:
        print(f"  ⚠️  Cannot connect to {TARGET_DB}: {e}")
        print(f"  → Cần tạo schema: CREATE DATABASE IF NOT EXISTS `{TARGET_DB}`")

    # 4. Test simple query on each source table
    print(f"\n--- 4. Test query từng table trong {SOURCE_DB} ---")
    conn = connect(SOURCE_DB)
    cur = conn.cursor()
    cur.execute("SHOW TABLES")
    tables = [r[0] for r in cur.fetchall()]
    cur.close()

    for table in tables:
        try:
            cur = conn.cursor()
            import time
            t = time.time()
            cur.execute(f"SELECT COUNT(*) FROM `{table}`")
            count = cur.fetchone()[0]
            elapsed = round(time.time() - t, 2)
            status = "⚠️ SLOW" if elapsed > 5 else "✅"
            print(f"  {status} {table}: {count} rows ({elapsed}s)")
            cur.close()
        except Exception as e:
            print(f"  ❌ {table}: {e}")

    conn.close()

    print("\n=== Cleanup hoàn tất ===")
    print("\nTiếp theo:")
    print("  1. cd /home/b2203708/projects/TT/Dimfact")
    print("  2. dbt run --select stg_cfla_LichThi  # Thử bảng nhỏ trước")
    print("  3. Nếu OK: dbt run --select staging.*")

if __name__ == '__main__':
    main()
