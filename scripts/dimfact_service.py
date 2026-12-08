#!/usr/bin/env python3
"""
Dimfact Service Layer - Business Logic
Extracted from CLI for reuse in GUI and other interfaces
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from typing import Set

# Pattern tên cột cho polymorphic / generic reference (className + classPK → bảng đích)
POLYMORPHIC_TYPE_COL_PATTERNS = [
    "classname", "class_type", "entitytype", "object_type", "ref_type", "entity_type",
]
POLYMORPHIC_FK_COL_PATTERNS = [
    "classpk", "class_pk", "object_id", "entity_id", "reference_id", "ref_id", "target_id",
]

try:
    import psycopg2
    import psycopg2.extras
except ImportError:
    psycopg2 = None

try:
    import mysql.connector
except ImportError:
    mysql = None

try:
    import pyodbc
except ImportError:
    pyodbc = None

try:
    import snowflake.connector
except ImportError:
    snowflake = None

try:
    from google.cloud import bigquery as bq_client
except ImportError:
    bq_client = None


# ============================================================================
# Configuration
# ============================================================================

@dataclass
class DbConfig:
    """Database configuration"""
    dbtype: str  # postgres, mysql, sqlserver, snowflake, bigquery
    host: str
    port: int
    user: str
    password: str
    database: str
    schema: str = "public"
    source_schema: str = None  # Schema chứa raw tables (vd: raw). None = dùng schema
    metadata_schema: str = None  # Schema riêng cho watermark/batch metadata


@dataclass
class DimensionModel:
    """Dimension table model"""
    name: str
    source_tables: List[str]
    join_columns: List[str]  # deprecated, dùng join_conditions
    all_columns: List[Tuple[str, str]]  # (column_name, data_type)
    polymorphic_joins: List[Dict[str, Any]]
    sql: str = ""
    join_conditions: List[Dict[str, str]] = field(default_factory=list)  # [{left_table, left_column, right_table, right_column}]


@dataclass
class FactModel:
    """Fact table model"""
    name: str
    source_tables: List[str]
    measure_columns: List[str]
    join_columns: List[str]
    all_columns: List[Tuple[str, str]]
    polymorphic_joins: List[Dict[str, Any]]
    grain_columns: List[str] = field(default_factory=list)
    sql: str = ""


# ============================================================================
# Database Connection
# ============================================================================

class DatabaseService:
    """Service for database operations"""
    
    def __init__(self, config: DbConfig):
        self.config = config
        self.connection = None
        self.cursor = None
        # Backwards-compat alias (used by web API)
        self.conn = None
        # Lock để serialize truy cập DB đa luồng (MySQL C extension và psycopg2 cursor không thread-safe)
        self._db_lock = threading.RLock()
        self._mysql_lock = self._db_lock  # backwards-compat alias
    
    def connect(self) -> Tuple[Any, Any]:
        """Connect to database and return (connection, cursor)"""
        cfg = self.config
        
        if cfg.dbtype == "postgres":
            if not psycopg2:
                raise ImportError("psycopg2 not installed")
            conn = psycopg2.connect(
                host=cfg.host,
                port=cfg.port,
                user=cfg.user,
                password=cfg.password,
                dbname=cfg.database,
            )
            cur = conn.cursor()
            if cfg.schema:
                if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", cfg.schema):
                    raise ValueError(f"Invalid PostgreSQL schema identifier: {cfg.schema!r}")
                cur.execute(f'SET search_path TO "{cfg.schema}"')
            
        elif cfg.dbtype == "mysql":
            if not mysql:
                raise ImportError("mysql-connector-python not installed")
            kw: Dict[str, Any] = {
                "host": cfg.host,
                "port": cfg.port,
                "user": cfg.user,
                "password": cfg.password,
            }
            if (cfg.database or "").strip():
                kw["database"] = cfg.database
            conn = mysql.connector.connect(**kw)
            cur = None  # MySQL: không dùng cursor chung, mỗi query tự tạo cursor riêng
            
        elif cfg.dbtype == "sqlserver":
            if not pyodbc:
                raise ImportError("pyodbc not installed")
            conn_str = (
                f"DRIVER={{ODBC Driver 17 for SQL Server}};"
                f"SERVER={cfg.host},{cfg.port};"
                f"DATABASE={cfg.database};"
                f"UID={cfg.user};PWD={cfg.password}"
            )
            conn = pyodbc.connect(conn_str)
            cur = conn.cursor()
            
        elif cfg.dbtype == "snowflake":
            if not snowflake:
                raise ImportError("snowflake-connector-python not installed")
            conn = snowflake.connector.connect(
                user=cfg.user,
                password=cfg.password,
                account=cfg.host,
                warehouse=cfg.database,
                schema=cfg.schema,
            )
            cur = conn.cursor()
            
        elif cfg.dbtype == "bigquery":
            if not bq_client:
                raise ImportError("google-cloud-bigquery not installed")
            conn = bq_client.Client(project=cfg.database)
            cur = conn
            
        else:
            raise ValueError(f"Unsupported DBMS: {cfg.dbtype}")
        
        self.connection = conn
        self.cursor = cur
        self.conn = conn
        return conn, cur

    @staticmethod
    def _decode_row(row: tuple) -> tuple:
        """Decode bytes → str trong mỗi row (MySQL information_schema trả về bytes với một số charset)."""
        return tuple(v.decode("utf-8", errors="replace") if isinstance(v, (bytes, bytearray)) else v for v in row)

    def _ensure_connection(self) -> None:
        """Kiểm tra và tái kết nối nếu cursor/connection đã bị đóng hoặc hỏng (PostgreSQL / SQL Server)."""
        cfg = self.config
        if cfg.dbtype in ("mysql", "snowflake", "bigquery"):
            return  # Các DB này tự xử lý connection trong _execute
        need_reconnect = False
        if self.cursor is None or self.connection is None:
            need_reconnect = True
        else:
            try:
                if cfg.dbtype == "postgres":
                    # closed == 0 nghĩa là đang mở; connection.closed == 0 cũng thế
                    if getattr(self.cursor, 'closed', 1) or getattr(self.connection, 'closed', 1):
                        need_reconnect = True
                elif cfg.dbtype == "sqlserver":
                    # pyodbc không có thuộc tính .closed, test bằng ping nhẹ
                    pass
            except Exception:
                need_reconnect = True
        if need_reconnect:
            try:
                self.connect()
            except Exception as e:
                raise RuntimeError(f"Không thể kết nối lại database: {e}") from e

    def _execute(self, sql: str, params=None) -> List[Tuple]:
        """Thực thi query an toàn, thread-safe với cursor riêng mỗi lần gọi & auto-reconnect."""
        cfg = self.config
        with self._db_lock:
            if cfg.dbtype == "mysql":
                cur = self.connection.cursor(buffered=True)
                try:
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                    return [self._decode_row(r) for r in rows]
                finally:
                    cur.close()
            else:
                self._ensure_connection()
                try:
                    cur = self.connection.cursor()
                    try:
                        if params:
                            cur.execute(sql, params)
                        else:
                            cur.execute(sql)
                        return cur.fetchall()
                    finally:
                        cur.close()
                except Exception as first_err:
                    # Rollback aborted PG transaction before retrying once on a fresh connection
                    try:
                        if self.connection is not None and hasattr(self.connection, "rollback"):
                            self.connection.rollback()
                    except Exception:
                        pass
                    try:
                        self.connect()
                        cur = self.connection.cursor()
                        try:
                            if params:
                                cur.execute(sql, params)
                            else:
                                cur.execute(sql)
                            return cur.fetchall()
                        finally:
                            cur.close()
                    except Exception as retry_err:
                        raise retry_err from first_err
    
    def disconnect(self):
        """Close database connection"""
        if self.cursor:
            try:
                self.cursor.close()
            except:
                pass
        if self.connection:
            try:
                self.connection.close()
            except:
                pass
    
    def list_tables(self, schema_override: Optional[str] = None) -> List[str]:
        """List all tables in the schema. Uses source_schema if set (raw tables), else schema."""
        cfg = self.config
        schema = schema_override or (cfg.source_schema or cfg.schema)
        
        if cfg.dbtype == "postgres":
            rows = self._execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = %s AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """, (schema,))
            
        elif cfg.dbtype == "mysql":
            mysql_db = schema_override or cfg.source_schema or cfg.database
            rows = self._execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = %s AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """, (mysql_db,))
            # Fallback: nếu source_schema không có bảng (vd: 'raw' không tồn tại), thử database
            if not rows and mysql_db != cfg.database:
                mysql_db = cfg.database
                rows = self._execute("""
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = %s AND table_type = 'BASE TABLE'
                    ORDER BY table_name
                """, (mysql_db,))
            
        elif cfg.dbtype == "sqlserver":
            rows = self._execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = ? AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """, (schema,))
            
        elif cfg.dbtype in ("snowflake", "bigquery"):
            rows = self._execute(f"""
                SELECT table_name
                FROM {cfg.database}.information_schema.tables
                WHERE table_schema = '{cfg.schema}' AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """)
        else:
            rows = []
        
        return [row[0] for row in rows]
    
    def list_schemas(self) -> List[str]:
        """List all schemas in the database (for output/source schema selection)"""
        cfg = self.config
        
        if cfg.dbtype == "postgres":
            rows = self._execute("""
                SELECT schema_name
                FROM information_schema.schemata
                WHERE schema_name NOT IN ('pg_catalog', 'pg_toast')
                ORDER BY schema_name
            """)
            
        elif cfg.dbtype == "mysql":
            rows = self._execute("""
                SELECT schema_name
                FROM information_schema.schemata
                WHERE schema_name NOT IN ('information_schema', 'performance_schema', 'mysql', 'sys')
                ORDER BY schema_name
            """)
            
        elif cfg.dbtype == "sqlserver":
            rows = self._execute("SELECT name FROM sys.schemas ORDER BY name")
            
        elif cfg.dbtype == "snowflake":
            rows = self._execute("""
                SELECT schema_name
                FROM information_schema.schemata
                ORDER BY schema_name
            """)
            
        else:
            return []
        
        return [row[0] for row in rows]
    
    def list_databases(self) -> List[str]:
        """List databases (or MySQL schemata) visible from the current server connection."""
        cfg = self.config
        if cfg.dbtype == "postgres":
            rows = self._execute("""
                SELECT datname
                FROM pg_database
                WHERE datistemplate = false
                ORDER BY datname
            """)
            return [str(r[0]) for r in rows]
        if cfg.dbtype == "sqlserver":
            rows = self._execute("""
                SELECT name FROM sys.databases
                WHERE database_id > 4
                ORDER BY name
            """)
            return [str(r[0]) for r in rows]
        if cfg.dbtype == "mysql":
            rows = self._execute("""
                SELECT schema_name
                FROM information_schema.schemata
                WHERE schema_name NOT IN (
                    'information_schema', 'performance_schema', 'mysql', 'sys'
                )
                ORDER BY schema_name
            """)
            return [str(r[0]) for r in rows]
        return []
    
    def list_columns(self, table: str, schema_override: Optional[str] = None) -> List[Tuple[str, str]]:
        """List columns of a table with their data types"""
        cfg = self.config
        if schema_override:
            schema = schema_override
        elif table.startswith('dim_') or table.startswith('fact_'):
            schema = cfg.schema
        else:
            schema = cfg.source_schema or cfg.schema
        
        if cfg.dbtype in ("postgres", "mysql"):
            schema_col = schema if cfg.dbtype == "postgres" else (schema_override or cfg.source_schema or cfg.database)
            rows = self._execute("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = %s AND table_name = %s
                ORDER BY ordinal_position
            """, (schema_col, table))
            # MySQL fallback: nếu source_schema không có bảng, thử database
            if cfg.dbtype == "mysql" and not rows and schema_col != cfg.database:
                rows = self._execute("""
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = %s AND table_name = %s
                    ORDER BY ordinal_position
                """, (cfg.database, table))
            
        elif cfg.dbtype == "sqlserver":
            rows = self._execute("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = ? AND table_name = ?
                ORDER BY ordinal_position
            """, (schema, table))
            
        elif cfg.dbtype in ("snowflake", "bigquery"):
            rows = self._execute(f"""
                SELECT column_name, data_type
                FROM {cfg.database}.information_schema.columns
                WHERE table_schema = '{cfg.schema}' AND table_name = '{table}'
                ORDER BY ordinal_position
            """)
        else:
            rows = []
        
        return [(row[0], row[1]) for row in rows]
    
    def _pg_quoted_relation(self, schema: str, table: str) -> str:
        """Return PostgreSQL quoted schema.table for regclass (preserves case)."""
        s = schema.replace('"', '""')
        t = table.replace('"', '""')
        return f'"{s}"."{t}"'

    def get_pk_columns(self, table: str, schema_override: Optional[str] = None) -> List[str]:
        """Get primary key columns of a table"""
        cfg = self.config
        if schema_override:
            schema = schema_override
        elif table.startswith('dim_') or table.startswith('fact_'):
            schema = cfg.schema
        else:
            schema = cfg.source_schema or cfg.schema
        
        if cfg.dbtype == "postgres":
            reg = self._pg_quoted_relation(schema, table)
            rows = self._execute("""
                SELECT a.attname
                FROM pg_index i
                JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
                WHERE i.indrelid = %s::regclass AND i.indisprimary
            """, (reg,))
            
        elif cfg.dbtype == "mysql":
            mysql_db = cfg.source_schema or cfg.database
            rows = self._execute("""
                SELECT column_name
                FROM information_schema.key_column_usage
                WHERE table_schema = %s AND table_name = %s AND constraint_name = 'PRIMARY'
                ORDER BY ordinal_position
            """, (mysql_db, table))
            # Fallback
            if not rows and mysql_db != cfg.database:
                rows = self._execute("""
                    SELECT column_name
                    FROM information_schema.key_column_usage
                    WHERE table_schema = %s AND table_name = %s AND constraint_name = 'PRIMARY'
                    ORDER BY ordinal_position
                """, (cfg.database, table))
            
        elif cfg.dbtype == "sqlserver":
            rows = self._execute("""
                SELECT column_name
                FROM information_schema.key_column_usage
                WHERE table_schema = ? AND table_name = ? AND constraint_name LIKE 'PK_%'
                ORDER BY ordinal_position
            """, (cfg.schema, table))
        
        else:
            return []
        
        return [row[0] for row in rows]

    def get_fk_columns(self, table: str, schema_override: Optional[str] = None) -> List[Dict[str, str]]:
        """Get foreign key columns with their referenced table/column"""
        cfg = self.config
        if schema_override:
            schema = schema_override
        elif table.startswith('dim_') or table.startswith('fact_'):
            schema = cfg.schema
        else:
            schema = cfg.source_schema or cfg.schema

        if cfg.dbtype == "postgres":
            rows = self._execute("""
                SELECT
                    kcu.column_name,
                    ccu.table_name AS referenced_table,
                    ccu.column_name AS referenced_column
                FROM information_schema.key_column_usage kcu
                JOIN information_schema.referential_constraints rc
                    ON kcu.constraint_name = rc.constraint_name
                    AND kcu.constraint_schema = rc.constraint_schema
                JOIN information_schema.constraint_column_usage ccu
                    ON rc.unique_constraint_name = ccu.constraint_name
                    AND rc.unique_constraint_schema = ccu.constraint_schema
                WHERE kcu.table_schema = %s AND kcu.table_name = %s
                ORDER BY kcu.ordinal_position
            """, (schema, table))
        elif cfg.dbtype == "mysql":
            mysql_db = cfg.source_schema or cfg.database
            rows = self._execute("""
                SELECT
                    column_name,
                    referenced_table_name AS referenced_table,
                    referenced_column_name AS referenced_column
                FROM information_schema.key_column_usage
                WHERE table_schema = %s AND table_name = %s
                  AND referenced_table_name IS NOT NULL
                ORDER BY ordinal_position
            """, (mysql_db, table))
            # Fallback
            if not rows and mysql_db != cfg.database:
                rows = self._execute("""
                    SELECT
                        column_name,
                        referenced_table_name AS referenced_table,
                        referenced_column_name AS referenced_column
                    FROM information_schema.key_column_usage
                    WHERE table_schema = %s AND table_name = %s
                      AND referenced_table_name IS NOT NULL
                    ORDER BY ordinal_position
                """, (cfg.database, table))
        elif cfg.dbtype == "sqlserver":
            rows = self._execute("""
                SELECT
                    kcu.column_name,
                    ccu.table_name AS referenced_table,
                    ccu.column_name AS referenced_column
                FROM information_schema.referential_constraints rc
                JOIN information_schema.key_column_usage kcu
                    ON kcu.constraint_name = rc.constraint_name
                JOIN information_schema.constraint_column_usage ccu
                    ON ccu.constraint_name = rc.unique_constraint_name
                WHERE kcu.table_schema = ? AND kcu.table_name = ?
            """, (schema, table))
        else:
            return []

        return [{"column": row[0], "referenced_table": row[1], "referenced_column": row[2]} for row in rows]

    def execute_script(self, sql: str) -> None:
        """Execute a multi-statement SQL script safely (DDL, etc)"""
        try:
            # Most drivers like psycopg2 support executing multiple statements separated by ';'
            self.cursor.execute(sql)
            if self.connection:
                self.connection.commit()
        except Exception as e:
            if self.connection:
                self.connection.rollback()
            raise Exception(f"SQL Execution Error: {str(e)}")


