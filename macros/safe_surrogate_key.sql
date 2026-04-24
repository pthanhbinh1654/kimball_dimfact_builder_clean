-- ============================================================================
-- safe_surrogate_key: Sinh SK an toàn cho SCD2 (bao gồm effective_timestamp)
-- SCD2: hash [nk, effective_ts] → mỗi version 1 SK duy nhất
-- SCD1: hash [nk] → chỉ 1 SK duy nhất
-- Usage SCD2: {{ dimfact_utils.safe_surrogate_key('"student_nk"', '"_effective_ts"') }}
-- Usage SCD1: {{ dimfact_utils.safe_surrogate_key('"student_nk"') }}
-- ============================================================================
{% macro safe_surrogate_key(nk_column, effective_ts_column=none) %}
  {% if effective_ts_column %}
    {{ dbt_utils.generate_surrogate_key([nk_column, effective_ts_column]) }}
  {% else %}
    {{ dbt_utils.generate_surrogate_key([nk_column]) }}
  {% endif %}
{% endmacro %}
