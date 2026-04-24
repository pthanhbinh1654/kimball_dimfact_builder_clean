#!/usr/bin/env python3
"""
DWGen - Validation Engine
==========================
Run tất cả validation rules và tổng hợp kết quả.
Nếu có FATAL → chặn generation.
"""

from __future__ import annotations
from typing import List, Optional

from dwgen.models import (
    DimConfig, FactConfig, ProjectConfig, Severity, TableMeta, ValidationResult,
)
from dwgen.validator.rules.schema_rules import get_schema_rules
from dwgen.validator.rules.semantic_rules import get_semantic_rules


class ValidationEngine:
    """
    Rule-based validation engine.

    Usage:
        engine = ValidationEngine()
        results = engine.validate_dimension(dim_config, table_meta)
        if engine.has_fatal(results):
            print("FATAL errors found, cannot generate SQL")
    """

    def __init__(self):
        self.schema_rules = get_schema_rules()
        self.semantic_rules = get_semantic_rules()

    def validate_dimension(
        self,
        dim: DimConfig,
        tables_meta: Optional[List[TableMeta]] = None,
    ) -> List[ValidationResult]:
        """Validate dimension config."""
        results = []

        # Schema rules
        for rule in self.schema_rules:
            r = rule.check_dimension(dim, tables_meta)
            if r:
                results.extend(r if isinstance(r, list) else [r])

        # Semantic rules
        for rule in self.semantic_rules:
            r = rule.check_dimension(dim, tables_meta)
            if r:
                results.extend(r if isinstance(r, list) else [r])

        return results

    def validate_fact(
        self,
        fact: FactConfig,
        tables_meta: Optional[List[TableMeta]] = None,
    ) -> List[ValidationResult]:
        """Validate fact config."""
        results = []

        for rule in self.schema_rules:
            r = rule.check_fact(fact, tables_meta)
            if r:
                results.extend(r if isinstance(r, list) else [r])

        for rule in self.semantic_rules:
            r = rule.check_fact(fact, tables_meta)
            if r:
                results.extend(r if isinstance(r, list) else [r])

        return results

    def validate_project(self, config: ProjectConfig, all_tables: Optional[List[TableMeta]] = None) -> List[ValidationResult]:
        """Validate toàn bộ project config."""
        results = []

        for dim in config.dimensions:
            results.extend(self.validate_dimension(dim, all_tables))

        for fact in config.facts:
            results.extend(self.validate_fact(fact, all_tables))

        return results

    @staticmethod
    def has_fatal(results: List[ValidationResult]) -> bool:
        """Kiểm tra có FATAL error không."""
        return any(r.severity == Severity.FATAL for r in results)

    @staticmethod
    def has_errors(results: List[ValidationResult]) -> bool:
        """Kiểm tra có ERROR hoặc FATAL không."""
        return any(r.severity in (Severity.FATAL, Severity.ERROR) for r in results)

    @staticmethod
    def format_results(results: List[ValidationResult]) -> str:
        """Format kết quả validation thành chuỗi đẹp."""
        if not results:
            return "✅ Tất cả kiểm tra đều pass!"

        lines = ["=" * 60, "🔍 KẾT QUẢ VALIDATION", "=" * 60]

        # Group by severity
        for severity in [Severity.FATAL, Severity.ERROR, Severity.WARNING, Severity.INFO]:
            group = [r for r in results if r.severity == severity]
            if group:
                lines.append(f"\n--- {severity.value} ({len(group)}) ---")
                for r in group:
                    lines.append(str(r))
                    if r.target:
                        lines.append(f"    📍 Target: {r.target}")
                    if r.suggestion:
                        lines.append(f"    💡 Gợi ý: {r.suggestion}")

        fatal_count = sum(1 for r in results if r.severity == Severity.FATAL)
        error_count = sum(1 for r in results if r.severity == Severity.ERROR)
        warn_count = sum(1 for r in results if r.severity == Severity.WARNING)

        lines.append(f"\n{'=' * 60}")
        lines.append(f"Tổng: {fatal_count} FATAL, {error_count} ERROR, {warn_count} WARNING")

        if fatal_count > 0:
            lines.append("❌ CHẶN: Không thể sinh SQL do có lỗi FATAL.")
        elif error_count > 0:
            lines.append("🚫 CHẶN: Không thể sinh SQL do có lỗi ERROR.")
        else:
            lines.append("✅ Có thể sinh SQL (với cảnh báo ở trên).")

        return "\n".join(lines)
