#!/usr/bin/env python3
# ============================================================================
# Dimfact CLI – Tạo DIM/FACT tables theo Kimball methodology
# Chạy: cd Dimfact && python3 scripts/dimfact_cli.py
# ============================================================================

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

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
# Paths
# ============================================================================
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
CONFIG_DIR = PROJECT_ROOT / "config"
MODELS_DIR = PROJECT_ROOT / "models"
DIM_DIR = MODELS_DIR / "dimensions"
FACT_DIR = MODELS_DIR / "facts"


# ============================================================================
# DB Connection
# ============================================================================
@dataclass
class DbConfig:
    dbtype: str  # postgres, mysql, sqlserver, snowflake, bigquery
    host: str
    port: int
    user: str
    password: str
    database: str
    schema: str = "public"
    source_schema: str = None  # Schema chứa raw tables (vd: raw). None = dùng schema


def load_config_from_file(path: Path) -> DbConfig:
    """Load DB config từ file YAML."""
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    
    db = data.get("db", data)
    required = ["type", "host", "port", "user", "password", "database"]
    missing = [k for k in required if k not in db]
    if missing:
        raise ValueError(f"Thiếu các field: {', '.join(missing)}")
    
    return DbConfig(
        dbtype=db["type"],
        host=db["host"],
        port=int(db["port"]),
        user=db["user"],
        password=db["password"],
        database=db["database"],
        schema=db.get("schema", "public"),
        source_schema=db.get("source_schema"),
    )


def load_config_interactive() -> DbConfig:
    """Nhập DB config từ terminal."""
    print("\n  Nhập thông tin kết nối DB:")
    print("  ─────────────────────────────────────────────────────────────")
    print("  DBMS hỗ trợ: postgres, mysql, sqlserver, snowflake, bigquery")
    
    dbtype = input("  DBMS [postgres]: ").strip().lower() or "postgres"
    
    # Điều chỉnh prompt theo DBMS
    if dbtype == "snowflake":
        host = input("  Account (ví dụ: abc123.us-east-1): ").strip()
        port = 443  # Snowflake luôn dùng 443
    elif dbtype == "bigquery":
        host = ""  # BigQuery không cần host
        port = 0
    else:
        host = input("  Host [localhost]: ").strip() or "localhost"
        default_port = {"postgres": "5432", "mysql": "3306", "sqlserver": "1433"}.get(dbtype, "5432")
        port = input(f"  Port [{default_port}]: ").strip() or default_port
    
    user = input("  User: ").strip() if dbtype != "bigquery" else ""
    password = input("  Password: ").strip() if dbtype != "bigquery" else ""
    
    if dbtype == "bigquery":
        database = input("  Project ID: ").strip()
        schema = input("  Dataset: ").strip()
    else:
        database = input("  Database: ").strip()
        schema = input("  Schema [public]: ").strip() or "public"
    
    return DbConfig(
        dbtype=dbtype,
        host=host,
        port=int(port) if isinstance(port, str) else port,
        user=user,
        password=password,
        database=database,
        schema=schema,
    )


def connect_db(cfg: DbConfig):
    """Kết nối DB theo loại."""
    if cfg.dbtype == "postgres":
        if psycopg2 is None:
            raise ImportError("Cần cài: pip install psycopg2-binary")
        return psycopg2.connect(
            host=cfg.host, port=cfg.port, user=cfg.user,
            password=cfg.password, dbname=cfg.database,
        )
    elif cfg.dbtype == "mysql":
        if mysql is None:
            raise ImportError("Cần cài: pip install mysql-connector-python")
        return mysql.connector.connect(
            host=cfg.host, port=cfg.port, user=cfg.user,
            password=cfg.password, database=cfg.database,
        )
    elif cfg.dbtype == "sqlserver":
        if pyodbc is None:
            raise ImportError("Cần cài: pip install pyodbc")
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={cfg.host},{cfg.port};"
            f"DATABASE={cfg.database};"
            f"UID={cfg.user};PWD={cfg.password}"
        )
        return pyodbc.connect(conn_str)
    elif cfg.dbtype == "snowflake":
        if snowflake is None:
            raise ImportError("Cần cài: pip install snowflake-connector-python")
        # For Snowflake: host = account, database = database, schema = schema
        return snowflake.connector.connect(
            account=cfg.host,  # Snowflake account identifier
            user=cfg.user,
            password=cfg.password,
            database=cfg.database,
            schema=cfg.schema,
        )
    elif cfg.dbtype == "bigquery":
        if bq_client is None:
            raise ImportError("Cần cài: pip install google-cloud-bigquery")
        # BigQuery uses project-based auth, returns a client not a connection
        # For simplicity, we return a wrapper
        return BigQueryWrapper(cfg.database)  # database = project_id
    else:
        raise ValueError(f"DBMS '{cfg.dbtype}' chưa được hỗ trợ. Hỗ trợ: postgres, mysql, sqlserver, snowflake, bigquery")


class BigQueryWrapper:
    """Wrapper để BigQuery hoạt động như DB connection truyền thống."""
    def __init__(self, project_id: str):
        self.client = bq_client.Client(project=project_id)
        self.project_id = project_id
    
    def cursor(self):
        return self
    
    def execute(self, query: str):
        self._result = self.client.query(query).result()
    
    def fetchall(self):
        return [tuple(row) for row in self._result]
    
    def close(self):
        pass


# ============================================================================
# DB Introspection
# ============================================================================

# Patterns để lọc cột metadata (Airbyte, CDC, etc.)
EXCLUDED_COL_PATTERNS = [
    "_airbyte_",      # Airbyte metadata
    "_ab_cdc_",       # Airbyte CDC
    "_sdc_",          # Stitch/Singer metadata
    "_fivetran_",     # Fivetran metadata
]


def _is_metadata_column(col_name: str) -> bool:
    """Kiểm tra cột có phải metadata hệ thống không."""
    lower = col_name.lower()
    return any(pattern in lower for pattern in EXCLUDED_COL_PATTERNS)


def list_tables(cur, cfg: DbConfig) -> List[str]:
    if cfg.dbtype == "postgres":
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name",
            (cfg.schema,),
        )
    elif cfg.dbtype == "mysql":
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name",
            (cfg.database,),
        )
    elif cfg.dbtype == "sqlserver":
        cur.execute(
            f"SELECT table_name FROM information_schema.tables "
            f"WHERE table_schema = '{cfg.schema}' AND table_type = 'BASE TABLE' ORDER BY table_name"
        )
    elif cfg.dbtype == "snowflake":
        cur.execute(
            f"SELECT table_name FROM information_schema.tables "
            f"WHERE table_schema = '{cfg.schema.upper()}' AND table_type = 'BASE TABLE' ORDER BY table_name"
        )
    elif cfg.dbtype == "bigquery":
        cur.execute(
            f"SELECT table_name FROM `{cfg.database}.{cfg.schema}.INFORMATION_SCHEMA.TABLES` "
            f"WHERE table_type = 'BASE TABLE' ORDER BY table_name"
        )
    return [r[0] for r in cur.fetchall()]


def list_columns(cur, cfg: DbConfig, table: str) -> List[Tuple[str, str]]:
    """Trả về [(column_name, data_type), ...]"""
    if cfg.dbtype == "postgres":
        cur.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (cfg.schema, table),
        )
    elif cfg.dbtype == "mysql":
        cur.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (cfg.database, table),
        )
    elif cfg.dbtype == "sqlserver":
        cur.execute(
            f"SELECT column_name, data_type FROM information_schema.columns "
            f"WHERE table_schema = '{cfg.schema}' AND table_name = '{table}' ORDER BY ordinal_position"
        )
    elif cfg.dbtype == "snowflake":
        cur.execute(
            f"SELECT column_name, data_type FROM information_schema.columns "
            f"WHERE table_schema = '{cfg.schema.upper()}' AND table_name = '{table.upper()}' ORDER BY ordinal_position"
        )
    elif cfg.dbtype == "bigquery":
        cur.execute(
            f"SELECT column_name, data_type FROM `{cfg.database}.{cfg.schema}.INFORMATION_SCHEMA.COLUMNS` "
            f"WHERE table_name = '{table}' ORDER BY ordinal_position"
        )
    return [(r[0], r[1]) for r in cur.fetchall()]


def get_pk_columns(cur, cfg: DbConfig, table: str) -> List[str]:
    if cfg.dbtype == "postgres":
        cur.execute(
            "SELECT kcu.column_name FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
            "AND tc.table_schema = kcu.table_schema WHERE tc.constraint_type = 'PRIMARY KEY' "
            "AND tc.table_schema = %s AND tc.table_name = %s ORDER BY kcu.ordinal_position",
            (cfg.schema, table),
        )
    elif cfg.dbtype == "mysql":
        cur.execute(
            "SELECT column_name FROM information_schema.key_column_usage "
            "WHERE table_schema = %s AND table_name = %s AND constraint_name = 'PRIMARY' "
            "ORDER BY ordinal_position",
            (cfg.database, table),
        )
    elif cfg.dbtype == "sqlserver":
        cur.execute(
            f"SELECT kcu.column_name FROM information_schema.table_constraints tc "
            f"JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
            f"WHERE tc.constraint_type = 'PRIMARY KEY' "
            f"AND tc.table_schema = '{cfg.schema}' AND tc.table_name = '{table}' ORDER BY kcu.ordinal_position"
        )
    elif cfg.dbtype == "snowflake":
        # Snowflake: PK thường không được enforce, trả về rỗng hoặc dựa vào convention
        return []  # Snowflake không có PK metadata trong information_schema
    elif cfg.dbtype == "bigquery":
        # BigQuery không có PK constraints
        return []
    return [r[0] for r in cur.fetchall()]


def get_fk_columns(cur, cfg: DbConfig, table: str) -> List[str]:
    if cfg.dbtype == "postgres":
        cur.execute(
            "SELECT kcu.column_name FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
            "AND tc.table_schema = kcu.table_schema WHERE tc.constraint_type = 'FOREIGN KEY' "
            "AND tc.table_schema = %s AND tc.table_name = %s ORDER BY kcu.ordinal_position",
            (cfg.schema, table),
        )
    elif cfg.dbtype == "mysql":
        cur.execute(
            "SELECT column_name FROM information_schema.key_column_usage "
            "WHERE table_schema = %s AND table_name = %s AND referenced_table_name IS NOT NULL",
            (cfg.database, table),
        )
    elif cfg.dbtype == "sqlserver":
        cur.execute(
            f"SELECT kcu.column_name FROM information_schema.table_constraints tc "
            f"JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
            f"WHERE tc.constraint_type = 'FOREIGN KEY' "
            f"AND tc.table_schema = '{cfg.schema}' AND tc.table_name = '{table}' ORDER BY kcu.ordinal_position"
        )
    elif cfg.dbtype == "snowflake":
        # Snowflake: FK thường không được enforce
        return []
    elif cfg.dbtype == "bigquery":
        # BigQuery không có FK constraints
        return []
    return [r[0] for r in cur.fetchall()]


