#!/usr/bin/env python3
"""
DWGen - MySQL Connector
========================
"""

from typing import List
from dwgen.connectors.base import BaseConnector
from dwgen.models import ColumnMeta

try:
    import mysql.connector as mysql_lib
except ImportError:
    mysql_lib = None


class MySQLConnector(BaseConnector):
    """MySQL/MariaDB database connector."""

    def connect(self) -> None:
        if mysql_lib is None:
            raise ImportError("mysql-connector-python is not installed.")
        self.connection = mysql_lib.connect(
            host=self.host, port=self.port,
            user=self.user, password=self.password,
            database=self.database,
        )
        # Không giữ cursor chung — mỗi query tự tạo/đóng cursor riêng

    @staticmethod
    def _decode_dict(row: dict) -> dict:
        """Decode bytes → str trong dict row (information_schema có thể trả về bytes)."""
        return {k: (v.decode("utf-8", errors="replace") if isinstance(v, (bytes, bytearray)) else v) for k, v in row.items()}

    def _execute(self, sql: str, params=None):
        """Tạo buffered cursor mới, thực thi query, trả về kết quả, đóng cursor ngay."""
        cur = self.connection.cursor(dictionary=True, buffered=True)
        try:
            cur.execute(sql, params)
            rows = cur.fetchall()
            return [self._decode_dict(r) for r in rows]
        finally:
            cur.close()

    def disconnect(self) -> None:
        if self.connection:
            self.connection.close()
        self.connection = None

    def list_tables(self) -> List[str]:
        rows = self._execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = %s AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """, (self.database,))
        return [row['table_name'] for row in rows]

    def list_columns(self, table: str) -> List[ColumnMeta]:
        rows = self._execute("""
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
        """, (self.database, table))
        return [
            ColumnMeta(
                name=row['column_name'],
                data_type=row['data_type'],
                is_nullable=row['is_nullable'] == 'YES',
            )
            for row in rows
        ]

    def get_pk_columns(self, table: str) -> List[str]:
        rows = self._execute("""
            SELECT column_name
            FROM information_schema.key_column_usage
            WHERE table_schema = %s AND table_name = %s
              AND constraint_name = 'PRIMARY'
            ORDER BY ordinal_position
        """, (self.database, table))
        return [row['column_name'] for row in rows]