# ============================================================================
# Configuration Management
# ============================================================================

def load_config_from_file(path: Path) -> DbConfig:
    """Load DB config from YAML file"""
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    
    db = data.get("db", data)
    required = ["type", "host", "port", "user", "password", "database"]
    missing = [k for k in required if k not in db]
    if missing:
        raise ValueError(f"Missing fields: {', '.join(missing)}")

    dbtype = db["type"]
    database = db["database"]
    # MySQL: database IS the schema — default schema/source_schema to database name
    default_schema = database if dbtype == "mysql" else "public"
    default_source = database if dbtype == "mysql" else None

    return DbConfig(
        dbtype=dbtype,
        host=db["host"],
        port=int(db["port"]),
        user=db["user"],
        password=db["password"],
        database=database,
        schema=db.get("schema") or default_schema,
        source_schema=db.get("source_schema") or default_source,
        metadata_schema=db.get("metadata_schema") or ((db.get("schema") or default_schema) + "_meta"),
    )


def load_config_from_dict(data: Dict[str, Any]) -> DbConfig:
    """Load DB config from dictionary"""
    dbtype = data["type"]
    database = data["database"]
    # MySQL: database IS the schema — default schema/source_schema to database name
    default_schema = database if dbtype == "mysql" else "public"
    default_source = database if dbtype == "mysql" else None

    return DbConfig(
        dbtype=dbtype,
        host=data["host"],
        port=int(data["port"]),
        user=data["user"],
        password=data["password"],
        database=database,
        schema=data.get("schema") or default_schema,
        source_schema=data.get("source_schema") or default_source,
        metadata_schema=data.get("metadata_schema") or ((data.get("schema") or default_schema) + "_meta"),
    )