# ============================================================================
# Naming Rules
# ============================================================================
def col_to_key(col: str) -> str:
    """Chuyển customerId → customer_key, product_id → product_key."""
    lower = col.lower()
    # Xử lý các pattern: xxxId, xxx_id, xxxID
    if lower.endswith("id"):
        base = col[:-2]  # Bỏ 'id' hoặc 'Id'
        if base.endswith("_"):
            base = base[:-1]
        return f"{base}_key"
    return f"{col}_key"


def to_snake_case(name: str) -> str:
    """CamelCase → snake_case."""
    s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', name)
    return re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1).lower()


# ============================================================================
# Model Definitions
# ============================================================================
@dataclass
class DimModel:
    name: str  # dim_customer
    source_tables: List[str]  # Hỗ trợ nhiều bảng
    pk_columns: List[str]
    attribute_columns: List[str]
    scd_type: int = 1  # 1 or 2
    audit_columns: List[str] = field(default_factory=list)
    col_to_table: Dict[str, str] = field(default_factory=dict)  # {col: table}
    join_columns: List[str] = field(default_factory=list)  # Cột dùng để JOIN (cùng tên)
    polymorphic_joins: List[Dict[str, Any]] = field(default_factory=list)  # JOIN kiểu className+classPK


@dataclass
class FactModel:
    name: str  # fact_orders
    source_tables: List[str]
    fk_columns: List[str]
    fk_to_dim: Dict[str, str]  # {customerId: dim_customer}
    measure_columns: List[str]
    measure_agg: Dict[str, str]  # {quantity: SUM}
    grain: str
    col_to_table: Dict[str, str] = field(default_factory=dict)  # {col: table}
    join_columns: List[str] = field(default_factory=list)  # Cột dùng để JOIN (cùng tên)
    degenerate_dims: List[str] = field(default_factory=list)  # Degenerate dimensions (vd: order_number)
    polymorphic_joins: List[Dict[str, Any]] = field(default_factory=list)  # JOIN kiểu className+classPK


# ============================================================================
# SQL Generators
# ============================================================================

def generate_dim_sql_scd2(model: DimModel, cfg: DbConfig) -> str:
    """
    Sinh SQL cho SCD Type 2 dimension.
    Sử dụng dbt snapshot hoặc custom logic với valid_from, valid_to, is_current.
    """
    source_list = ', '.join(model.source_tables)
    pk_keys = [col_to_key(c) for c in model.pk_columns]
    natural_key = model.pk_columns[0] if model.pk_columns else 'id'
    
    lines = [
        f"-- Dimension: {model.name} (SCD Type 2)",
        f"-- Source: {source_list}",
        f"-- Natural Key: {natural_key}",
        "-- NOTE: Consider using dbt snapshot for production SCD2",
        "{{ config(materialized='incremental', schema='dimensions', unique_key='sk_" + model.name.replace('dim_', '') + "') }}",
        "",
    ]
    
    # Source CTE
    if len(model.source_tables) == 1:
        lines.append("with source as (")
        lines.append(f"    select * from {{{{ source('{cfg.schema}', '{model.source_tables[0]}') }}}}")
        lines.append("),")
    else:
        # Multiple sources with join (similar to SCD1)
        for i, src in enumerate(model.source_tables):
            alias = f"src_{src}"
            prefix = "with " if i == 0 else ""
            lines.append(f"{prefix}{alias} as (")
            lines.append(f"    select * from {{{{ source('{cfg.schema}', '{src}') }}}}")
            lines.append("),")
        
        lines.append("")
        lines.append("source as (")
        lines.append("    select")
        
        select_items = []
        first_alias = f"src_{model.source_tables[0]}"
        for col in model.pk_columns + model.attribute_columns:
            tbl = model.col_to_table.get(col, model.source_tables[0])
            alias = f"src_{tbl}"
            select_items.append(f"        {alias}.{col}")
        
        lines.append(",\n".join(select_items))
        lines.append(f"    from {first_alias}")
        poly_by_to = {r["to_table"]: r for r in getattr(model, "polymorphic_joins", [])}
        for src in model.source_tables[1:]:
            alias = f"src_{src}"
            rule = poly_by_to.get(src)
            if rule:
                from_alias = f"src_{rule['from_table']}"
                type_val_escaped = str(rule.get("type_value", "")).replace("'", "''")
                join_cond = f"{from_alias}.{rule['fk_column']} = {alias}.{rule['to_pk_column']} and {from_alias}.{rule['type_column']} = '{type_val_escaped}'"
                lines.append(f"    left join {alias} on {join_cond}")
            elif model.join_columns:
                conditions = [f"{first_alias}.{col} = {alias}.{col}" for col in model.join_columns]
                join_cond = " and ".join(conditions)
                lines.append(f"    left join {alias} on {join_cond}")
            else:
                lines.append(f"    left join {alias} on /* TODO: specify join condition */")
        lines.append("),")
    
    lines.append("")
    
    # Hash để detect thay đổi
    attr_list = ', '.join(model.attribute_columns) if model.attribute_columns else "'static'"
    lines.append("hashed as (")
    lines.append("    select")
    lines.append(f"        {natural_key},")
    for col in model.attribute_columns:
        lines.append(f"        {col},")
    lines.append(f"        md5(cast(coalesce(cast({attr_list} as varchar), '') as varchar)) as row_hash")
    lines.append("    from source")
    lines.append("),")
    lines.append("")
    
    # SCD2 logic
    lines.append("-- Current records from existing dimension")
    lines.append("{% if is_incremental() %}")
    lines.append("current_dim as (")
    lines.append(f"    select * from {{{{ this }}}} where is_current = true")
    lines.append("),")
    lines.append("")
    lines.append("-- Detect changed records")
    lines.append("changes as (")
    lines.append("    select")
    lines.append(f"        h.{natural_key},")
    for col in model.attribute_columns:
        lines.append(f"        h.{col},")
    lines.append("        h.row_hash,")
    lines.append("        case when c.row_hash is null then 'new'")
    lines.append("             when h.row_hash != c.row_hash then 'changed'")
    lines.append("             else 'unchanged' end as change_type")
    lines.append("    from hashed h")
    lines.append(f"    left join current_dim c on h.{natural_key} = c.{col_to_key(natural_key)}")
    lines.append("),")
    lines.append("{% endif %}")
    lines.append("")
    
    # Final select
    lines.append("final as (")
    lines.append("    select")
    lines.append(f"        {{ dbt_utils.generate_surrogate_key(['{natural_key}', 'current_timestamp']) }} as sk_{model.name.replace('dim_', '')},")
    lines.append(f"        {natural_key} as {col_to_key(natural_key)},")
    for col in model.attribute_columns:
        lines.append(f"        {col},")
    lines.append("        current_timestamp as valid_from,")
    lines.append("        cast('9999-12-31' as timestamp) as valid_to,")
    lines.append("        true as is_current,")
    lines.append("        current_timestamp as created_at,")
    lines.append("        current_timestamp as updated_at")
    lines.append("    {% if is_incremental() %}")
    lines.append("    from changes where change_type in ('new', 'changed')")
    lines.append("    {% else %}")
    lines.append("    from hashed")
    lines.append("    {% endif %}")
    lines.append(")")
    lines.append("")
    lines.append("select * from final")
    
    return "\n".join(lines)


def generate_dim_sql(model: DimModel, cfg: DbConfig) -> str:
    """Sinh SQL cho dimension table (hỗ trợ nhiều source tables)."""
    if model.scd_type == 2:
        return generate_dim_sql_scd2(model, cfg)
    
    source_list = ', '.join(model.source_tables)
    lines = [
        f"-- Dimension: {model.name}",
        f"-- Source: {source_list}",
        f"-- SCD Type: {model.scd_type}",
        "{{ config(materialized='table', schema='dimensions') }}",
        "",
    ]
    
    # Tạo CTE cho từng source table
    for i, src in enumerate(model.source_tables):
        alias = f"src_{src}" if len(model.source_tables) > 1 else "source"
        lines.append(f"with {alias} as (" if i == 0 else f"{alias} as (")
        lines.append(f"    select * from {{{{ source('{cfg.schema}', '{src}') }}}}")
        lines.append(")," if i < len(model.source_tables) - 1 or len(model.source_tables) > 1 else "),")
    
    # Nếu nhiều bảng, cần JOIN
    if len(model.source_tables) > 1:
        lines.append("")
        lines.append("joined as (")
        lines.append("    select")
        
        # Xác định cột từ bảng nào
        select_items = []
        for col in model.pk_columns + model.attribute_columns:
            tbl = model.col_to_table.get(col, model.source_tables[0])
            alias = f"src_{tbl}"
            key_name = col_to_key(col) if col in model.pk_columns else col
            if col in model.pk_columns:
                select_items.append(f"        {alias}.{col} as {key_name}")
            else:
                select_items.append(f"        {alias}.{col}")
        
        for col in model.audit_columns:
            select_items.append(f"        {col}")
        
        lines.append(",\n".join(select_items))
        
        # FROM + JOIN
        first_alias = f"src_{model.source_tables[0]}"
        lines.append(f"    from {first_alias}")
        poly_by_to = {r["to_table"]: r for r in getattr(model, "polymorphic_joins", [])}
        for src in model.source_tables[1:]:
            alias = f"src_{src}"
            rule = poly_by_to.get(src)
            if rule:
                from_alias = f"src_{rule['from_table']}"
                type_val_escaped = str(rule.get("type_value", "")).replace("'", "''")
                join_cond = f"{from_alias}.{rule['fk_column']} = {alias}.{rule['to_pk_column']} and {from_alias}.{rule['type_column']} = '{type_val_escaped}'"
                lines.append(f"    left join {alias} on {join_cond}")
            elif model.join_columns:
                conditions = [f"{first_alias}.{col} = {alias}.{col}" for col in model.join_columns]
                join_cond = " and ".join(conditions)
                lines.append(f"    left join {alias} on {join_cond}")
            else:
                lines.append(f"    left join {alias} on /* TODO: specify join condition */")
        lines.append("),")
        lines.append("")
        lines.append("final as (")
        lines.append("    select * from joined")
        lines.append(")")
    else:
        # Một bảng duy nhất
        lines.append("")
        lines.append("renamed as (")
        lines.append("    select")
        
        select_items = []
        for col in model.pk_columns:
            key_name = col_to_key(col)
            select_items.append(f"        {col} as {key_name}")
        
        for col in model.attribute_columns:
            select_items.append(f"        {col}")
        
        for col in model.audit_columns:
            select_items.append(f"        {col}")
        
        lines.append(",\n".join(select_items))
        lines.append("    from source")
        lines.append("),")
        lines.append("")
        lines.append("final as (")
        lines.append("    select * from renamed")
        lines.append(")")
    
    lines.append("")
    lines.append("select * from final")
    
    return "\n".join(lines)


