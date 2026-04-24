-- ============================================================================
-- normalized_hash_diff: Chuẩn hóa hash diff cho SCD2
-- Triệt tiêu false-change do khoảng trắng, null, case sensitivity
-- Usage: {{ dimfact_utils.normalized_hash_diff(['col1', 'col2', 'col3']) }}
-- ============================================================================
{% macro normalized_hash_diff(columns) %}
  md5(concat_ws('||',
    {% for col in columns %}
    upper(trim(coalesce(cast({{ col }} as {{ 'char' if target.type == 'mysql' else 'text' }}), ''))){% if not loop.last %},{% endif %}

    {% endfor %}
  ))
{% endmacro %}