def db_config_for_list_databases(data: Dict[str, Any]) -> DbConfig:
    """
    Build a DbConfig that connects to an admin/maintenance catalog so we can list databases.
    Does not mutate the global app connection.
    """
    dbtype = data["type"]
    host = data["host"]
    port = int(data["port"])
    user = data["user"]
    password = data["password"]
    admin = (data.get("admin_database") or "").strip()
    if dbtype == "postgres":
        catalog = admin or "postgres"
        return DbConfig(
            dbtype=dbtype,
            host=host,
            port=port,
            user=user,
            password=password,
            database=catalog,
            schema="public",
            source_schema=None,
            metadata_schema=None,
        )
    if dbtype == "sqlserver":
        catalog = admin or "master"
        return DbConfig(
            dbtype=dbtype,
            host=host,
            port=port,
            user=user,
            password=password,
            database=catalog,
            schema="dbo",
            source_schema=None,
            metadata_schema=None,
        )
    if dbtype == "mysql":
        return DbConfig(
            dbtype=dbtype,
            host=host,
            port=port,
            user=user,
            password=password,
            database="",
            schema="",
            source_schema=None,
            metadata_schema=None,
        )
    raise ValueError(f"list-databases not supported for db type: {dbtype}")


def list_databases_remote(data: Dict[str, Any]) -> List[str]:
    """Validate credentials and return database names; opens a short-lived connection."""
    cfg = db_config_for_list_databases(data)
    svc = DatabaseService(cfg)
    svc.connect()
    try:
        return svc.list_databases()
    finally:
        svc.disconnect()


