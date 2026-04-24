-- ============================================================================
-- fact_reprocess_queue: Queue các dòng Fact mất Dimension Lookup (-1)
-- RULES.md §5: Thay vì scan toàn bộ fact table, chỉ lưu row_id + missing_dim
-- Job reprocess sẽ chỉ cần JOIN small queue table này
-- ============================================================================
-- Usage: Mỗi fact model có is_late_arriving=true sẽ có 1 view queue tương ứng
-- Ví dụ: fact_enrollment → fact_enrollment_reprocess_queue

{% macro fact_reprocess_queue(fact_ref, sk_column, dimension_lookups) %}
  select
    {{ sk_column }},
    {% for lookup in dimension_lookups %}
    {% set entity = lookup.dim_name | replace('dim_', '') %}
    case when {{ entity }}_sk = -1 then '{{ lookup.dim_name }}' end as missing_dim_{{ loop.index }},
    {% endfor %}
    _ingestion_ts
  from {{ fact_ref }}
  where
    {% for lookup in dimension_lookups %}
    {% set entity = lookup.dim_name | replace('dim_', '') %}
    {{ entity }}_sk = -1{% if not loop.last %} or {% endif %}
    {% endfor %}
{% endmacro %}
