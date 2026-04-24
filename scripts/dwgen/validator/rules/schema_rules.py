#!/usr/bin/env python3
"""
DWGen - Schema Validation Rules
=================================
Kiểm tra cấu trúc schema: PK, Business Key, Measure types.
"""

from __future__ import annotations
from abc import ABC, abstractmethod
from typing import List, Optional

from dwgen.models import (
    DimConfig, FactConfig, Severity, TableMeta, ValidationResult,
)

# Các data type được coi là numeric
NUMERIC_TYPES = {
    'integer', 'int', 'smallint', 'bigint', 'tinyint',
    'numeric', 'decimal', 'float', 'double', 'real',
    'double precision', 'money', 'smallmoney',
    'int4', 'int8', 'int2', 'float4', 'float8',
    'number',
}

# Các data type được coi là text
TEXT_TYPES = {
    'varchar', 'character varying', 'text', 'char', 'character',
    'nvarchar', 'nchar', 'ntext', 'clob', 'longtext',
    'mediumtext', 'tinytext', 'string',
}


class ValidationRule(ABC):
    """Abstract base class cho validation rules."""

    @abstractmethod
    def check_dimension(self, dim: DimConfig, tables: Optional[List[TableMeta]]) -> List[ValidationResult]:
        return []

    @abstractmethod
    def check_fact(self, fact: FactConfig, tables: Optional[List[TableMeta]]) -> List[ValidationResult]:
        return []


class BusinessKeyDeclared(ValidationRule):
    """Business Key phải được khai báo thủ công."""

    def check_dimension(self, dim, tables):
        if not dim.business_key:
            return [ValidationResult(
                rule_name="BusinessKeyDeclared",
                severity=Severity.FATAL,
                message=f"Dimension '{dim.name}' thiếu Business Key (khóa tự nhiên).",
                target=dim.name,
                suggestion="Khai báo business_key trong cấu hình Dimension.",
            )]
        return []

    def check_fact(self, fact, tables):
        return []


class BusinessKeyExistsInTable(ValidationRule):
    """Business Key phải tồn tại trong bảng nguồn."""

    def check_dimension(self, dim, tables):
        if not tables or not dim.business_key:
            return []

        for t in tables:
            if t.name in dim.source_tables:
                if dim.business_key not in t.column_names():
                    return [ValidationResult(
                        rule_name="BusinessKeyExistsInTable",
                        severity=Severity.FATAL,
                        message=f"Business Key '{dim.business_key}' không tồn tại trong bảng '{t.name}'.",
                        target=dim.name,
                        suggestion=f"Kiểm tra lại tên cột. Các cột có sẵn: {', '.join(t.column_names()[:10])}",
                    )]
        return []

    def check_fact(self, fact, tables):
        return []


class MeasureIsNumeric(ValidationRule):
    """Measures trong Fact phải là kiểu số."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        if not tables or not fact.measures:
            return []

        results = []
        for t in tables:
            if t.name not in fact.source_tables:
                continue
            for measure in fact.measures:
                col = t.get_column(measure.column)
                if col and col.data_type.lower() not in NUMERIC_TYPES:
                    results.append(ValidationResult(
                        rule_name="MeasureIsNumeric",
                        severity=Severity.FATAL,
                        message=f"Measure '{measure.column}' có kiểu '{col.data_type}' - không phải số!",
                        target=fact.name,
                        suggestion="Chỉ chọn cột INT, FLOAT, DECIMAL làm measure.",
                    ))
        return results


class GrainColumnsExistInTable(ValidationRule):
    """Grain columns phải tồn tại trong bảng nguồn."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        if not tables or not fact.grain_columns:
            return []

        results = []
        for gc in fact.grain_columns:
            found = False
            for t in tables:
                if t.name in fact.source_tables and gc in t.column_names():
                    found = True
                    break
            if not found:
                results.append(ValidationResult(
                    rule_name="GrainColumnsExistInTable",
                    severity=Severity.FATAL,
                    message=f"Grain column '{gc}' không tồn tại trong bảng nguồn.",
                    target=fact.name,
                    suggestion="Kiểm tra lại tên cột grain.",
                ))
        return results


def get_schema_rules() -> List[ValidationRule]:
    """Trả về danh sách tất cả schema rules."""
    return [
        BusinessKeyDeclared(),
        BusinessKeyExistsInTable(),
        MeasureIsNumeric(),
        GrainColumnsExistInTable(),
    ]
