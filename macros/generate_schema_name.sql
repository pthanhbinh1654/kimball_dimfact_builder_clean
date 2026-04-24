-- Override mặc định để tránh dimfact_dimfact.
-- Khi +schema được set (vd: input_schema=staging, output_schema=dimfact) → dùng đúng schema đó.
-- Mặc định dbt: target.schema_custom_schema (vd: dimfact_dimfact).
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
