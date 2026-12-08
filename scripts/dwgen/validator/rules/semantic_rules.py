#!/usr/bin/env python3
"""
DWGen - Semantic Validation Rules
====================================
Kiểm tra ngữ nghĩa: Grain, Measures, Text in Fact, SCD consistency.
"""

from __future__ import annotations
from typing import List, Optional

from dwgen.models import (
    DimConfig, FactConfig, SCDType, Severity, TableMeta, ValidationResult,
)
from dwgen.validator.rules.schema_rules import TEXT_TYPES, ValidationRule


class GrainDeclared(ValidationRule):
    """Fact phải khai báo Grain (grain_columns)."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        if not fact.grain_columns:
            return [ValidationResult(
                rule_name="GrainDeclared",
                severity=Severity.FATAL,
                message=f"Fact '{fact.name}' thiếu Grain Columns. Đây là yếu tố BẮT BUỘC theo Kimball.",
                target=fact.name,
                suggestion="Chọn các cột xác định tính duy nhất của mỗi dòng (VD: hocVienId + ngayDiemDanh).",
            )]
        return []


class FactHasMeasure(ValidationRule):
    """Fact nên có ≥1 measure (không bắt buộc)."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        if not fact.measures:
            return [ValidationResult(
                rule_name="FactHasMeasure",
                severity=Severity.INFO,
                message=f"Fact '{fact.name}' không có Measure. Có thể thêm cột số (VD: soTiet, tongTien) nếu cần.",
                target=fact.name,
            )]
        return []


class NoTextInFact(ValidationRule):
    """Fact không được chứa cột Text (trừ degenerate dims)."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        if not tables:
            return []

        results = []
        # Collect all columns selected for the fact
        degenerate_set = set(fact.degenerate_dims)
        grain_set = set(fact.grain_columns)

        for t in tables:
            if t.name not in fact.source_tables:
                continue
            for col in t.columns:
                # Skip degenerate dims and grain columns
                if col.name in degenerate_set or col.name in grain_set:
                    continue
                # Check if it's a text column being used as measure
                for m in fact.measures:
                    if m.column == col.name and col.data_type.lower() in TEXT_TYPES:
                        results.append(ValidationResult(
                            rule_name="NoTextInFact",
                            severity=Severity.ERROR,
                            message=f"Cột '{col.name}' kiểu Text đang được dùng làm Measure trong '{fact.name}'.",
                            target=fact.name,
                            suggestion="Fact chỉ chứa số và FK. Chuyển cột text sang Degenerate Dimension hoặc Dimension.",
                        ))
        return results


class DimensionHasAttributes(ValidationRule):
    """Dimension phải có ít nhất 1 thuộc tính mô tả (ngoài business key)."""

    def check_dimension(self, dim, tables):
        # attributes = columns chọn, trừ business_key
        non_key_attrs = [a for a in dim.attributes if a != dim.business_key]
        if not non_key_attrs and dim.attributes:
            return [ValidationResult(
                rule_name="DimensionHasAttributes",
                severity=Severity.WARNING,
                message=f"Dimension '{dim.name}' chỉ có Business Key, thiếu thuộc tính mô tả.",
                target=dim.name,
                suggestion="Thêm cột mô tả (VD: ten, diaChi, email) để Dimension có ý nghĩa phân tích.",
            )]
        return []

    def check_fact(self, fact, tables):
        return []


class SCDConsistency(ValidationRule):
    """SCD Type 2 cần có effective_date, expiry_date, is_current."""

    def check_dimension(self, dim, tables):
        if dim.scd_type != SCDType.TYPE_2:
            return []
        return [ValidationResult(
            rule_name="SCDConsistency",
            severity=Severity.INFO,
            message=f"Dimension '{dim.name}' dùng SCD Type 2. SQL sẽ tự thêm effective_date, expiry_date, is_current.",
            target=dim.name,
        )]

    def check_fact(self, fact, tables):
        return []


class DimensionSurrogateKeyStrategyCompatible(ValidationRule):
    """Chặn SK không deterministic khi materialized=view (sequence/identity/uuid)."""

    def check_dimension(self, dim: DimConfig, tables: Optional[List[TableMeta]]):
        sk = (getattr(dim, "surrogate_key_strategy", None) or "hash").lower()
        mat = (getattr(dim, "materialization", None) or "table").lower()
        if mat == "view" and sk in ("sequence", "identity", "uuid"):
            return [ValidationResult(
                rule_name="DimensionSurrogateKeyStrategyCompatible",
                severity=Severity.FATAL,
                message=f"Dimension '{dim.name}' materialized=view không thể dùng surrogate key kiểu '{sk}' (không deterministic).",
                target=dim.name,
                suggestion="Đổi materialization sang table/incremental, hoặc đổi surrogate key strategy sang Hash.",
            )]
        return []

    def check_fact(self, fact, tables):
        return []


class MeasureNotId(ValidationRule):
    """Measure không nên là cột ID (FK). ID không phải số có thể cộng dồn."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        results = []
        for m in fact.measures:
            if m.column.endswith("Id") or m.column.endswith("id"):
                results.append(ValidationResult(
                    rule_name="MeasureNotId",
                    severity=Severity.WARNING,
                    message=f"Cột '{m.column}' có vẻ là ID/FK, không phải measure cộng dồn.",
                    target=fact.name,
                    suggestion="Chỉ chọn cột số có thể SUM (VD: soTiet, soTien, diemSo). Chuyển ID sang Dimension lookup.",
                ))
        return results


