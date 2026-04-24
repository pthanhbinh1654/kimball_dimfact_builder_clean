#!/usr/bin/env python3
"""
DWGen Core Models
=================
Dataclasses cho toàn bộ hệ thống DWGen.
Tất cả config, kết quả validation, và metadata đều định nghĩa ở đây.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


# ============================================================================
# Enums
# ============================================================================

class Severity(Enum):
    """Mức độ nghiêm trọng của validation rule."""
    FATAL = "FATAL"       # Dừng toàn bộ, không sinh SQL
    ERROR = "ERROR"       # Chặn generation
    WARNING = "WARNING"   # Sinh nhưng cảnh báo
    INFO = "INFO"         # Gợi ý cải thiện


class FactType(Enum):
    """Loại bảng Fact theo Kimball."""
    TRANSACTION = "transaction"                   # 1 sự kiện = 1 dòng
    PERIODIC_SNAPSHOT = "periodic_snapshot"        # Tổng hợp theo chu kỳ
    ACCUMULATING_SNAPSHOT = "accumulating_snapshot" # Theo dõi vòng đời


class SCDType(Enum):
    """Slowly Changing Dimension type."""
    TYPE_0 = 0  # Retain Original — cột KHÔNG BAO GIỜ thay đổi
    TYPE_1 = 1  # Ghi đè (overwrite)
    TYPE_2 = 2  # Giữ lịch sử (history)
    TYPE_3 = 3  # Previous Value — current_<attr> + previous_<attr>
    TYPE_6 = 6  # Hybrid 1+2+3 — history rows + overwrite current_ + previous_


class Additivity(Enum):
    """Tính cộng dồn của measure."""
    ADDITIVE = "additive"           # Cộng dồn mọi chiều (SUM)
    SEMI_ADDITIVE = "semi_additive" # Cộng dồn một số chiều (VD: balance)
    NON_ADDITIVE = "non_additive"   # Không cộng dồn (VD: ratio)


class RelationshipType(Enum):
    """Loại quan hệ giữa 2 bảng."""
    MANY_TO_ONE = "many_to_one"
    ONE_TO_MANY = "one_to_many"
    MANY_TO_MANY = "many_to_many"


# ============================================================================
# Validation
# ============================================================================

@dataclass
class ValidationResult:
    """Kết quả của 1 validation rule."""
    rule_name: str
    severity: Severity
    message: str
    target: str = ""        # table/dim/fact name
    suggestion: str = ""    # Gợi ý sửa

    def __str__(self):
        icon = {"FATAL": "❌", "ERROR": "🚫", "WARNING": "⚠️", "INFO": "ℹ️"}
        return f"[{icon.get(self.severity.value, '?')} {self.severity.value}] {self.rule_name}: {self.message}"


# ============================================================================
# Relationship
# ============================================================================

@dataclass
class Relationship:
    """Quan hệ giữa 2 bảng (khai báo thủ công bởi user)."""
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    type: RelationshipType = RelationshipType.MANY_TO_ONE
    # Polymorphic support
    is_polymorphic: bool = False
    type_column: str = ""       # Cột chứa loại entity (VD: entity_type)
    type_value: str = ""        # Giá trị xác định entity (VD: 'HocVien')


# ============================================================================
# Column Metadata
# ============================================================================

@dataclass
class ColumnMeta:
    """Metadata của 1 cột trong database."""
    name: str
    data_type: str
    is_nullable: bool = True
    is_pk: bool = False
    # Profiling data (optional)
    distinct_count: Optional[int] = None
    null_count: Optional[int] = None
    null_ratio: Optional[float] = None
    total_rows: Optional[int] = None


# ============================================================================
# Table Metadata
# ============================================================================

@dataclass
class TableMeta:
    """Metadata của 1 bảng trong database."""
    name: str
    columns: List[ColumnMeta] = field(default_factory=list)
    pk_columns: List[str] = field(default_factory=list)
    row_count: int = 0

    def get_column(self, name: str) -> Optional[ColumnMeta]:
        """Tìm cột theo tên."""
        return next((c for c in self.columns if c.name == name), None)

    def column_names(self) -> List[str]:
        return [c.name for c in self.columns]


# ============================================================================
# Measure Config
# ============================================================================

@dataclass
class MeasureConfig:
    """Cấu hình cho 1 cột measure trong Fact."""
    column: str
    additivity: Additivity = Additivity.ADDITIVE
    description: str = ""


# ============================================================================
# Dimension Config
# ============================================================================

@dataclass
class DimConfig:
    """Cấu hình tạo bảng Dimension."""
    name: str                                       # VD: dim_hoc_vien
    business_key: str                               # Legacy single NK (fallback từ business_keys[0])
    business_keys: List[str] = field(default_factory=list)  # Composite NK support: [userId, phongId]
    source_tables: List[str] = field(default_factory=list)
    attributes: List[str] = field(default_factory=list)  # Cột mô tả
    scd_type: SCDType = SCDType.TYPE_1
    source_name: str = "giaviet"
    schema: str = "public"
    # Relationships (chọn rõ Bảng A.cột X = Bảng B.cột Y)
    join_columns: List[str] = field(default_factory=list)  # deprecated, dùng join_conditions
    join_conditions: List[Dict[str, str]] = field(default_factory=list)
    # [{left_table, left_column, right_table, right_column}]
    # SCD2: cột dùng làm effective_date (vd: modifiedDate). Fallback khi null (vd: createDate). KHÔNG dùng current_timestamp.
    change_timestamp_column: str = ""
    change_timestamp_fallback: str = ""  # coalesce(change_ts, fallback) - deterministic
    # Optional
    description: str = ""
    attribute_types: Dict[str, str] = field(default_factory=dict)  # {col: dtype} cho unknown_record cast
    # Production: [(output_name, table, source_col)] - alias rõ khi cột trùng tên. Rỗng = dùng attributes flat
    column_sources: List[Tuple[str, str, str]] = field(default_factory=list)
    # Production: hash subset để giảm CPU (chỉ cột thường đổi). Rỗng = hash toàn bộ hash_attributes
    hash_columns: List[str] = field(default_factory=list)
    # SCD Type 0: cột KHÔNG BAO GIỜ thay đổi — exclude khỏi merge_update_columns và hash_diff
    scd0_columns: List[str] = field(default_factory=list)
    # SCD Type 3: cột sinh cặp current_<attr> + previous_<attr> + <attr>_effective_date
    scd3_columns: List[str] = field(default_factory=list)
    # Role-Playing: [{role: "order_date", fk_prefix: "order_date_sk"}] — 1 dim dùng nhiều vai trò trong fact
    role_playing_roles: List[Dict[str, str]] = field(default_factory=list)
    # Audit columns: thêm etl_batch_id, load_timestamp, source_system
    audit_columns: bool = False
    # Surrogate key strategy: hash | identity | uuid | sequence
    surrogate_key_strategy: str = "hash"
    # True = SCD2 kiểu event stream (lead/window) trên staging có nhiều event/BK; False (mặc định) = staging snapshot → incremental so hash với dim hiện tại
    use_event_stream_scd2: bool = False

    def entity_name(self) -> str:
        """Extract entity name: dim_hoc_vien -> hoc_vien"""
        return self.name.replace("dim_", "")


# ============================================================================
# Fact Config
# ============================================================================

@dataclass
class FactConfig:
    """Cấu hình tạo bảng Fact."""
    name: str                                       # VD: fact_diem_danh
    grain_columns: List[str]                        # BẮT BUỘC: cột xác định grain
    grain_description: str = ""                     # Mô tả bằng lời
    source_tables: List[str] = field(default_factory=list)
    fact_type: FactType = FactType.TRANSACTION
    measures: List[MeasureConfig] = field(default_factory=list)
    degenerate_dims: List[str] = field(default_factory=list)
    dimension_lookups: List[Dict[str, str]] = field(default_factory=list)
    # [{dim_name, natural_key, is_scd2?}]
    event_date_column: str = ""  # Cột ngày sự kiện (cho SCD2: event_date between effective_date and expiry_date)
    source_name: str = "giaviet"
    schema: str = "public"
    join_columns: List[str] = field(default_factory=list)
    join_conditions: List[Dict[str, str]] = field(default_factory=list)
    # [{left_table, left_column, right_table, right_column}] - Bảng A.cột X = Bảng B.cột Y
    # Incremental
    incremental: bool = False
    incremental_column: str = ""  # VD: updated_at
    incremental_lookback_days: int = 7  # Lookback window: event_date > max - N days (late-arriving)
    incremental_strategy: str = "append"  # append | merge | delete+insert (dbt)
    # Staging buffer: bỏ dòng soft-delete trước khi join dim (cần cột is_deleted từ staging_latest)
    exclude_is_deleted: bool = True
    # Optional
    description: str = ""
    # Factless Fact: chỉ có FK dimensions, KHÔNG có measures
    is_factless: bool = False
    # Accumulating Snapshot: milestone date columns (multiple date FKs)
    milestone_dates: List[str] = field(default_factory=list)
    # Late Arriving Fact: FK = -1 (unknown) + flag _is_late_arriving
    is_late_arriving: bool = False
    # Hash diff: detect change in row payload
    hash_diff: bool = False
    # Aggregate Fact: pre-aggregated grain cao hơn
    is_aggregate: bool = False
    aggregate_group_by: List[str] = field(default_factory=list)
    aggregate_functions: List[Dict[str, str]] = field(default_factory=list)  # [{column, function}]
    # Multi-valued Dimension FK: FK trỏ đến Bridge table cho quan hệ M:M
    bridge_fks: List[Dict[str, str]] = field(default_factory=list)  # [{bridge_table, bridge_sk}]
    # Đầu vào / Đầu ra: True = đọc staging từ source() (schema input), False = ref() (dbt model)
    staging_from_source: bool = True
    # Source strategy for fact build:
    # - inline_dedup: dedup in fact SQL (legacy)
    # - use_latest_models: read join-safe stg_* models (recommended)
    staging_latest_mode: str = "use_latest_models"
    # True (mặc định): khớp staging snapshot — ref(stg_*), delete+insert theo grain, không CDC watermark ở fact;
    # join dim SCD2 chỉ cần is_current khi không có event_date. False = kiểu event + CDC ở fact (legacy).
    staging_snapshot_pipeline: bool = True

    def event_name(self) -> str:
        """Extract event name: fact_diem_danh -> diem_danh"""
        return self.name.replace("fact_", "")


# ============================================================================
# Project Config (top-level YAML)
# ============================================================================

@dataclass
class ProjectConfig:
    """Toàn bộ cấu hình DWGen project."""
    source_name: str = "giaviet"
    schema: str = "public"
    relationships: List[Relationship] = field(default_factory=list)
    dimensions: List[DimConfig] = field(default_factory=list)
    facts: List[FactConfig] = field(default_factory=list)
