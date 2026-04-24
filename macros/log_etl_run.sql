-- ============================================================================
-- log_etl_run: Ghi log chạy ETL vào bảng etl_run_history
-- RULES.md §6: Metadata Logger — run_id, model_name, rows_affected, run_time
-- ============================================================================
-- Usage: Call as post-hook in dbt models:
--   post_hook: "{{ log_etl_run(this, 'staging') }}"

{% macro log_etl_run(model_ref, layer_name='unknown') %}
  {{ init_etl_metadata_tables() }}

  insert into {{ etl_meta_schema() }}.etl_run_history (
    run_id,
    model_name,
    layer_name,
    rows_affected,
    run_started_at,
    run_completed_at,
    status
  )
  values (
    '{{ invocation_id }}',
    '{{ model_ref }}',
    '{{ layer_name }}',
    (select count(*) from {{ model_ref }}),
    cast('{{ run_started_at }}' as timestamp),
    current_timestamp,
    'SUCCESS'
  );

{% endmacro %}

-- ============================================================================
-- create_etl_run_history: DDL tạo bảng etl_run_history (chạy 1 lần)
-- ============================================================================
{% macro create_etl_run_history() %}
  {{ init_etl_metadata_schema() }}

  create table if not exists {{ etl_meta_schema() }}.etl_run_history (
    run_id          varchar(100),
    model_name      varchar(200),
    layer_name      varchar(50),
    rows_affected   bigint default 0,
    run_started_at  timestamp,
    run_completed_at timestamp default current_timestamp,
    status          varchar(20) default 'SUCCESS'
  );

{% endmacro %}