class MeasureNotText(ValidationRule):
    """Measure không được là cột text (userName, email...). coalesce(..., 0) gây type mismatch."""

    _TEXT_SUFFIXES = ("Name", "name", "Email", "email", "Desc", "desc", "Text", "text", "Note", "note")

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        results = []
        for m in fact.measures:
            if any(m.column.endswith(s) for s in self._TEXT_SUFFIXES):
                results.append(ValidationResult(
                    rule_name="MeasureNotText",
                    severity=Severity.ERROR,
                    message=f"Cột '{m.column}' có vẻ là text, không phải measure số.",
                    target=fact.name,
                    suggestion="Chỉ chọn cột số (VD: soTiet, soTien, diemSo). Chuyển text sang Degenerate Dimension.",
                ))
        return results


class IncrementalRequiresColumn(ValidationRule):
    """Incremental fact bắt buộc phải có incremental_column (trừ staging_snapshot_pipeline dùng delete+insert theo grain)."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        if getattr(fact, "staging_snapshot_pipeline", False):
            return []
        if getattr(fact, "incremental", False):
            inc_col = getattr(fact, "incremental_column", None) or ""
            if not inc_col:
                return [ValidationResult(
                    rule_name="IncrementalRequiresColumn",
                    severity=Severity.FATAL,
                    message=f"Fact '{fact.name}' bật Incremental nhưng thiếu Incremental Column.",
                    target=fact.name,
                    suggestion="Chọn cột timestamp (VD: createDate, modifiedDate) để filter dòng mới.",
                )]
        return []


class EventDateLooksLikeUpdate(ValidationRule):
    """Cảnh báo khi event_date chọn cột update (modifiedDate) thay vì ngày sự kiện thực tế."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        event_col = getattr(fact, "event_date_column", None) or ""
        if not event_col or not fact.dimension_lookups:
            return []
        lower = event_col.lower()
        if "modified" in lower or "updated" in lower or "update" in lower:
            return [ValidationResult(
                rule_name="EventDateLooksLikeUpdate",
                severity=Severity.WARNING,
                message=f"Cột Event Date '{event_col}' có vẻ là ngày cập nhật, không phải ngày sự kiện. Join SCD2 có thể sai timeline.",
                target=fact.name,
                suggestion="Chọn cột ngày sự kiện thực tế (VD: createDate, ngayDiemDanh).",
            )]
        return []