# ============================================================================
# SQL Generation → dùng DWGen (dwgen.generator.*)
# ============================================================================
# Staging, Dimension, Fact SQL: xem dwgen/generator/staging.py, dimension.py, fact.py
# Web preview dùng DWGen. Export gọi dwgen.export.export_models().


# ============================================================================
# Polymorphic Join Discovery
# ============================================================================

def _column_matches_patterns(col_name: str, patterns: List[str]) -> bool:
    """Kiểm tra tên cột có khớp một trong các pattern (không phân biệt hoa thường)."""
    lower = col_name.lower()
    return any(p in lower or lower == p for p in patterns)


def _suggest_type_value_from_table(table_name: str) -> str:
    """
    Gợi ý giá trị className từ tên bảng.
    VD: cfla_LichThi → LichThi (có thể dùng trong 'vn.ctu.edu.cfla.model.LichThi').
    """
    # Bỏ prefix schema/namespace (phần trước dấu _ nếu có)
    if "_" in table_name:
        parts = table_name.split("_")
        # Lấy phần có chữ cái viết hoa (entity name): LichThi, SuKien
        for p in parts:
            if p and p[0].isupper():
                return p
        return parts[-1] if parts else table_name
    return table_name


def _discover_polymorphic_values(
    db, table: str, type_column: str, limit: int = 20
) -> List[str]:
    """
    Query distinct values from type column to suggest valid polymorphic types.
    """
    ident_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    if not table or not ident_re.match(table) or not type_column or not ident_re.match(type_column):
        return []
    safe_limit = max(1, min(200, int(limit or 20)))
    try:
        # Build query based on DBMS type with validated identifiers
        if db.db_type == "postgres":
            if not db.schema or not ident_re.match(db.schema):
                return []
            query = f'SELECT DISTINCT "{type_column}" FROM "{db.schema}"."{table}" WHERE "{type_column}" IS NOT NULL ORDER BY "{type_column}" LIMIT {safe_limit}'
        elif db.db_type == "mysql":
            if not db.database or not ident_re.match(db.database):
                return []
            query = f"SELECT DISTINCT `{type_column}` FROM `{db.database}`.`{table}` WHERE `{type_column}` IS NOT NULL ORDER BY `{type_column}` LIMIT {safe_limit}"
        elif db.db_type == "sqlserver":
            if not db.schema or not ident_re.match(db.schema):
                return []
            query = f"SELECT DISTINCT TOP {safe_limit} [{type_column}] FROM [{db.schema}].[{table}] WHERE [{type_column}] IS NOT NULL ORDER BY [{type_column}]"
        elif db.db_type == "snowflake":
            if not db.database or not ident_re.match(db.database) or not db.schema or not ident_re.match(db.schema):
                return []
            query = f'SELECT DISTINCT "{type_column}" FROM "{db.database}"."{db.schema}"."{table}" WHERE "{type_column}" IS NOT NULL ORDER BY "{type_column}" LIMIT {safe_limit}'
        elif db.db_type == "bigquery":
            if not db.database or not ident_re.match(db.database) or not db.schema or not ident_re.match(db.schema):
                return []
            query = f"SELECT DISTINCT `{type_column}` FROM `{db.database}.{db.schema}.{table}` WHERE `{type_column}` IS NOT NULL ORDER BY `{type_column}` LIMIT {safe_limit}"
        else:
            return []
        
        db.cursor.execute(query)
        results = db.cursor.fetchall()
        return [str(row[0]) for row in results if row[0]]
    
    except Exception as e:
        # Rollback transaction if query fails (important for PostgreSQL)
        try:
            if hasattr(db.cursor, 'connection') and hasattr(db.cursor.connection, 'rollback'):
                db.cursor.connection.rollback()
        except:
            pass  # Ignore rollback errors
        # Silently fail if query doesn't work (e.g., table empty, column doesn't exist)
        return []


