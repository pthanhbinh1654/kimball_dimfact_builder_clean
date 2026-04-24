#!/usr/bin/env python3
"""
DWGen - SQL Server Connector
==============================
"""

from typing import List
from dwgen.connectors.base import BaseConnector
from dwgen.models import ColumnMeta

try:
    import pyodbc
except ImportError:
    pyodbc = None


class SQLServerConnector(BaseConnector):
    """SQL Server database connector."""

    def connect(self) -> None:
        if pyodbc is None:
            raise ImportError("pyodbc is not installed.")
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={self.host},{self.port};"
            f"DATABASE={self.database};"
            f"UID={self.user};PWD={self.password}"
        )
        self.connection = pyodbc.connect(conn_str)
        self.cursor = self.connection.cursor()

    def disconnect(self) -> None:
        if self.cursor:
            self.cursor.close()
        if self.connection:
            self.connection.close()
        self.cursor = None
        self.connection = None

    def list_tables(self) -> List[str]:
        self.cursor.execute("""
            SELECT TABLE_NAME
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = ? AND TABLE_TYPE = 'BASE TABLE'
            ORDER BY TABLE_NAME
        """, (self.schema,))
        return [row[0] for row in self.cursor.fetchall()]

    def list_columns(self, table: str) -> List[ColumnMeta]:
        self.cursor.execute("""
            SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?
            ORDER BY ORDINAL_POSITION
        """, (self.schema, table))
        return [
            ColumnMeta(name=row[0], data_type=row[1], is_nullable=(row[2] == 'YES'))
            for row in self.cursor.fetchall()
        ]

    def get_pk_columns(self, table: str) -> List[str]:
        self.cursor.execute("""
            SELECT kcu.COLUMN_NAME
            FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
            JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
              ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
            WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
              AND tc.TABLE_SCHEMA = ? AND tc.TABLE_NAME = ?
            ORDER BY kcu.ORDINAL_POSITION
        """, (self.schema, table))
        return [row[0] for row in self.cursor.fetchall()]