def generate_fact_sql(model: FactModel, cfg: DbConfig) -> str:
    """Sinh SQL cho fact table (hỗ trợ nhiều source tables với JOIN)."""
    lines = [
        f"-- Fact: {model.name}",
        f"-- Source: {', '.join(model.source_tables)}",
        f"-- Grain: {model.grain}",
        "{{ config(materialized='table', schema='facts') }}",
        "",
    ]
    
    # Source CTEs
    for i, src in enumerate(model.source_tables):
        alias = f"src_{src}" if len(model.source_tables) > 1 else "source"
        prefix = "with " if i == 0 else ""
        lines.append(f"{prefix}{alias} as (")
        lines.append(f"    select * from {{{{ source('{cfg.schema}', '{src}') }}}}")
        lines.append(")," if i < len(model.source_tables) - 1 else "),")
    
    lines.append("")
    
    # Nếu nhiều bảng, cần JOIN
    if len(model.source_tables) > 1:
        lines.append("joined as (")
        lines.append("    select")
        
        select_items = []
        first_alias = f"src_{model.source_tables[0]}"
        
        # FK columns → _key
        for col in model.fk_columns:
            tbl = model.col_to_table.get(col, model.source_tables[0])
            alias = f"src_{tbl}"
            key_name = col_to_key(col)
            dim_ref = model.fk_to_dim.get(col, "")
            comment = f"  -- → {dim_ref}" if dim_ref else ""
            select_items.append(f"        {alias}.{col} as {key_name}{comment}")
        
        # Measure columns
        for col in model.measure_columns:
            tbl = model.col_to_table.get(col, model.source_tables[0])
            alias = f"src_{tbl}"
            agg = model.measure_agg.get(col, "SUM")
            select_items.append(f"        {alias}.{col}  -- {agg}")
        
        # Degenerate Dimensions
        for col in model.degenerate_dims:
            tbl = model.col_to_table.get(col, model.source_tables[0])
            alias = f"src_{tbl}"
            select_items.append(f"        {alias}.{col}  -- degenerate dim")
        
        lines.append(",\n".join(select_items))
        
        # FROM + JOIN
        lines.append(f"    from {first_alias}")
        poly_by_to = {r["to_table"]: r for r in getattr(model, "polymorphic_joins", [])}
        for src in model.source_tables[1:]:
            alias = f"src_{src}"
            rule = poly_by_to.get(src)
            if rule:
                from_alias = f"src_{rule['from_table']}"
                type_val_escaped = str(rule.get("type_value", "")).replace("'", "''")
                join_cond = f"{from_alias}.{rule['fk_column']} = {alias}.{rule['to_pk_column']} and {from_alias}.{rule['type_column']} = '{type_val_escaped}'"
                lines.append(f"    left join {alias} on {join_cond}")
            elif model.join_columns:
                conditions = [f"{first_alias}.{col} = {alias}.{col}" for col in model.join_columns]
                join_cond = " and ".join(conditions)
                lines.append(f"    left join {alias} on {join_cond}")
            else:
                lines.append(f"    left join {alias} on /* TODO: specify join condition */")
        lines.append("),")
        lines.append("")
        lines.append("final as (")
        lines.append("    select * from joined")
        lines.append(")")
    else:
        # Một bảng duy nhất
        lines.append("final as (")
        lines.append("    select")
        
        select_items = []
        
        # FK columns → _key
        for col in model.fk_columns:
            key_name = col_to_key(col)
            dim_ref = model.fk_to_dim.get(col, "")
            comment = f"  -- → {dim_ref}" if dim_ref else ""
            select_items.append(f"        {col} as {key_name}{comment}")
        
        # Measure columns
        for col in model.measure_columns:
            agg = model.measure_agg.get(col, "SUM")
            select_items.append(f"        {col}  -- {agg}")
        
        # Degenerate Dimensions
        for col in model.degenerate_dims:
            select_items.append(f"        {col}  -- degenerate dim")
        
        lines.append(",\n".join(select_items))
        lines.append("    from source")
        lines.append(")")
    
    lines.append("")
    lines.append("select * from final")
    
    return "\n".join(lines)


def _auto_describe_column(col_name: str, col_type: str = "", role: str = "") -> str:
    """
    Auto-generate description cho column dựa trên tên và type.
    role: 'pk', 'fk', 'attribute', 'measure'
    """
    lower = col_name.lower()
    
    # Role-based descriptions
    if role == "pk":
        return f"Primary/surrogate key from {col_name}"
    elif role == "fk":
        return f"Foreign key reference from {col_name}"
    
    # Pattern-based descriptions
    if "created" in lower and ("at" in lower or "date" in lower):
        return "Record creation timestamp"
    elif "updated" in lower and ("at" in lower or "date" in lower):
        return "Record last update timestamp"
    elif "deleted" in lower and ("at" in lower or "date" in lower):
        return "Soft delete timestamp"
    elif "email" in lower:
        return "Email address"
    elif "phone" in lower:
        return "Phone number"
    elif "name" == lower or lower.endswith("_name") or lower.endswith("name"):
        return "Name field"
    elif "address" in lower:
        return "Address information"
    elif "city" in lower:
        return "City"
    elif "country" in lower:
        return "Country"
    elif "state" in lower or "province" in lower:
        return "State/Province"
    elif "zip" in lower or "postal" in lower:
        return "Postal/ZIP code"
    elif "price" in lower:
        return "Price value"
    elif "amount" in lower or "total" in lower:
        return "Amount/total value"
    elif "quantity" in lower or "qty" in lower:
        return "Quantity"
    elif "discount" in lower:
        return "Discount value"
    elif "status" in lower:
        return "Status indicator"
    elif "type" in lower or "category" in lower:
        return "Type/Category classification"
    elif "date" in lower:
        return "Date field"
    elif "is_" in lower or lower.startswith("has_"):
        return "Boolean flag"
    elif "description" in lower or "desc" == lower:
        return "Description text"
    elif "note" in lower or "comment" in lower:
        return "Notes/Comments"
    elif role == "measure":
        return f"Measure: {col_name}"
    elif role == "attribute":
        return f"Attribute: {col_name}"
    
    return f"Column: {col_name}"


def generate_schema_yml(dims: List[DimModel], facts: List[FactModel]) -> str:
    """Sinh schema.yml cho dbt với column descriptions."""
    data = {"version": 2, "models": []}
    
    for dim in dims:
        sources = ', '.join(dim.source_tables)
        model_entry = {
            "name": dim.name,
            "description": f"Dimension table from {sources}. SCD Type {dim.scd_type}.",
            "columns": [],
        }
        # PK columns
        for col in dim.pk_columns:
            model_entry["columns"].append({
                "name": col_to_key(col),
                "description": _auto_describe_column(col, role="pk"),
                "tests": ["unique", "not_null"],
            })
        # Attribute columns
        for col in dim.attribute_columns:
            model_entry["columns"].append({
                "name": col,
                "description": _auto_describe_column(col, role="attribute"),
            })
        # Audit columns
        for col in dim.audit_columns:
            model_entry["columns"].append({
                "name": col,
                "description": _auto_describe_column(col),
            })
        data["models"].append(model_entry)
    
    for fact in facts:
        model_entry = {
            "name": fact.name,
            "description": f"Fact table. Grain: {fact.grain}",
            "columns": [],
        }
        # FK columns
        for col in fact.fk_columns:
            dim_ref = fact.fk_to_dim.get(col, "")
            desc = f"Foreign key → {dim_ref}" if dim_ref else _auto_describe_column(col, role="fk")
            model_entry["columns"].append({
                "name": col_to_key(col),
                "description": desc,
                "tests": ["not_null"],
            })
        # Measure columns
        for col in fact.measure_columns:
            agg = fact.measure_agg.get(col, "SUM")
            model_entry["columns"].append({
                "name": col,
                "description": f"{_auto_describe_column(col, role='measure')} (agg: {agg})",
            })
        # Degenerate Dimensions
        for col in fact.degenerate_dims:
            model_entry["columns"].append({
                "name": col,
                "description": f"Degenerate dimension: {_auto_describe_column(col)}",
            })
        data["models"].append(model_entry)
    
    return yaml.dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)


def generate_lineage_mermaid(dims: List[DimModel], facts: List[FactModel]) -> str:
    """
    Sinh Mermaid flowchart diagram cho data lineage.
    Source Tables → Dimensions → Facts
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
    
    # Thu thập source tables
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
            scd_label = f" SCD{dim.scd_type}" if dim.scd_type == 2 else ""
            lines.append(f"        {dim.name}[\"{dim.name}{scd_label}\"]")
        lines.append("    end")
        lines.append("")
    
    # Facts
    if facts:
        lines.append("    subgraph Facts[\"📊 Facts\"]")
        for fact in facts:
            lines.append(f"        {fact.name}[\"{fact.name}\"]")
        lines.append("    end")
        lines.append("")
    
    # Connections: Source → Dimension
    lines.append("    %% Source → Dimension")
    for dim in dims:
        for src in dim.source_tables:
            lines.append(f"    src_{src} --> {dim.name}")
    
    # Connections: Source → Fact
    lines.append("")
    lines.append("    %% Source → Fact")
    for fact in facts:
        for src in fact.source_tables:
            lines.append(f"    src_{src} --> {fact.name}")
    
    # Connections: Dimension → Fact (via FK)
    lines.append("")
    lines.append("    %% Dimension → Fact (FK references)")
    for fact in facts:
        for fk, dim_name in fact.fk_to_dim.items():
            # Kiểm tra dim có tồn tại
            if any(d.name == dim_name for d in dims):
                lines.append(f"    {dim_name} -.-> {fact.name}")
    
    # Apply styling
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


def _raw_table_name(tbl: str) -> str:
    """Bỏ prefix stg_ nếu có."""
    return tbl[4:] if tbl.startswith("stg_") else tbl


def generate_sources_yml(dims: List[DimModel], facts: List[FactModel], cfg: DbConfig) -> str:
    """
    Sinh dbt sources.yml từ các source tables đã sử dụng.
    source_schema: schema chứa raw tables (vd: raw). None = dùng schema.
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
            tables_list.append({"name": raw, "description": f"Raw source table: {raw}"})

    src_schema = cfg.source_schema if getattr(cfg, "source_schema", None) else cfg.schema
    data = {
        "version": 2,
        "sources": [
            {
                "name": cfg.schema,
                "database": cfg.database,
                "schema": src_schema,
                "description": f"Raw source tables from {cfg.dbtype} (schema: {src_schema})",
                "tables": tables_list,
            }
        ]
    }
    
    return yaml.dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)


# ============================================================================
# Session Save/Load
# ============================================================================
SESSION_FILE = CONFIG_DIR / "session.yml"


def _dim_to_dict(dim: DimModel) -> dict:
    """Convert DimModel to dict for YAML serialization."""
    return {
        "name": dim.name,
        "source_tables": dim.source_tables,
        "pk_columns": dim.pk_columns,
        "attribute_columns": dim.attribute_columns,
        "scd_type": dim.scd_type,
        "audit_columns": dim.audit_columns,
        "col_to_table": dim.col_to_table,
        "join_columns": dim.join_columns,
        "polymorphic_joins": dim.polymorphic_joins,
    }