def _calculate_match_confidence(type_value: str, table_name: str) -> float:
    """
    Calculate confidence score for matching a type value to a table name.
    """
    type_lower = type_value.lower()
    table_lower = table_name.lower()
    
    # Exact match (rare but possible)
    if type_lower == table_lower:
        return 1.0
    
    # Extract entity name from table (remove prefix)
    entity_name = _suggest_type_value_from_table(table_name).lower()
    
    # Check if entity name appears in type value
    if entity_name in type_lower:
        # Higher score if it's at the end (common pattern: package.ClassName)
        if type_lower.endswith(entity_name):
            return 0.95
        return 0.85
    
    # Check if table name appears in type value
    if table_lower in type_lower:
        return 0.80
    
    # Partial match: check if any part of table name is in type value
    table_parts = table_lower.split('_')
    matches = sum(1 for part in table_parts if part and part in type_lower)
    if matches > 0:
        return 0.5 + (0.2 * matches / len(table_parts))
    
    # No match
    return 0.0


def find_polymorphic_join_candidates(
    db_service, source_tables: List[str]
) -> List[Dict[str, Any]]:
    """
    Phát hiện cặp bảng có thể JOIN theo kiểu polymorphic: type_column + fk_column → bảng đích.PK.
    Enhanced: Automatically discovers actual type values from database and calculates match confidence.
    """
    if len(source_tables) < 2:
        return []
        
    db = db_service

    # Lấy columns và PK của từng bảng
    table_columns: Dict[str, List[str]] = {}
    table_pks: Dict[str, List[str]] = {}
    
    for src in source_tables:
        cols = db.list_columns(src)
        table_columns[src] = [c[0] for c in cols] # Extract names only
        
        # Simple PK extraction
        pks = []
        try:
            if db.db_type == "postgres":
                db.cursor.execute(
                    "SELECT kcu.column_name FROM information_schema.table_constraints tc "
                    "JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
                    "AND tc.table_schema = kcu.table_schema WHERE tc.constraint_type = 'PRIMARY KEY' "
                    "AND tc.table_schema = %s AND tc.table_name = %s ORDER BY kcu.ordinal_position",
                    (db.schema, src),
                )
                pks = [r[0] for r in db.cursor.fetchall()]
        except:
            pass
        
        # Fallback if no PK found or not postgres
        if not pks:
             guess_pks = [c for c in table_columns[src] if c.lower() in ('id', f"{src.lower()}id", f"{src.lower()}_id", "pk")]
             if guess_pks:
                 pks = [guess_pks[0]]

        table_pks[src] = pks

    candidates = []
    for from_tbl in source_tables:
        cols = table_columns[from_tbl]
        type_cols = [c for c in cols if _column_matches_patterns(c, POLYMORPHIC_TYPE_COL_PATTERNS)]
        fk_cols = [c for c in cols if _column_matches_patterns(c, POLYMORPHIC_FK_COL_PATTERNS)]
        
        if not type_cols or not fk_cols:
            continue
        
        type_col = type_cols[0]
        fk_col = fk_cols[0]
        
        # Discover actual values
        discovered_values = _discover_polymorphic_values(db, from_tbl, type_col, limit=20)
        
        for to_tbl in source_tables:
            if to_tbl == from_tbl:
                continue
            
            pks = table_pks[to_tbl]
            if not pks:
                 continue
            to_pk = pks[0]
            
            # Find match
            best_match = ""
            best_confidence = 0.0
            
            if discovered_values:
                for val in discovered_values:
                    confidence = _calculate_match_confidence(val, to_tbl)
                    if confidence > best_confidence:
                        best_confidence = confidence
                        best_match = val
            
            if best_confidence < 0.5:
                # Fallback
                best_match = _suggest_type_value_from_table(to_tbl)
                best_confidence = 0.3
            
            if best_confidence > 0.0:
                candidates.append({
                    "from_table": from_tbl,
                    "to_table": to_tbl,
                    "type_column": type_col,
                    "fk_column": fk_col,
                    "to_pk_column": to_pk,
                    "type_value": best_match,
                    "confidence": best_confidence,
                    "is_auto": True
                })
    
    return candidates


