#!/usr/bin/env python3
"""
DWGen - PostgreSQL Connector
=============================
Kết nối PostgreSQL để đọc schema, columns, PKs.
"""

from typing import List
from dwgen.connectors.base import BaseConnector
from dwgen.models import ColumnMeta

try:
    import psycopg2
    import psycopg2.extras
except ImportError:
    psycopg2 = None


class PostgresConnector(BaseConnector):
    """PostgreSQL database connector."""

    def connect(self) -> None:
        if psycopg2 is None:
            raise ImportError("psycopg2 is not installed. Run: pip install psycopg2-binary")

        self.connection = psycopg2.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            dbname=self.database,
        )
        self.cursor = self.connection.cursor(cursor_factory=psycopg2.extras.DictCursor)

    def disconnect(self) -> None:
        if self.cursor:
            self.cursor.close()
        if self.connection:
            self.connection.close()
        self.cursor = None
        self.connection = None

    def list_tables(self) -> List[str]:
        self.cursor.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = %s
              AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """, (self.schema,))
        return [row[0] for row in self.cursor.fetchall()]

    def list_columns(self, table: str) -> List[ColumnMeta]:
        self.cursor.execute("""
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
        """, (self.schema, table))

        return [
            ColumnMeta(
                name=row[0],
                data_type=row[1],
                is_nullable=(row[2] == 'YES'),
            )
            for row in self.cursor.fetchall()
        ]

    def get_pk_columns(self, table: str) -> List[str]:
        self.cursor.execute("""
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
              AND tc.table_schema = kcu.table_schema
            WHERE tc.constraint_type = 'PRIMARY KEY'
              AND tc.table_schema = %s
              AND tc.table_name = %s
            ORDER BY kcu.ordinal_position
        """, (self.schema, table))
        return [row[0] for row in self.cursor.fetchall()]

    def get_row_count(self, table: str) -> int:
        self.cursor.execute(f'SELECT COUNT(*) FROM "{self.schema}"."{table}"')
        return self.cursor.fetchone()[0]