class SCD2RequiresEventDate(ValidationRule):
    """Fact join SCD2 dimension bắt buộc phải có event_date_column."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        lookups = getattr(fact, "dimension_lookups", None) or []

        def _lookup_is_scd2(l) -> bool:
            if isinstance(l, dict):
                v = l.get("is_scd2", True)
            else:
                v = getattr(l, "is_scd2", True)
            return v not in (False, "false", "False", 0, "0")

        has_scd2 = any(_lookup_is_scd2(l) for l in lookups)
        event_date = getattr(fact, "event_date_column", None) or ""
        if has_scd2 and not event_date:
            return [ValidationResult(
                rule_name="SCD2RequiresEventDate",
                severity=Severity.ERROR,
                message=f"Fact '{fact.name}' join SCD2 dimension nhưng thiếu Event Date Column.",
                target=fact.name,
                suggestion="Chọn cột ngày sự kiện (VD: createDate, ngayDiemDanh) để join đúng version dimension.",
            )]
        return []


class GrainLooksNonUnique(ValidationRule):
    """Cảnh báo khi grain có vẻ không đủ tính duy nhất (VD: groupId, typeId)."""

    # Cột thường là many-to-one, không phải unique row identifier
    _SUSPECT_GRAIN = ("groupId", "typeId", "statusId", "companyId")

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        results = []
        for gc in (fact.grain_columns or []):
            if gc in self._SUSPECT_GRAIN:
                results.append(ValidationResult(
                    rule_name="GrainLooksNonUnique",
                    severity=Severity.INFO,
                    message=f"Grain '{gc}' có thể không đủ tính duy nhất (nhiều dòng cùng {gc}).",
                    target=fact.name,
                    suggestion="Xem xét dùng cột chi tiết hơn (VD: chiTietDiemDanhId cho '1 lần điểm danh').",
                ))
        return results


class DimensionMultiSourceJoinRequired(ValidationRule):
    """Dimension có >= 2 bảng nguồn bắt buộc phải có điều kiện JOIN."""

    def check_dimension(self, dim, tables):
        source_tables = list(getattr(dim, "source_tables", None) or [])
        source_tables = [t for t in source_tables if t and str(t).strip()]
        if len(source_tables) <= 1:
            return []

        # Kimchinam v7: UNION ALL fan-in không dùng join graph giữa các staging.
        if (getattr(dim, "dim_fanin_mode", None) or "join").strip().lower() == "union":
            return []

        join_conditions = list(getattr(dim, "join_conditions", None) or [])
        join_columns = list(getattr(dim, "join_columns", None) or [])

        if join_columns:
            return []

        def _has_valid_condition(c):
            if not isinstance(c, dict):
                return False
            conds = c.get("conditions")
            if isinstance(conds, list):
                return any(
                    (sc.get("type") == "column" and sc.get("left_column") and sc.get("right_column"))
                    or (sc.get("type") == "constant" and sc.get("table") and sc.get("column") and sc.get("value") is not None)
                    for sc in conds if isinstance(sc, dict)
                )
            return bool(c.get("left_column") and c.get("right_column"))

        joined_tables = set()
        for c in join_conditions:
            if not isinstance(c, dict) or not _has_valid_condition(c):
                continue
            lt = str(c.get("left_table") or "")
            rt = str(c.get("right_table") or "")
            if lt:
                joined_tables.add(lt)
            if rt:
                joined_tables.add(rt)

        missing = [t for t in source_tables[1:] if t not in joined_tables]
        if missing:
            base = source_tables[0] if source_tables else ""
            return [ValidationResult(
                rule_name="DimensionMultiSourceJoinRequired",
                severity=Severity.FATAL,
                message=f"Dimension '{dim.name}' có {len(source_tables)} bảng nguồn, bắt buộc phải cấu hình JOIN.",
                target=dim.name,
                suggestion=f"Thêm điều kiện JOIN cho bảng: {', '.join(missing)}. Mỗi bảng phụ phải có ít nhất 1 điều kiện nối với bảng chính.",
            )]
        return []

    def check_fact(self, fact, tables):
        return []


class MultiSourceJoinConditionsRequired(ValidationRule):
    """Multi-source Fact phải có điều kiện join cho từng bảng phụ."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        # Kimchinam v7: UNION EVENT pattern không dùng join graph giữa các staging,
        # nên không áp điều kiện JOIN condition tương tự JOIN FACT.
        build_pattern = (getattr(fact, "fact_build_pattern", None) or "").strip().lower()
        if build_pattern in ("union_event", "union"):
            return []

        source_tables = list(getattr(fact, "source_tables", None) or [])
        if len(source_tables) <= 1:
            return []

        join_conditions = list(getattr(fact, "join_conditions", None) or [])
        join_columns = list(getattr(fact, "join_columns", None) or [])

        # Legacy mode: user muốn join cùng tên cột giữa các bảng.
        if join_columns:
            return []

        if not join_conditions:
            return [ValidationResult(
                rule_name="MultiSourceJoinConditionsRequired",
                severity=Severity.FATAL,
                message=f"Fact '{fact.name}' có nhiều bảng nguồn nhưng chưa khai báo điều kiện JOIN.",
                target=fact.name,
                suggestion="Thêm ít nhất 1 JOIN condition cho mỗi bảng nguồn phụ (Bảng trái/Cột trái = Bảng phải/Cột phải).",
            )]

        # Hỗ trợ cả format legacy (left_column/right_column) và mới (conditions[]).
        # Ở đây chỉ cần biết bảng đó có xuất hiện trong ÍT NHẤT 1 JOIN (bên trái hoặc phải).
        def _has_valid_condition(c):
            if not isinstance(c, dict):
                return False
            conds = c.get("conditions")
            if isinstance(conds, list):
                return any(
                    (sc.get("type") == "column" and sc.get("left_column") and sc.get("right_column"))
                    or (sc.get("type") == "constant" and sc.get("table") and sc.get("column") and sc.get("value") is not None)
                    for sc in conds if isinstance(sc, dict)
                )
            return bool(c.get("left_column") and c.get("right_column"))

        joined_tables = set()
        for c in join_conditions:
            if not isinstance(c, dict) or not _has_valid_condition(c):
                continue
            lt = str(c.get("left_table") or "")
            rt = str(c.get("right_table") or "")
            if lt:
                joined_tables.add(lt)
            if rt:
                joined_tables.add(rt)

        missing = [t for t in source_tables[1:] if t not in joined_tables]
        if missing:
            base = source_tables[0] if source_tables else ""
            return [ValidationResult(
                rule_name="MultiSourceJoinConditionsRequired",
                severity=Severity.FATAL,
                message=f"Fact '{fact.name}' thiếu điều kiện JOIN cho bảng: {', '.join(missing)}.",
                target=fact.name,
                suggestion=(
                    f"Mỗi bảng phụ (Bảng 2, 3, …) phải xuất hiện trong ít nhất 1 JOIN (bên trái hoặc bên phải). "
                    f"Ví dụ: thêm JOIN giữa {base} và {missing[0]}."
                    if base and missing else
                    "Khai báo join_conditions sao cho mỗi bảng phụ đều có ít nhất một điều kiện nối với các bảng còn lại."
                ),
            )]

        return []