# ============================================================================
# Advanced Export (dbt & Lineage)
# ============================================================================

def col_to_key(col_name: str) -> str:
    """Normalize column name for dbt (lowercase)"""
    return col_name.lower()

def _auto_describe_column(col_name: str, role: str = "") -> str:
    """Generate automatic description based on column name"""
    name = col_name.lower()
    
    # Generic descriptions
    if role == "pk":
        return f"Primary key of the {name.replace('_id', '').replace('id', '')} entity"
    if role == "fk":
        return f"Foreign key to {name.replace('_id', '').replace('id', '')}"
    if role == "measure":
        return f"Measure: {name.replace('_', ' ')}"
        
    # Specific patterns
    if "created" in name or "insert" in name:
        return "Traceability: creation timestamp"
    if "updated" in name or "modified" in name:
        return "Traceability: last update timestamp"
    if "status" in name or "state" in name:
        return "Status of the entity"
    if "name" in name or "title" in name:
        return "Display name/title"
    if "code" in name:
        return "Business code identifier"
    if "type" in name:
        return "Discriminator/Type field"
    if "is_" in name or "has_" in name:
        return "Boolean flag"
        
    return f"The {name.replace('_', ' ')}"


def generate_dbt_schema_yml(dims: List[DimensionModel], facts: List[FactModel]) -> str:
    """
    Generate dbt models/schema.yml
    """
    data = {"version": 2, "models": []}
    
    for dim in dims:
        model_entry = {
            "name": dim.name,
            "description": f"Dimension table derived from source(s): {', '.join(dim.source_tables)}",
            "columns": [],
        }
        # Columns
        # Note: DimModel in service layer uses tuples for all_columns, but CLI had separate attribute lists
        # We need to infer roles slightly differently or rely on what we have.
        # For simplicity in this port, we treat most as attributes unless we can detect PK.
        
        # We don't have stored PK info in DimensionModel in service layer yet separately, 
        # so we rely on naming conventions or pass it through if we update the model.
        # Assuming all_columns is [(name, type), ...]
        
        for col_name, col_type in dim.all_columns:
            desc = _auto_describe_column(col_name)
            tests = []
            
            # Simple heuristic for PK/unique
            if col_name.lower() in ('id', 'pk', f"{dim.name.replace('dim_', '')}_id"):
                desc = _auto_describe_column(col_name, role="pk")
                tests = ["unique", "not_null"]
            
            col_entry = {
                "name": col_to_key(col_name),
                "description": desc,
            }
            if tests:
                col_entry["tests"] = tests
                
            model_entry["columns"].append(col_entry)
            
        data["models"].append(model_entry)
    
    for fact in facts:
        model_entry = {
            "name": fact.name,
            "description": "Fact table",
            "columns": [],
        }
        # Unique grain test: bảo vệ duplicate fact
        if hasattr(fact, "grain_columns") and fact.grain_columns:
            model_entry["tests"] = [
                {"dbt_utils.unique_combination_of_columns": {"column_names": fact.grain_columns}}
            ]
        
        for col_name, col_type in fact.all_columns:
            role = ""
            tests = []
            
            if col_name in fact.measure_columns:
                role = "measure"
            elif col_name in fact.join_columns: # Heuristic for FK
                role = "fk"
                tests = ["not_null"]
            
            col_entry = {
                "name": col_to_key(col_name),
                "description": _auto_describe_column(col_name, role=role),
            }
            if tests:
                col_entry["tests"] = tests
                
            model_entry["columns"].append(col_entry)
            
        data["models"].append(model_entry)
    
    return yaml.dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)