def _dict_to_dim(d: dict) -> DimModel:
    """Convert dict to DimModel."""
    return DimModel(
        name=d["name"],
        source_tables=d.get("source_tables", []),
        pk_columns=d.get("pk_columns", []),
        attribute_columns=d.get("attribute_columns", []),
        scd_type=d.get("scd_type", 1),
        audit_columns=d.get("audit_columns", []),
        col_to_table=d.get("col_to_table", {}),
        join_columns=d.get("join_columns", []),
        polymorphic_joins=d.get("polymorphic_joins", []),
    )


def _fact_to_dict(fact: FactModel) -> dict:
    """Convert FactModel to dict for YAML serialization."""
    return {
        "name": fact.name,
        "source_tables": fact.source_tables,
        "fk_columns": fact.fk_columns,
        "fk_to_dim": fact.fk_to_dim,
        "measure_columns": fact.measure_columns,
        "measure_agg": fact.measure_agg,
        "grain": fact.grain,
        "col_to_table": fact.col_to_table,
        "join_columns": fact.join_columns,
        "degenerate_dims": fact.degenerate_dims,
        "polymorphic_joins": fact.polymorphic_joins,
    }


def _dict_to_fact(d: dict) -> FactModel:
    """Convert dict to FactModel."""
    return FactModel(
        name=d["name"],
        source_tables=d.get("source_tables", []),
        fk_columns=d.get("fk_columns", []),
        fk_to_dim=d.get("fk_to_dim", {}),
        measure_columns=d.get("measure_columns", []),
        measure_agg=d.get("measure_agg", {}),
        grain=d.get("grain", ""),
        col_to_table=d.get("col_to_table", {}),
        join_columns=d.get("join_columns", []),
        degenerate_dims=d.get("degenerate_dims", []),
        polymorphic_joins=d.get("polymorphic_joins", []),
    )


def save_session(dims: List[DimModel], facts: List[FactModel]):
    """Lưu session hiện tại ra file YAML."""
    data = {
        "dimensions": [_dim_to_dict(d) for d in dims],
        "facts": [_fact_to_dict(f) for f in facts],
    }
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"\n  ✓ Đã lưu session: {SESSION_FILE}")


def load_session() -> Tuple[List[DimModel], List[FactModel]]:
    """Load session từ file YAML."""
    if not SESSION_FILE.exists():
        return [], []
    
    try:
        data = yaml.safe_load(SESSION_FILE.read_text(encoding="utf-8"))
        dims = [_dict_to_dim(d) for d in data.get("dimensions", [])]
        facts = [_dict_to_fact(f) for f in data.get("facts", [])]
        return dims, facts
    except Exception as e:
        print(f"  ⚠ Không thể load session: {e}")
        return [], []


def get_existing_dims_on_disk() -> List[str]:
    """Lấy danh sách dims đã tạo trên disk."""
    if not DIM_DIR.exists():
        return []
    return [f.stem for f in DIM_DIR.glob("*.sql")]


def validate_fk_dim_mapping(fk_to_dim: Dict[str, str], session_dims: List[str]) -> List[str]:
    """
    Validate FK→DIM mapping.
    Returns: list of warning messages.
    """
    disk_dims = get_existing_dims_on_disk()
    all_dims = set(session_dims) | set(disk_dims)
    
    warnings = []
    for fk, dim in fk_to_dim.items():
        if dim not in all_dims:
            if disk_dims or session_dims:
                warnings.append(f"⚠ {fk} → {dim}: Dimension '{dim}' chưa tồn tại (session/disk)")
    return warnings


def smart_suggest_dim(fk_col: str, available_dims: List[str]) -> Tuple[str, str]:
    """
    Smart suggestion cho FK→DIM dựa trên pattern matching.
    
    Returns: (suggested_dim, match_type)
    match_type: 'exact', 'partial', 'default'
    """
    # Normalize FK column name để tìm entity
    # customerId → customer, product_id → product, orderId → order
    normalized = fk_col.lower()
    
    # Loại bỏ suffix id
    if normalized.endswith('id'):
        entity = normalized[:-2]  # customerId → customer
    elif normalized.endswith('_id'):
        entity = normalized[:-3]  # customer_id → customer
    else:
        entity = normalized
    
    # Loại bỏ prefix như fk_
    if entity.startswith('fk_'):
        entity = entity[3:]
    
    # Tìm dim khớp trong available_dims
    for dim in available_dims:
        dim_lower = dim.lower()
        # Exact match: dim_customer vs customer
        if dim_lower == f"dim_{entity}":
            return dim, "exact"
        # Partial: entity nằm trong tên dim
        if entity in dim_lower:
            return dim, "partial"
    
    # Default: tạo tên mới
    default_dim = f"dim_{entity}"
    return default_dim, "default"


def show_session(dims: List[DimModel], facts: List[FactModel]):
    """Hiển thị session hiện tại."""
    print("\n  ═══════════════════════════════════════════════════════════════")
    print("  📋 SESSION HIỆN TẠI")
    print("  ═══════════════════════════════════════════════════════════════")
    
    if not dims and not facts:
        print("  (Chưa có model nào)")
        return
    
    if dims:
        print("\n  📦 DIMENSIONS:")
        for i, dim in enumerate(dims, 1):
            pk_display = ', '.join(f'{c}→{col_to_key(c)}' for c in dim.pk_columns)
            print(f"  [{i}] {dim.name}")
            print(f"      Source: {', '.join(dim.source_tables)}")
            print(f"      PK: {pk_display}")
            print(f"      Attributes: {len(dim.attribute_columns)} cột")
    
    if facts:
        print("\n  📊 FACTS:")
        for i, fact in enumerate(facts, 1):
            fk_display = ', '.join(f'{c}→{fact.fk_to_dim.get(c, "?")}' for c in fact.fk_columns)
            print(f"  [{i}] {fact.name}")
            print(f"      Source: {', '.join(fact.source_tables)}")
            print(f"      FK: {fk_display}")
            print(f"      Measures: {len(fact.measure_columns)} cột")
            print(f"      Grain: {fact.grain}")


# ============================================================================
# CLI Helpers
# ============================================================================
def _parse_choices(s: str, max_val: int, strict: bool = False) -> Tuple[List[int], List[str]]:
    """
    Parse '1-11,14' → ([1,2,...,11,14], [])
    Hỗ trợ:
    - Số đơn: 1, 3, 5
    - Khoảng liền kề: 1-11 (tương đương 1,2,3,...,11)
    - Kết hợp: 1-11,14
    Trả về (valid_indices, invalid_parts). Tự động loại bỏ trùng, sắp xếp theo thứ tự xuất hiện.
    """
    seen = set()
    result = []  # giữ thứ tự
    invalid = []

    def add_num(num: int) -> bool:
        """Thêm số nếu hợp lệ. Return True nếu hợp lệ."""
        if 1 <= num <= max_val:
            if num not in seen:
                seen.add(num)
                result.append(num)
            return True
        return False

    for part in s.split(","):
        part = part.strip()
        if not part:
            continue

        # Thử parse dạng "a-b" (khoảng)
        if "-" in part:
            pieces = part.split("-", 1)
            if len(pieces) == 2 and pieces[0].strip().isdigit() and pieces[1].strip().isdigit():
                a, b = int(pieces[0].strip()), int(pieces[1].strip())
                if a <= b:
                    range_invalid = []
                    for n in range(a, b + 1):
                        if not add_num(n):
                            range_invalid.append(str(n))
                    if range_invalid:
                        invalid.extend(range_invalid)
                    continue
            # Không phải khoảng hợp lệ → coi là invalid
            invalid.append(part)
            continue

        # Số đơn
        if part.isdigit():
            num = int(part)
            if not add_num(num):
                invalid.append(part)
        else:
            invalid.append(part)

    return result, invalid


def _display_tables(tables: List[str]):
    print(f"\n  Available tables ({len(tables)}):")
    print("  ─────────────────────────────────────────────────────────────")
    for i, t in enumerate(tables, 1):
        print(f"  [{i:>2}] {t}")
    print("  ─────────────────────────────────────────────────────────────")


def _display_columns(columns: List[Tuple[str, str]], pk_cols: List[str], fk_cols: List[str]):
    print(f"\n  Columns ({len(columns)}):")
    print("  ─────────────────────────────────────────────────────────────")
    print(f"  {'#':<4} {'Column':<30} {'Type':<20} {'Key'}")
    print("  ─────────────────────────────────────────────────────────────")
    pk_set, fk_set = set(pk_cols), set(fk_cols)
    for i, (name, dtype) in enumerate(columns, 1):
        key = ""
        if name in pk_set:
            key = "PK"
        elif name in fk_set:
            key = "FK"
        print(f"  [{i:<2}] {name:<30} {dtype:<20} {key}")
    print("  ─────────────────────────────────────────────────────────────")


def _display_columns_with_table(columns: List[Tuple[str, str]], col_to_table: Dict[str, str], title: str = "Columns"):
    """Hiển thị columns với tên bảng nguồn, định dạng đẹp."""
    print(f"\n  {title} ({len(columns)} cột):")
    print("  ─────────────────────────────────────────────────────────────")
    print(f"  {'#':<4} {'Column':<25} {'Type':<22} {'Table'}")
    print("  ─────────────────────────────────────────────────────────────")
    for i, (name, dtype) in enumerate(columns, 1):
        tbl = col_to_table.get(name, "")
        print(f"  [{i:<2}] {name:<25} {dtype:<22} {tbl}")
    print("  ─────────────────────────────────────────────────────────────")


def _select_columns_strict(prompt: str, columns: List[Tuple[str, str]], allow_empty: bool = False) -> List[str]:
    """
    Cho user chọn cột bằng số thứ tự.
    - Hỗ trợ khoảng: 1-11,14 (chọn 1 đến 11 và 14)
    - Bắt buộc nhập đúng (nếu allow_empty=False)
    - Tự động loại bỏ số trùng
    """
    hint = " (VD: 1-11,14 = chọn 1 đến 11 và cột 14)"
    while True:
        choice = input(f"  {prompt}{hint}: ").strip()
        if not choice:
            if allow_empty:
                return []
            print("    ⚠ Bắt buộc chọn ít nhất 1 cột!")
            continue
        
        indices, invalid = _parse_choices(choice, len(columns))
        
        if invalid:
            print(f"    ⚠ Số không hợp lệ: {', '.join(invalid)} (phạm vi 1-{len(columns)})")
            print("    → Vui lòng nhập lại!")
            continue
        
        if not indices:
            if allow_empty:
                return []
            print("    ⚠ Bắt buộc chọn ít nhất 1 cột!")
            continue
        
        return [columns[i-1][0] for i in indices]


