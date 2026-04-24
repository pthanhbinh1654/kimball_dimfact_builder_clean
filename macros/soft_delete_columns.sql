-- ============================================================================
-- soft_delete_columns: Chuẩn hóa CDC deleted_at thành is_deleted + deleted_at
-- Staging sẽ gọi macro này để normalize soft delete
-- Usage: {{ dimfact_utils.soft_delete_columns('"_ab_cdc_deleted_at"') }}
-- ============================================================================
{% macro soft_delete_columns(cdc_deleted_col) %}
  case when {{ cdc_deleted_col }} is not null then true else false end as is_deleted,
  {{ cdc_deleted_col }} as deleted_at
{% endmacro %}