def _raw_table_name(table: str) -> str:
    """Chuẩn hóa: bỏ prefix 'stg_' để sources.yml chứa tên bảng gốc."""
    return table[4:] if table.startswith("stg_") else table


def generate_dbt_sources_yml(
    dims: List[DimensionModel],
    facts: List[FactModel],
    schema_name: str,
    database_name: str,
    db_type: str,
    source_schema: str = None,
) -> str:
    """
    Generate dbt models/sources.yml
    Bảng trong sources phải là tên bảng gốc (không có prefix stg_).
    source_schema: schema chứa raw tables (mặc định = schema_name).
    Nếu raw tables ở schema khác (vd: raw), truyền source_schema="raw".
    """
    all_sources: Set[str] = set()
    for dim in dims:
        all_sources.update(dim.source_tables)
    for fact in facts:
        all_sources.update(fact.source_tables)

    if not all_sources:
        return ""

    seen = set()
    tables_list = []
    for tbl in sorted(all_sources):
        raw = _raw_table_name(tbl)
        if raw not in seen:
            seen.add(raw)
            tables_list.append({
                "name": raw,
                "description": f"Raw source table: {raw}",
            })
    
    src_schema = source_schema if source_schema is not None else schema_name
    src_name = src_schema  # Tên source = schema chứa raw tables (để khớp với source('raw', 'table'))
    data = {
        "version": 2,
        "sources": [
            {
                "name": src_name,
                "database": database_name,
                "schema": src_schema,
                "description": f"Raw source tables from {db_type} (schema: {src_schema})",
                "tables": tables_list,
            }
        ]
    }
    
    return yaml.dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)


