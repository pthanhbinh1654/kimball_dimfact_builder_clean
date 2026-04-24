-- ============================================================================
-- insert_unknown_member: Idempotent MERGE unknown record (-1) vào dimension
-- Dùng trong post_hook của SCD2/6 dimension để tránh duplicate UNION ALL
-- Usage trong config: post_hook=["{{ dimfact_utils.insert_unknown_member(this, 'sk_student', 'studentId_nk') }}"]
-- ============================================================================

{# Trả về giá trị unknown member cho COALESCE trong fact (khớp với insert_unknown_member) #}
{% macro unknown_member_sk_fallback(sk_strategy='hash') %}
  {% if sk_strategy in ('sequence', 'identity') %}
    '-1'
  {% elif sk_strategy == 'uuid' %}
    '00000000-0000-0000-0000-000000000000'
  {% else %}
    'ffffffffffffffffffffffffffffffff'
  {% endif %}
{% endmacro %}

{% macro insert_unknown_member(target_table, sk_column, nk_column, sk_strategy='hash') %}
  insert into {{ target_table }} ("{{ sk_column }}", "{{ nk_column }}")
  select
    {% if sk_strategy in ('sequence', 'identity') %}
      cast(-1 as bigint),
    {% elif sk_strategy == 'uuid' %}
      cast('00000000-0000-0000-0000-000000000000' as uuid),
    {% else %}
      cast('ffffffffffffffffffffffffffffffff' as varchar),
    {% endif %}
    cast(-1 as bigint)
  where not exists (
    select 1 from {{ target_table }}
    where "{{ nk_column }}" = -1
  )
{% endmacro %}