def _select_columns_lenient(prompt: str, columns: List[Tuple[str, str]]) -> List[str]:
    """
    Cho user chọn cột bằng số thứ tự (lenient mode).
    - Hỗ trợ khoảng: 1-11,14
    - Số không hợp lệ → tự động bỏ qua (chỉ cảnh báo)
    - Cho phép rỗng
    """
    hint = " (VD: 1-11,14)"
    choice = input(f"  {prompt}{hint}: ").strip()
    if not choice:
        return []
    
    indices, invalid = _parse_choices(choice, len(columns))
    
    if invalid:
        print(f"    ⚠ Đã bỏ qua số không hợp lệ: {', '.join(invalid)}")
    
    return [columns[i-1][0] for i in indices]


def _gather_columns(cur, cfg: DbConfig, source_tables: List[str]):
    """
    Gộp columns từ nhiều bảng, lọc metadata.
    Returns: (all_columns, col_to_table, pk_cols, fk_cols, excluded_count)
    """
    all_columns: List[Tuple[str, str, str]] = []  # (col, dtype, table)
    col_to_table: Dict[str, str] = {}
    all_pk_from_db: List[str] = []
    all_fk_from_db: List[str] = []
    excluded_count = 0
    
    for src in source_tables:
        cols = list_columns(cur, cfg, src)
        pk = get_pk_columns(cur, cfg, src)
        fk = get_fk_columns(cur, cfg, src)
        
        for col, dtype in cols:
            if _is_metadata_column(col):
                excluded_count += 1
                continue  # Bỏ qua cột metadata
            if col not in col_to_table:  # Tránh trùng lặp
                all_columns.append((col, dtype, src))
                col_to_table[col] = src
        
        # Lọc PK/FK cũng không nên chứa metadata
        all_pk_from_db.extend([p for p in pk if not _is_metadata_column(p)])
        all_fk_from_db.extend([f for f in fk if not _is_metadata_column(f)])
    
    return all_columns, col_to_table, all_pk_from_db, all_fk_from_db, excluded_count


def _find_common_columns(cur, cfg: DbConfig, source_tables: List[str]) -> List[Tuple[str, str]]:
    """
    Tìm các cột chung giữa các bảng (cho JOIN suggestion).
    Returns: [(column_name, data_type), ...]
    """
    if len(source_tables) < 2:
        return []
    
    # Lấy columns của từng bảng
    table_cols: Dict[str, Dict[str, str]] = {}  # {table: {col: dtype}}
    for src in source_tables:
        cols = list_columns(cur, cfg, src)
        table_cols[src] = {col: dtype for col, dtype in cols if not _is_metadata_column(col)}
    
    # Tìm cột chung
    first_table = source_tables[0]
    common = []
    for col, dtype in table_cols[first_table].items():
        # Kiểm tra cột có trong tất cả các bảng khác không
        if all(col in table_cols[t] for t in source_tables[1:]):
            common.append((col, dtype))
    
    return common


# Pattern tên cột cho polymorphic / generic reference (className + classPK → bảng đích)
POLYMORPHIC_TYPE_COL_PATTERNS = [
    "classname", "class_type", "entitytype", "object_type", "ref_type", "entity_type",
]
POLYMORPHIC_FK_COL_PATTERNS = [
    "classpk", "class_pk", "object_id", "entity_id", "reference_id", "ref_id", "target_id",
]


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
    cur, cfg: DbConfig, table: str, type_column: str, limit: int = 20
) -> List[str]:
    """
    Query distinct values from type column to suggest valid polymorphic types.
    
    Args:
        cur: Database cursor
        cfg: Database configuration
        table: Source table name
        type_column: Column containing type/class names
        limit: Maximum number of values to return
    
    Returns:
        List of distinct non-null values, sorted alphabetically
    """
    try:
        # Build query based on DBMS type
        if cfg.dbtype == "postgres":
            query = f"""
                SELECT DISTINCT {type_column}
                FROM {cfg.schema}.{table}
                WHERE {type_column} IS NOT NULL
                ORDER BY {type_column}
                LIMIT {limit}
            """
        elif cfg.dbtype == "mysql":
            query = f"""
                SELECT DISTINCT {type_column}
                FROM {cfg.database}.{table}
                WHERE {type_column} IS NOT NULL
                ORDER BY {type_column}
                LIMIT {limit}
            """
        elif cfg.dbtype == "sqlserver":
            query = f"""
                SELECT DISTINCT TOP {limit} {type_column}
                FROM {cfg.schema}.{table}
                WHERE {type_column} IS NOT NULL
                ORDER BY {type_column}
            """
        elif cfg.dbtype == "snowflake":
            query = f"""
                SELECT DISTINCT {type_column}
                FROM {cfg.database}.{cfg.schema}.{table}
                WHERE {type_column} IS NOT NULL
                ORDER BY {type_column}
                LIMIT {limit}
            """
        elif cfg.dbtype == "bigquery":
            query = f"""
                SELECT DISTINCT {type_column}
                FROM `{cfg.database}.{cfg.schema}.{table}`
                WHERE {type_column} IS NOT NULL
                ORDER BY {type_column}
                LIMIT {limit}
            """
        else:
            return []
        
        cur.execute(query)
        results = cur.fetchall()
        return [str(row[0]) for row in results if row[0]]
    
    except Exception as e:
        # Rollback transaction if query fails (important for PostgreSQL)
        try:
            if hasattr(cur, 'connection') and hasattr(cur.connection, 'rollback'):
                cur.connection.rollback()
        except:
            pass  # Ignore rollback errors
        # Silently fail if query doesn't work (e.g., table empty, column doesn't exist)
        return []


def _calculate_match_confidence(type_value: str, table_name: str) -> float:
    """
    Calculate confidence score for matching a type value to a table name.
    
    Args:
        type_value: Value from type column (e.g., 'vn.ctu.edu.cfla.model.LichThi')
        table_name: Target table name (e.g., 'cfla_LichThi')
    
    Returns:
        Confidence score between 0.0 and 1.0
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


def _find_polymorphic_join_candidates(
    cur, cfg: DbConfig, source_tables: List[str]
) -> List[Dict[str, Any]]:
    """
    Phát hiện cặp bảng có thể JOIN theo kiểu polymorphic: type_column + fk_column → bảng đích.PK.
    VD: SUKIEN_SuKien.className + SUKIEN_SuKien.classPK → cfla_LichThi.lichThiId
    (khi className = 'vn.ctu.edu.cfla.model.LichThi').
    
    Enhanced: Automatically discovers actual type values from database and calculates match confidence.
    
    Returns: [{
        "from_table", "to_table", "type_column", "fk_column", "to_pk_column",
        "discovered_values": List[str],  # Actual values from DB
        "matched_value": str,             # Best match for this to_table
        "confidence": float,              # 0.0-1.0
    }, ...]
    """
    if len(source_tables) < 2:
        return []

    # Lấy columns và PK của từng bảng
    table_columns: Dict[str, List[str]] = {}
    table_pks: Dict[str, List[str]] = {}
    for src in source_tables:
        cols = list_columns(cur, cfg, src)
        table_columns[src] = [c for c, _ in cols if not _is_metadata_column(c)]
        table_pks[src] = get_pk_columns(cur, cfg, src)

    candidates = []
    for from_tbl in source_tables:
        cols = table_columns[from_tbl]
        type_cols = [c for c in cols if _column_matches_patterns(c, POLYMORPHIC_TYPE_COL_PATTERNS)]
        fk_cols = [c for c in cols if _column_matches_patterns(c, POLYMORPHIC_FK_COL_PATTERNS)]
        if not type_cols or not fk_cols:
            continue
        
        # Lấy cặp (type_col, fk_col) ưu tiên className + classPK
        type_col = type_cols[0]
        fk_col = fk_cols[0]
        
        # Discover actual values from database
        discovered_values = _discover_polymorphic_values(cur, cfg, from_tbl, type_col, limit=20)
        
        for to_tbl in source_tables:
            if to_tbl == from_tbl:
                continue
            pks = table_pks[to_tbl]
            if not pks:
                continue
            to_pk = pks[0]
            
            # Find best matching value for this target table
            best_match = ""
            best_confidence = 0.0
            
            if discovered_values:
                # Calculate confidence for each discovered value
                for val in discovered_values:
                    confidence = _calculate_match_confidence(val, to_tbl)
                    if confidence > best_confidence:
                        best_confidence = confidence
                        best_match = val
            
            # Fallback to simple suggestion if no good match found
            if best_confidence < 0.5:
                best_match = _suggest_type_value_from_table(to_tbl)
                best_confidence = 0.3  # Low confidence for fallback
            
            candidates.append({
                "from_table": from_tbl,
                "to_table": to_tbl,
                "type_column": type_col,
                "fk_column": fk_col,
                "to_pk_column": to_pk,
                "discovered_values": discovered_values,
                "matched_value": best_match,
                "confidence": best_confidence,
            })
    
    return candidates



# Legacy function for backward compatibility
def _select_columns(prompt: str, columns: List[Tuple[str, str]], allow_empty: bool = False) -> List[str]:
    """Wrapper for backward compatibility."""
    if allow_empty:
        return _select_columns_lenient(prompt, columns)
    return _select_columns_strict(prompt, columns, allow_empty=False)


# ============================================================================
# Main Flows
# ============================================================================
def show_config_template():
    """Hiển thị mẫu file config."""
    template = """# db_config.yml - Cấu hình kết nối database
db:
  type: postgres          # postgres / mysql
  host: localhost
  port: 5432
  user: your_user
  password: your_password
  database: your_db
  schema: public          # optional, default: public
