#!/usr/bin/env python3
"""
DWGen Connectors - Abstract Base
=================================
Abstract connector for database introspection.
"""

from abc import ABC, abstractmethod
from typing import List, Tuple, Optional
from dwgen.models import ColumnMeta, TableMeta


class BaseConnector(ABC):
    """Abstract base class cho tất cả database connectors."""

    def __init__(self, host: str, port: int, user: str, password: str,
                 database: str, schema: str = "public"):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.schema = schema
        self.connection = None
        self.cursor = None

    @abstractmethod
    def connect(self) -> None:
        """Kết nối database."""
        pass

    @abstractmethod
    def disconnect(self) -> None:
        """Ngắt kết nối."""
        pass

    @abstractmethod
    def list_tables(self) -> List[str]:
        """Danh sách tất cả bảng trong schema."""
        pass

    @abstractmethod
    def list_columns(self, table: str) -> List[ColumnMeta]:
        """Danh sách cột và metadata của 1 bảng."""
        pass

    @abstractmethod
    def get_pk_columns(self, table: str) -> List[str]:
        """Danh sách cột primary key."""
        pass

    def get_table_meta(self, table: str) -> TableMeta:
        """Lấy full metadata của 1 bảng."""
        columns = self.list_columns(table)
        pk_cols = self.get_pk_columns(table)

        # Mark PK columns
        for col in columns:
            if col.name in pk_cols:
                col.is_pk = True

        return TableMeta(
            name=table,
            columns=columns,
            pk_columns=pk_cols,
        )

    def get_all_tables_meta(self) -> List[TableMeta]:
        """Lấy metadata tất cả bảng."""
        tables = self.list_tables()
        return [self.get_table_meta(t) for t in tables]

    def get_row_count(self, table: str) -> int:
        """Đếm số dòng (optional, override in subclass)."""
        return 0

    def execute_query(self, query: str) -> List[Tuple]:
        """Chạy query tùy ý (cho profiling)."""
        if self.cursor:
            self.cursor.execute(query)
            return self.cursor.fetchall()
        return []