def generate_lineage_mermaid(dims: List[DimensionModel], facts: List[FactModel]) -> str:
    """
    Generate Mermaid flowchart for data lineage
    """
    lines = [
        "```mermaid",
        "flowchart LR",
        "",
        "    %% Styling",
        "    classDef source fill:#e1f5fe,stroke:#01579b",
        "    classDef dim fill:#fff3e0,stroke:#e65100",
        "    classDef fact fill:#e8f5e9,stroke:#1b5e20",
        "",
        "    subgraph Sources[\"📦 Source Tables\"]",
    ]
    
    all_sources: Set[str] = set()
    for dim in dims:
        all_sources.update(dim.source_tables)
    for fact in facts:
        all_sources.update(fact.source_tables)
    
    for src in sorted(all_sources):
        lines.append(f"        src_{src}[(\"{src}\")]")
    lines.append("    end")
    lines.append("")
    
    # Dimensions
    if dims:
        lines.append("    subgraph Dimensions[\"🔷 Dimensions\"]")
        for dim in dims:
            lines.append(f"        {dim.name}[\"{dim.name}\"]")
        lines.append("    end")
        lines.append("")
    
    # Facts
    if facts:
        lines.append("    subgraph Facts[\"📊 Facts\"]")
        for fact in facts:
            lines.append(f"        {fact.name}[\"{fact.name}\"]")
        lines.append("    end")
        lines.append("")
    
    # Connections
    lines.append("    %% Source → Dimension")
    for dim in dims:
        for src in dim.source_tables:
            lines.append(f"    src_{src} --> {dim.name}")
    
    lines.append("")
    lines.append("    %% Source → Fact")
    for fact in facts:
        for src in fact.source_tables:
            lines.append(f"    src_{src} --> {fact.name}")
    
    # Apply classes
    lines.append("")
    lines.append("    %% Apply classes")
    for src in sorted(all_sources):
        lines.append(f"    class src_{src} source")
    for dim in dims:
        lines.append(f"    class {dim.name} dim")
    for fact in facts:
        lines.append(f"    class {fact.name} fact")
    
    lines.append("```")
    
    return "\n".join(lines)


# Helper to convert dict to models for web API use
def dict_to_dim_model(d: dict) -> DimensionModel:
    return DimensionModel(
        name=d["name"],
        source_tables=d.get("source_tables", []),
        join_columns=d.get("join_columns", []),
        all_columns=[(c["name"], c["type"]) if isinstance(c, dict) else (c, "unknown") for c in d.get("columns", [])] if "columns" in d else [], # Basic adaptation
        polymorphic_joins=d.get("polymorphic_joins", []),
        join_conditions=d.get("join_conditions", []),
    )

def dict_to_fact_model(d: dict) -> FactModel:
    return FactModel(
        name=d["name"],
        source_tables=d.get("source_tables", []),
        measure_columns=d.get("measure_columns", []),
        join_columns=d.get("join_columns", []),
        all_columns=[(c["name"], c["type"]) if isinstance(c, dict) else (c, "unknown") for c in d.get("columns", [])] if "columns" in d else [],
        polymorphic_joins=d.get("polymorphic_joins", []),
        grain_columns=d.get("grain_columns", []),
    )