"""
    print("\n  📄 Mẫu file config (db_config.yml):")
    print("  ─────────────────────────────────────────────────────────────")
    print(template)
    print("  ─────────────────────────────────────────────────────────────")
    print("  Các field bắt buộc: type, host, port, user, password, database")


def create_dimension(cfg: DbConfig, tables: List[str], cur) -> Optional[DimModel]:
    """Flow tạo Dimension (hỗ trợ nhiều source tables)."""
    print("\n  ═══════════════════════════════════════════════════════════════")
    print("  📦 TẠO DIMENSION TABLE")
    print("  ═══════════════════════════════════════════════════════════════")
    
    # Step 2: Nhập tên dimension
    dim_name = input("\n  Nhập tên dimension (vd: dim_customer): ").strip()
    if not dim_name:
        return None
    if not dim_name.startswith("dim_"):
        dim_name = f"dim_{dim_name}"
    
    # Step 3: Chọn source tables (có thể nhiều)
    _display_tables(tables)
    choice = input("  Chọn source table(s) (số hoặc khoảng, VD: 1-3,5): ").strip()
    indices, invalid = _parse_choices(choice, len(tables))
    if invalid:
        print(f"    ⚠ Bỏ qua số không hợp lệ: {', '.join(invalid)}")
    if not indices:
        print("    ⚠ Không chọn bảng nào.")
        return None
    source_tables = [tables[i - 1] for i in indices]
    print(f"    → Đã chọn: {', '.join(source_tables)}")
    
    # Step 3.5: Nếu nhiều bảng, gợi ý JOIN condition
    join_columns: List[str] = []
    if len(source_tables) > 1:
        common_cols = _find_common_columns(cur, cfg, source_tables)
        if common_cols:
            print(f"\n  🔗 Phát hiện {len(common_cols)} cột chung giữa các bảng (dùng để JOIN):")
            print("  ─────────────────────────────────────────────────────────────")
            for i, (col, dtype) in enumerate(common_cols, 1):
                print(f"  [{i}] {col} ({dtype})")
            print("  ─────────────────────────────────────────────────────────────")
            join_choice = input("  Chọn cột JOIN (VD: 1-2 hoặc 1,3; 0 = không chọn; Enter = dùng cột đầu): ").strip()
            if join_choice == "0":
                join_columns = []
                print("    → Không chọn cột JOIN (chỉnh tay trong file SQL sau).")
            elif join_choice:
                join_indices, _ = _parse_choices(join_choice, len(common_cols))
                join_columns = [common_cols[i-1][0] for i in join_indices] if join_indices else [common_cols[0][0]]
                print(f"    → JOIN ON: {', '.join(join_columns)}")
            else:
                join_columns = [common_cols[0][0]]
                print(f"    → JOIN ON: {', '.join(join_columns)}")
        else:
            print("\n  ⚠️  Không tìm thấy cột chung giữa các bảng.")
            print("      Bạn cần chỉnh sửa JOIN condition trong file SQL output.")
    
    
    # Step 3.6: Hỏi user về polymorphic joins với numbered selection
    polymorphic_joins: List[Dict[str, Any]] = []
    if len(source_tables) > 1:
        print("\n  ─────────────────────────────────────────────────────────────")
        print("  🔗 POLYMORPHIC JOINS (tùy chọn)")
        print("  ─────────────────────────────────────────────────────────────")
        print("  Polymorphic join: JOIN dựa trên cặp (type_column, fk_column)")
        print("  VD: className='vn.ctu.edu.cfla.model.LichThi' AND classPK=lichThiId")
        print("  ─────────────────────────────────────────────────────────────")
        
        has_poly = input("\n  Có polymorphic joins không? [y/N]: ").strip().lower()
        
        if has_poly == "y":
            print("\n  Cấu hình polymorphic joins:")
            
            # Pre-load columns for all source tables to avoid repeated queries
            table_columns_cache: Dict[str, List[Tuple[str, str]]] = {}
            table_pks_cache: Dict[str, List[str]] = {}
            
            try:
                for src in source_tables:
                    table_columns_cache[src] = list_columns(cur, cfg, src)
                    table_pks_cache[src] = get_pk_columns(cur, cfg, src)
            except Exception as e:
                print(f"    ⚠️  Lỗi khi load thông tin bảng: {e}")
                print("    Bỏ qua polymorphic joins")
            else:
                while True:
                    print("\n  ─────────────────────────────────────────────────────────────")
                    print("  Bảng nguồn:")
                    for i, tbl in enumerate(source_tables, 1):
                        print(f"    [{i}] {tbl}")
                    print("    [0] Kết thúc")
                    
                    from_choice = input("  Chọn bảng nguồn [0]: ").strip() or "0"
                    if from_choice == "0":
                        break
                    
                    try:
                        from_idx = int(from_choice) - 1
                        if 0 <= from_idx < len(source_tables):
                            from_tbl = source_tables[from_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        print("    ⚠️  Vui lòng nhập số")
                        continue
                    
                    # Show target tables (excluding source)
                    target_tables = [t for t in source_tables if t != from_tbl]
                    if not target_tables:
                        print("    ⚠️  Không có bảng đích")
                        continue
                    
                    print("\n  Bảng đích:")
                    for i, tbl in enumerate(target_tables, 1):
                        print(f"    [{i}] {tbl}")
                    
                    to_choice = input("  Chọn bảng đích: ").strip()
                    if not to_choice:
                        print("    ⚠️  Bỏ qua")
                        continue
                    
                    try:
                        to_idx = int(to_choice) - 1
                        if 0 <= to_idx < len(target_tables):
                            to_tbl = target_tables[to_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        print("    ⚠️  Vui lòng nhập số")
                        continue
                    
                    # Show columns from source table
                    from_cols = [c for c, _ in table_columns_cache[from_tbl] if not _is_metadata_column(c)]
                    print(f"\n  Cột từ {from_tbl}:")
                    for i, col in enumerate(from_cols, 1):
                        print(f"    [{i}] {col}")
                    
                    type_col_choice = input("  Chọn cột type (VD: className): ").strip()
                    if not type_col_choice:
                        print("    ⚠️  Bỏ qua")
                        continue
                    
                    try:
                        type_col_idx = int(type_col_choice) - 1
                        if 0 <= type_col_idx < len(from_cols):
                            type_col = from_cols[type_col_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        # Allow manual input if not a number
                        type_col = type_col_choice
                    
                    # Manual input for type value (can't predict this)
                    type_val = input(f"  Giá trị {type_col}: ").strip()
                    if not type_val:
                        print("    ⚠️  Bỏ qua (thiếu giá trị)")
                        continue
                    
                    # Show columns again for FK selection
                    fk_col_choice = input("  Chọn cột FK (VD: classPK): ").strip()
                    if not fk_col_choice:
                        print("    ⚠️  Bỏ qua")
                        continue
                    
                    try:
                        fk_col_idx = int(fk_col_choice) - 1
                        if 0 <= fk_col_idx < len(from_cols):
                            fk_col = from_cols[fk_col_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        # Allow manual input
                        fk_col = fk_col_choice
                    
                    
                    # Show PK columns from target table
                    to_pks = table_pks_cache.get(to_tbl, [])
                    if to_pks:
                        print(f"\n  PK của {to_tbl}:")
                        for i, pk in enumerate(to_pks, 1):
                            print(f"    [{i}] {pk}")
                        to_pk_choice = input(f"  Chọn PK [{to_pks[0]}]: ").strip() or "1"
                        try:
                            to_pk_idx = int(to_pk_choice) - 1
                            if 0 <= to_pk_idx < len(to_pks):
                                to_pk = to_pks[to_pk_idx]
                            else:
                                to_pk = to_pks[0]
                        except ValueError:
                            to_pk = to_pk_choice
                    else:
                        # No PK detected, show all columns from target table
                        to_cols = [c for c, _ in table_columns_cache.get(to_tbl, []) if not _is_metadata_column(c)]
                        if to_cols:
                            print(f"\n  Cột từ {to_tbl} (chọn PK):")
                            for i, col in enumerate(to_cols, 1):
                                print(f"    [{i}] {col}")
                            to_pk_choice = input(f"  Chọn PK: ").strip()
                            if not to_pk_choice:
                                print("    ⚠️  Bỏ qua (thiếu PK)")
                                continue
                            try:
                                to_pk_idx = int(to_pk_choice) - 1
                                if 0 <= to_pk_idx < len(to_cols):
                                    to_pk = to_cols[to_pk_idx]
                                else:
                                    print("    ⚠️  Số không hợp lệ")
                                    continue
                            except ValueError:
                                # Allow manual input
                                to_pk = to_pk_choice
                        else:
                            to_pk = input(f"  PK của {to_tbl}: ").strip()
                            if not to_pk:
                                print("    ⚠️  Bỏ qua (thiếu PK)")
                                continue
                    
                    polymorphic_joins.append({
                        "from_table": from_tbl,
                        "to_table": to_tbl,
                        "type_column": type_col,
                        "type_value": type_val,
                        "fk_column": fk_col,
                        "to_pk_column": to_pk,
                    })
                    
                    print(f"    ✓ Đã thêm: {from_tbl}.{type_col}='{type_val}' AND {fk_col}={to_tbl}.{to_pk}")
                    
                    more = input("\n  Thêm polymorphic join khác? [y/N]: ").strip().lower()
                    if more != "y":
                        break
                
                if polymorphic_joins:
                    print(f"\n    ✓ Tổng cộng: {len(polymorphic_joins)} polymorphic join(s)")


    
    # Step 4: Gộp columns từ tất cả các bảng (lọc metadata)
    all_columns, col_to_table, all_pk_from_db, all_fk_from_db, excluded_count = _gather_columns(
        cur, cfg, source_tables
    )
    
    # Hiển thị columns gộp
    if excluded_count > 0:
        print(f"\n  ℹ️  Đã ẩn {excluded_count} cột metadata (airbyte, cdc, etc.)")
    print(f"\n  Columns từ {len(source_tables)} bảng ({len(all_columns)} cột):")
    print("  ─────────────────────────────────────────────────────────────")
    print(f"  {'#':<4} {'Column':<25} {'Type':<18} {'Table':<20} {'Key'}")
    print("  ─────────────────────────────────────────────────────────────")
    pk_set, fk_set = set(all_pk_from_db), set(all_fk_from_db)
    for i, (col, dtype, tbl) in enumerate(all_columns, 1):
        key = "PK" if col in pk_set else ("FK" if col in fk_set else "")
        print(f"  [{i:<2}] {col:<25} {dtype:<18} {tbl:<20} {key}")
    print("  ─────────────────────────────────────────────────────────────")
    
    # Convert to simple list for selection
    columns_simple = [(col, dtype) for col, dtype, _ in all_columns]
    
    # Step 5: Chọn PK (bắt buộc nhập đúng)
    print(f"\n  Gợi ý PK từ DB: {', '.join(all_pk_from_db) or '(không có)'}")
    pk_cols = _select_columns_strict("Chọn PRIMARY KEY (nhập số)", columns_simple, allow_empty=False)
    pk_display = ', '.join(f'{c} → {col_to_key(c)}' for c in pk_cols)
    print(f"    → PK: {pk_display}")
    
    # Step 6: Chọn attributes (lenient - bỏ qua số sai)
    non_pk = [(n, d) for n, d in columns_simple if n not in pk_cols]
    # Build col_to_table for non_pk
    non_pk_col_to_table = {n: col_to_table.get(n, "") for n, _ in non_pk}
    _display_columns_with_table(non_pk, non_pk_col_to_table, "Các cột còn lại (attributes)")
    attr_cols = _select_columns_lenient("Chọn attribute columns (Enter = bỏ qua)", non_pk)
    
    # Step 7: SCD Type
    print("\n  SCD Type:")
    print("  [1] Type 1 (overwrite)")
    print("  [2] Type 2 (history)")
    scd = input("  Chọn [1]: ").strip() or "1"
    scd_type = 2 if scd == "2" else 1
    
    # Audit columns
    audit = []
    add_audit = input("  Thêm audit columns (created_at, updated_at)? [Y/n]: ").strip().lower()
    if add_audit != "n":
        audit = ["created_at", "updated_at"]
    
    model = DimModel(
        name=dim_name,
        source_tables=source_tables,
        pk_columns=pk_cols,
        attribute_columns=attr_cols,
        scd_type=scd_type,
        audit_columns=audit,
        col_to_table=col_to_table,
        join_columns=join_columns,
        polymorphic_joins=polymorphic_joins,
    )
    
    # Preview
    print(f"\n  ✓ Dimension: {dim_name}")
    print(f"    Source: {', '.join(source_tables)}")
    if join_columns:
        print(f"    JOIN ON: {', '.join(join_columns)}")
    if polymorphic_joins:
        print(f"    Polymorphic JOINs: {len(polymorphic_joins)} cặp (type_column + fk_column → bảng.PK)")
    pk_display = ', '.join(f'{c} → {col_to_key(c)}' for c in pk_cols)
    print(f"    PK: {pk_display}")
    print(f"    Attributes: {', '.join(attr_cols)}")
    print(f"    SCD Type: {scd_type}")
    
    return model


def create_fact(cfg: DbConfig, tables: List[str], cur, existing_dims: List[str]) -> Optional[FactModel]:
    """Flow tạo Fact (hỗ trợ nhiều source tables với columns gộp)."""
    print("\n  ═══════════════════════════════════════════════════════════════")
    print("  📊 TẠO FACT TABLE")
    print("  ═══════════════════════════════════════════════════════════════")
    
    # Step 2: Nhập tên fact
    fact_name = input("\n  Nhập tên fact (vd: fact_orders): ").strip()
    if not fact_name:
        return None
    if not fact_name.startswith("fact_"):
        fact_name = f"fact_{fact_name}"
    
    # Step 3: Chọn source tables (có thể nhiều)
    _display_tables(tables)
    choice = input("  Chọn source table(s) (số hoặc khoảng, VD: 1-3,5): ").strip()
    indices, invalid = _parse_choices(choice, len(tables))
    if invalid:
        print(f"    ⚠ Bỏ qua số không hợp lệ: {', '.join(invalid)}")
    if not indices:
        print("    ⚠ Không chọn bảng nào.")
        return None
    source_tables = [tables[i - 1] for i in indices]
    print(f"    → Đã chọn: {', '.join(source_tables)}")
    
    # Step 3.5: Nếu nhiều bảng, gợi ý JOIN condition
    join_columns: List[str] = []
    if len(source_tables) > 1:
        common_cols = _find_common_columns(cur, cfg, source_tables)
        if common_cols:
            print(f"\n  🔗 Phát hiện {len(common_cols)} cột chung giữa các bảng (dùng để JOIN):")
            print("  ─────────────────────────────────────────────────────────────")
            for i, (col, dtype) in enumerate(common_cols, 1):
                print(f"  [{i}] {col} ({dtype})")
            print("  ─────────────────────────────────────────────────────────────")
            join_choice = input("  Chọn cột JOIN (VD: 1-2 hoặc 1,3; 0 = không chọn; Enter = dùng cột đầu): ").strip()
            if join_choice == "0":
                join_columns = []
                print("    → Không chọn cột JOIN (chỉnh tay trong file SQL sau).")
            elif join_choice:
                join_indices, _ = _parse_choices(join_choice, len(common_cols))
                join_columns = [common_cols[i-1][0] for i in join_indices] if join_indices else [common_cols[0][0]]
                print(f"    → JOIN ON: {', '.join(join_columns)}")
            else:
                join_columns = [common_cols[0][0]]
                print(f"    → JOIN ON: {', '.join(join_columns)}")
        else:
            print("\n  ⚠️  Không tìm thấy cột chung giữa các bảng.")
            print("      Bạn cần chỉnh sửa JOIN condition trong file SQL output.")
    
    
    # Step 3.6: Hỏi user về polymorphic joins với numbered selection
    polymorphic_joins_fact: List[Dict[str, Any]] = []
    if len(source_tables) > 1:
        print("\n  ─────────────────────────────────────────────────────────────")
        print("  🔗 POLYMORPHIC JOINS (tùy chọn)")
        print("  ─────────────────────────────────────────────────────────────")
        print("  Polymorphic join: JOIN dựa trên cặp (type_column, fk_column)")
        print("  VD: className='vn.ctu.edu.cfla.model.LichThi' AND classPK=lichThiId")
        print("  ─────────────────────────────────────────────────────────────")
        
        has_poly = input("\n  Có polymorphic joins không? [y/N]: ").strip().lower()
        
        if has_poly == "y":
            print("\n  Cấu hình polymorphic joins:")
            
            # Pre-load columns for all source tables to avoid repeated queries
            table_columns_cache: Dict[str, List[Tuple[str, str]]] = {}
            table_pks_cache: Dict[str, List[str]] = {}
            
            try:
                for src in source_tables:
                    table_columns_cache[src] = list_columns(cur, cfg, src)
                    table_pks_cache[src] = get_pk_columns(cur, cfg, src)
            except Exception as e:
                print(f"    ⚠️  Lỗi khi load thông tin bảng: {e}")
                print("    Bỏ qua polymorphic joins")
            else:
                while True:
                    print("\n  ─────────────────────────────────────────────────────────────")
                    print("  Bảng nguồn:")
                    for i, tbl in enumerate(source_tables, 1):
                        print(f"    [{i}] {tbl}")
                    print("    [0] Kết thúc")
                    
                    from_choice = input("  Chọn bảng nguồn [0]: ").strip() or "0"
                    if from_choice == "0":
                        break
                    
                    try:
                        from_idx = int(from_choice) - 1
                        if 0 <= from_idx < len(source_tables):
                            from_tbl = source_tables[from_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        print("    ⚠️  Vui lòng nhập số")
                        continue
                    
                    # Show target tables (excluding source)
                    target_tables = [t for t in source_tables if t != from_tbl]
                    if not target_tables:
                        print("    ⚠️  Không có bảng đích")
                        continue
                    
                    print("\n  Bảng đích:")
                    for i, tbl in enumerate(target_tables, 1):
                        print(f"    [{i}] {tbl}")
                    
                    to_choice = input("  Chọn bảng đích: ").strip()
                    if not to_choice:
                        print("    ⚠️  Bỏ qua")
                        continue
                    
                    try:
                        to_idx = int(to_choice) - 1
                        if 0 <= to_idx < len(target_tables):
                            to_tbl = target_tables[to_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        print("    ⚠️  Vui lòng nhập số")
                        continue
                    
                    # Show columns from source table
                    from_cols = [c for c, _ in table_columns_cache[from_tbl] if not _is_metadata_column(c)]
                    
                    print(f"\n  Cột từ {from_tbl}:")
                    for i, col in enumerate(from_cols, 1):
                        print(f"    [{i}] {col}")
                    
                    type_col_choice = input("  Chọn cột type (VD: className): ").strip()
                    if not type_col_choice:
                        print("    ⚠️  Bỏ qua")
                        continue
                    
                    try:
                        type_col_idx = int(type_col_choice) - 1
                        if 0 <= type_col_idx < len(from_cols):
                            type_col = from_cols[type_col_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        # Allow manual input if not a number
                        type_col = type_col_choice
                    
                    # Manual input for type value (can't predict this)
                    type_val = input(f"  Giá trị {type_col}: ").strip()
                    if not type_val:
                        print("    ⚠️  Bỏ qua (thiếu giá trị)")
                        continue
                    
                    # Show columns again for FK selection
                    fk_col_choice = input("  Chọn cột FK (VD: classPK): ").strip()
                    if not fk_col_choice:
                        print("    ⚠️  Bỏ qua")
                        continue
                    
                    try:
                        fk_col_idx = int(fk_col_choice) - 1
                        if 0 <= fk_col_idx < len(from_cols):
                            fk_col = from_cols[fk_col_idx]
                        else:
                            print("    ⚠️  Số không hợp lệ")
                            continue
                    except ValueError:
                        # Allow manual input
                        fk_col = fk_col_choice
                    
                    # Show PK columns from target table
                    to_pks = table_pks_cache.get(to_tbl, [])
                    if to_pks:
                        print(f"\n  PK của {to_tbl}:")
                        for i, pk in enumerate(to_pks, 1):
                            print(f"    [{i}] {pk}")
                        to_pk_choice = input(f"  Chọn PK [{to_pks[0]}]: ").strip() or "1"
                        try:
                            to_pk_idx = int(to_pk_choice) - 1
                            if 0 <= to_pk_idx < len(to_pks):
                                to_pk = to_pks[to_pk_idx]
                            else:
                                to_pk = to_pks[0]
                        except ValueError:
                            to_pk = to_pk_choice
                    else:
                        # No PK detected, show all columns from target table
                        to_cols = [c for c, _ in table_columns_cache.get(to_tbl, []) if not _is_metadata_column(c)]
                        if to_cols:
                            print(f"\n  Cột từ {to_tbl} (chọn PK):")
                            for i, col in enumerate(to_cols, 1):
                                print(f"    [{i}] {col}")
                            to_pk_choice = input(f"  Chọn PK: ").strip()
                            if not to_pk_choice:
                                print("    ⚠️  Bỏ qua (thiếu PK)")
                                continue
                            try:
                                to_pk_idx = int(to_pk_choice) - 1
                                if 0 <= to_pk_idx < len(to_cols):
                                    to_pk = to_cols[to_pk_idx]
                                else:
                                    print("    ⚠️  Số không hợp lệ")
                                    continue
                            except ValueError:
                                # Allow manual input
                                to_pk = to_pk_choice
                        else:
                            to_pk = input(f"  PK của {to_tbl}: ").strip()
                            if not to_pk:
                                print("    ⚠️  Bỏ qua (thiếu PK)")
                                continue
                    
                    polymorphic_joins_fact.append({
                        "from_table": from_tbl,
                        "to_table": to_tbl,
                        "type_column": type_col,
                        "type_value": type_val,
                        "fk_column": fk_col,
                        "to_pk_column": to_pk,
                    })
                    
                    print(f"    ✓ Đã thêm: {from_tbl}.{type_col}='{type_val}' AND {fk_col}={to_tbl}.{to_pk}")
                    
                    more = input("\n  Thêm polymorphic join khác? [y/N]: ").strip().lower()
                    if more != "y":
                        break
                
                if polymorphic_joins_fact:
                    print(f"\n    ✓ Tổng cộng: {len(polymorphic_joins_fact)} polymorphic join(s)")


    
    # Step 4: Gộp columns từ tất cả các bảng (lọc metadata)
    all_columns, col_to_table, all_pk_from_db, all_fk_from_db, excluded_count = _gather_columns(
        cur, cfg, source_tables
    )
    
    # Hiển thị columns gộp
    if excluded_count > 0:
        print(f"\n  ℹ️  Đã ẩn {excluded_count} cột metadata (airbyte, cdc, etc.)")
    print(f"\n  Columns từ {len(source_tables)} bảng ({len(all_columns)} cột):")
    print("  ─────────────────────────────────────────────────────────────")
    print(f"  {'#':<4} {'Column':<25} {'Type':<18} {'Table':<20} {'Key'}")
    print("  ─────────────────────────────────────────────────────────────")
    pk_set, fk_set = set(all_pk_from_db), set(all_fk_from_db)
    for i, (col, dtype, tbl) in enumerate(all_columns, 1):
        key = "PK" if col in pk_set else ("FK" if col in fk_set else "")
        print(f"  [{i:<2}] {col:<25} {dtype:<18} {tbl:<20} {key}")
    print("  ─────────────────────────────────────────────────────────────")
    
    # Convert to simple list for selection
    columns_simple = [(col, dtype) for col, dtype, _ in all_columns]
    
    # Step 5: Chọn FK (bắt buộc nhập đúng)
    print(f"\n  Gợi ý FK từ DB: {', '.join(all_fk_from_db) or '(không có)'}")
    fk_cols = _select_columns_strict("Chọn FOREIGN KEY columns (nhập số)", columns_simple, allow_empty=False)
    
    # Step 6: Map FK → DIM với validation
    fk_to_dim = {}
    disk_dims = get_existing_dims_on_disk()
    all_available_dims = list(set(existing_dims + disk_dims))
    
    if all_available_dims:
        print(f"\n  Dimensions có sẵn:")
        for i, d in enumerate(all_available_dims, 1):
            source = "session" if d in existing_dims else "disk"
            print(f"    [{i}] {d} ({source})")
    else:
        print("\n  ⚠ Chưa có dimension nào (session/disk). Có thể tạo mới.")
    
    for fk in fk_cols:
        key_name = col_to_key(fk)
        dim_suggest, match_type = smart_suggest_dim(fk, all_available_dims)
        
        # Hiển thị quality của suggestion
        if match_type == "exact":
            match_indicator = "✓ khớp chính xác"
        elif match_type == "partial":
            match_indicator = "~ khớp một phần"
        else:
            match_indicator = "? dim mới"
        
        dim = input(f"  {fk} ({key_name}) → dim nào? [{dim_suggest}] ({match_indicator}): ").strip() or dim_suggest
        fk_to_dim[fk] = dim
    
    # Validate FK→DIM mapping
    warnings = validate_fk_dim_mapping(fk_to_dim, existing_dims)
    if warnings:
        print("\n  Cảnh báo cross-reference:")
        for w in warnings:
            print(f"    {w}")
    
    # Step 7: Chọn measures (lenient - bỏ qua số sai)
    non_fk = [(n, d) for n, d in columns_simple if n not in fk_cols]
    non_fk_col_to_table = {n: col_to_table.get(n, "") for n, _ in non_fk}
    _display_columns_with_table(non_fk, non_fk_col_to_table, "Các cột còn lại (potential measures)")
    measure_cols = _select_columns_lenient("Chọn MEASURE columns (Enter = bỏ qua)", non_fk)
    
    # Aggregation
    measure_agg = {}
    for m in measure_cols:
        agg = input(f"  {m} → aggregation [SUM]: ").strip().upper() or "SUM"
        measure_agg[m] = agg
    
    # Step 8: Degenerate Dimensions (optional)
    used_cols = set(fk_cols) | set(measure_cols)
    remaining = [(n, d) for n, d in columns_simple if n not in used_cols]
    
    degenerate_dims: List[str] = []
    if remaining:
        remaining_col_to_table = {n: col_to_table.get(n, "") for n, _ in remaining}
        print("\n  📋 DEGENERATE DIMENSIONS (cột mô tả trong Fact, vd: order_number, invoice_no)")
        print("     Đây là các cột không phải FK và không phải measure, nhưng cần giữ lại trong Fact.")
        _display_columns_with_table(remaining, remaining_col_to_table, "Các cột còn lại có thể làm Degenerate Dim")
        degenerate_dims = _select_columns_lenient("Chọn Degenerate Dimensions (Enter = bỏ qua)", remaining)
    
    # Step 9: Grain (bắt buộc)
    print("\n  ⚠️  GRAIN (bắt buộc):")
    grain = ""
    while not grain:
        grain = input("  Define fact grain (vd: 1 row per order per product): ").strip()
        if not grain:
            print("    ⚠ Grain không được để trống!")
    
    model = FactModel(
        name=fact_name,
        source_tables=source_tables,
        fk_columns=fk_cols,
        fk_to_dim=fk_to_dim,
        measure_columns=measure_cols,
        measure_agg=measure_agg,
        grain=grain,
        col_to_table=col_to_table,
        join_columns=join_columns,
        degenerate_dims=degenerate_dims,
        polymorphic_joins=polymorphic_joins_fact,
    )
    
    # Preview
    print(f"\n  ✓ Fact: {fact_name}")
    print(f"    Source: {', '.join(source_tables)}")
    if join_columns:
        print(f"    JOIN ON: {', '.join(join_columns)}")
    if polymorphic_joins_fact:
        print(f"    Polymorphic JOINs: {len(polymorphic_joins_fact)} cặp (type_column + fk_column → bảng.PK)")
    fk_display = ', '.join(f'{c} → {fk_to_dim.get(c)}' for c in fk_cols)
    measure_display = ', '.join(f'{c} ({measure_agg.get(c, "SUM")})' for c in measure_cols)
    print(f"    FK: {fk_display}")
    print(f"    Measures: {measure_display}")
    if degenerate_dims:
        print(f"    Degenerate Dims: {', '.join(degenerate_dims)}")
    print(f"    Grain: {grain}")
    
    return model


def write_models(dims: List[DimModel], facts: List[FactModel], cfg: DbConfig):
    """Ghi các model ra file."""
    DIM_DIR.mkdir(parents=True, exist_ok=True)
    FACT_DIR.mkdir(parents=True, exist_ok=True)
    
    for dim in dims:
        sql = generate_dim_sql(dim, cfg)
        path = DIM_DIR / f"{dim.name}.sql"
        path.write_text(sql, encoding="utf-8")
        print(f"  ✓ {path}")
    
    for fact in facts:
        sql = generate_fact_sql(fact, cfg)
        path = FACT_DIR / f"{fact.name}.sql"
        path.write_text(sql, encoding="utf-8")
        print(f"  ✓ {path}")
    
    # schema.yml
    schema = generate_schema_yml(dims, facts)
    schema_path = MODELS_DIR / "schema.yml"
    schema_path.write_text(schema, encoding="utf-8")
    print(f"  ✓ {schema_path}")
    
    # sources.yml
    sources = generate_sources_yml(dims, facts, cfg)
    if sources:
        sources_path = MODELS_DIR / "sources.yml"
        sources_path.write_text(sources, encoding="utf-8")
        print(f"  ✓ {sources_path}")
    
    # lineage.md (Mermaid diagram)
    lineage = generate_lineage_mermaid(dims, facts)
    if lineage:
        lineage_path = MODELS_DIR / "lineage.md"
        lineage_path.write_text(lineage, encoding="utf-8")
        print(f"  ✓ {lineage_path}")


# ============================================================================
# Main Menu
# ============================================================================
def main():
    dims: List[DimModel] = []
    facts: List[FactModel] = []
    cfg: Optional[DbConfig] = None
    tables: List[str] = []
    conn = None
    cur = None
    
    print()
    print("  ╔═══════════════════════════════════════════════════════════════╗")
    print("  ║  Dimfact CLI – Tạo DIM/FACT theo Kimball                      ║")
    print("  ╚═══════════════════════════════════════════════════════════════╝")
    
    while True:
        print()
        print("  ┌─────────────────────────────────────────────────────────────")
        print("  │ MENU")
        print("  ├─────────────────────────────────────────────────────────────")
        if cfg:
            print(f"  │ ✓ Connected: {cfg.dbtype}://{cfg.host}/{cfg.database} (schema: {cfg.schema})")
            print(f"  │ ✓ Tables: {len(tables)} | Dims: {len(dims)} | Facts: {len(facts)}")
        else:
            print("  │ ✗ Chưa kết nối DB")
        print("  ├─────────────────────────────────────────────────────────────")
        print("  │ [1] Kết nối DB (nhập tay)")
        print("  │ [2] Kết nối DB (từ file config)")
        print("  │ [3] Xem mẫu file config")
        if cfg:
            print("  │ [4] Xem danh sách bảng")
            print("  │ [5] Tạo DIMENSION")
            print("  │ [6] Tạo FACT")
            print("  │ [7] Xuất models (ghi file)")
        print("  ├─────────────────────────────────────────────────────────────")
        print("  │ [8] Xem session hiện tại")
        print("  │ [9] Lưu session")
        print("  │ [10] Load session")
        print("  │ [0] Thoát")
        print("  └─────────────────────────────────────────────────────────────")
        
        try:
            choice = input("  Chọn: ").strip()
        except (EOFError, KeyboardInterrupt):
            choice = "0"
        
        if choice == "0":
            print("  Thoát.\n")
            if conn:
                conn.close()
            break
        
        elif choice == "1":
            try:
                cfg = load_config_interactive()
                conn = connect_db(cfg)
                cur = conn.cursor()
                tables = list_tables(cur, cfg)
                print(f"\n  ✓ Kết nối thành công! Tìm thấy {len(tables)} bảng.")
            except Exception as e:
                print(f"\n  ✗ Lỗi kết nối: {e}")
                cfg = None
        
        elif choice == "2":
            config_file = input("  Đường dẫn file config [config/db_config.yml]: ").strip()
            if not config_file:
                config_file = CONFIG_DIR / "db_config.yml"
            else:
                config_file = Path(config_file)
            try:
                cfg = load_config_from_file(config_file)
                conn = connect_db(cfg)
                cur = conn.cursor()
                tables = list_tables(cur, cfg)
                print(f"\n  ✓ Kết nối thành công! Tìm thấy {len(tables)} bảng.")
            except FileNotFoundError:
                print(f"\n  ✗ Không tìm thấy file: {config_file}")
            except Exception as e:
                print(f"\n  ✗ Lỗi: {e}")
                cfg = None
        
        elif choice == "3":
            show_config_template()
        
        elif choice == "4" and cfg:
            _display_tables(tables)
        
        elif choice == "5" and cfg:
            dim = create_dimension(cfg, tables, cur)
            if dim:
                dims.append(dim)
                print(f"\n  ✓ Đã thêm {dim.name}")
        
        elif choice == "6" and cfg:
            existing_dim_names = [d.name for d in dims]
            fact = create_fact(cfg, tables, cur, existing_dim_names)
            if fact:
                facts.append(fact)
                print(f"\n  ✓ Đã thêm {fact.name}")
        
        elif choice == "7" and cfg:
            if not dims and not facts:
                print("\n  ⚠ Chưa có dim/fact nào để xuất.")
            else:
                print("\n  Xuất models:")
                write_models(dims, facts, cfg)
                print("\n  ✓ Hoàn tất!")
        
        elif choice == "8":
            show_session(dims, facts)
        
        elif choice == "9":
            if not dims and not facts:
                print("\n  ⚠ Chưa có dim/fact nào để lưu.")
            else:
                save_session(dims, facts)
        
        elif choice == "10":
            loaded_dims, loaded_facts = load_session()
            if loaded_dims or loaded_facts:
                dims.extend(loaded_dims)
                facts.extend(loaded_facts)
                print(f"\n  ✓ Đã load session: {len(loaded_dims)} dims, {len(loaded_facts)} facts")
                show_session(dims, facts)
            else:
                print("\n  ⚠ Không có session nào để load.")
        
        else:
            print("  Lựa chọn không hợp lệ.")


if __name__ == "__main__":
    main()