class FactRequiresJoinSafeStaging(ValidationRule):
    """Strict contract: Fact chỉ được đọc từ staging join-safe (không dedup inline trong fact)."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact: FactConfig, tables: Optional[List[TableMeta]]):
        mode = (getattr(fact, "staging_latest_mode", None) or "").strip()
        if not mode:
            mode = "use_latest_models"
        if mode != "use_latest_models":
            return [ValidationResult(
                rule_name="FactRequiresJoinSafeStaging",
                severity=Severity.FATAL,
                message=(
                    f"Fact '{fact.name}' đang ở chế độ '{mode}'. Strict mode yêu cầu chỉ dùng staging join-safe."
                ),
                target=fact.name,
                suggestion="Chuyển 'Nguồn staging cho Fact' sang chế độ join-safe (khuyến nghị).",
            )]
        return []


class AdditivityDeclared(ValidationRule):
    """Mỗi measure nên khai báo tính cộng dồn."""

    def check_dimension(self, dim, tables):
        return []

    def check_fact(self, fact, tables):
        results = []
        for m in fact.measures:
            # Check for ratio/percentage patterns
            lower = m.column.lower()
            if any(kw in lower for kw in ['ratio', 'rate', 'percent', 'pct', 'avg', 'average', 'tyle']):
                if m.additivity.value == 'additive':
                    results.append(ValidationResult(
                        rule_name="AdditivityDeclared",
                        severity=Severity.WARNING,
                        message=f"Measure '{m.column}' có thể là tỷ lệ/trung bình - không nên cộng dồn (SUM).",
                        target=fact.name,
                        suggestion=f"Đổi additivity thành 'non_additive' hoặc 'semi_additive' cho '{m.column}'.",
                    ))
        return results


def get_semantic_rules() -> List[ValidationRule]:
    """Trả về danh sách tất cả semantic rules."""
    return [
        DimensionMultiSourceJoinRequired(),
        FactRequiresJoinSafeStaging(),
        GrainDeclared(),
        FactHasMeasure(),
        MeasureNotId(),
        MeasureNotText(),
        IncrementalRequiresColumn(),
        EventDateLooksLikeUpdate(),
        SCD2RequiresEventDate(),
        GrainLooksNonUnique(),
        MultiSourceJoinConditionsRequired(),
        NoTextInFact(),
        DimensionHasAttributes(),
        DimensionSurrogateKeyStrategyCompatible(),
        SCDConsistency(),
        AdditivityDeclared(),
    ]
