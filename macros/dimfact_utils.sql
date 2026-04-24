-- Cross-database: timestamp trừ N millisecond (để tránh gap/overlap expiry_date)
{% macro timestamp_sub_ms(expr, ms) %}
  {{ return(adapter.dispatch('timestamp_sub_ms', 'dimfact_utils')(expr, ms)) }}
{% endmacro %}

{% macro default__timestamp_sub_ms(expr, ms) %}
  {{ expr }} - (interval '1 millisecond' * {{ ms }})
{% endmacro %}

{% macro snowflake__timestamp_sub_ms(expr, ms) %}
  dateadd(millisecond, -{{ ms }}, {{ expr }})
{% endmacro %}

{% macro bigquery__timestamp_sub_ms(expr, ms) %}
  timestamp_sub({{ expr }}, interval {{ ms }} millisecond)
{% endmacro %}
