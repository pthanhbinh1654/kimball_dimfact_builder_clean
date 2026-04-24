{# Bảng RAW trong schema var('raw_schema').
   Dùng trực tiếp cấu hình tập trung trong dbt_project.yml (vars.raw_schema).
   Không cần source('ten_schema_db', 'bang') trong sources.yml cho từng workspace/schema.
   --vars: raw_schema (landing), input_schema (thường là schema ghi model staging). #}
{% macro dimfact_input_table(table_name) %}
  {%- set n = (table_name | string | trim) | replace('"', '') | replace("'", '') -%}
  {%- set rs = var('raw_schema', 'test_raw') -%}
  {{ return(api.Relation.create(
      database=target.database,
      schema=rs,
      identifier=n,
      type='table'
  )) }}
{% endmacro %}
