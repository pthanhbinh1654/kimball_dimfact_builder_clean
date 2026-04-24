-- ============================================================================
-- ETL Metadata Layer (CDC Batch + Watermark)
-- - etl_cdc_watermark: lưu cursor/log_pos watermark theo source table
-- - etl_batch_history: lưu trạng thái + batch scope theo run_id/batch_id
--
-- NOTE:
-- - Airbyte/CDC batch creation do Airflow chịu trách nhiệm (tạo staging batch table
--   chỉ chứa delta của đúng batch_id).
-- - dbt/dwgen pipeline dùng `batch_id`/`run_id` để propagate `etl_batch_id`
--   vào staging/dim/fact (đã triển khai ở template).
-- ============================================================================

{% macro etl_meta_schema() %}
  {{ var('metadata_schema', target.schema ~ '_meta') }}
{% endmacro %}

{% macro init_etl_metadata_schema() %}
  {% if target.type in ['postgres', 'redshift'] %}
    do $$
    begin
      create schema if not exists {{ etl_meta_schema() }};
    exception
      when duplicate_schema then
        null;
      when unique_violation then
        null;
    end
    $$;
  {% elif target.type == 'mysql' %}
    create database if not exists {{ etl_meta_schema() }};
  {% endif %}
{% endmacro %}

{% macro create_etl_batch_history() %}
  {% if target.type in ['postgres', 'redshift'] %}
  do $$
  begin
    create table if not exists {{ etl_meta_schema() }}.etl_batch_history (
      batch_id varchar(100) primary key,
      run_id varchar(100),
      status varchar(20) default 'STARTED',
      max_cdc_cursor_in_batch varchar(200),
      max_cdc_updated_at timestamp,
      created_at timestamp default current_timestamp,
      updated_at timestamp default current_timestamp
    );
  exception
    when duplicate_table then
      null;
    when duplicate_object then
      null;
    when unique_violation then
      null;
  end
  $$;
  {% else %}
  create table if not exists {{ etl_meta_schema() }}.etl_batch_history (
    batch_id varchar(100) primary key,
    run_id varchar(100),
    status varchar(20) default 'STARTED',
    max_cdc_cursor_in_batch varchar(200),
    max_cdc_updated_at timestamp,
    created_at timestamp default current_timestamp,
    updated_at timestamp default current_timestamp
  );
  {% endif %}
{% endmacro %}

{% macro create_etl_cdc_watermark() %}
  {% if target.type in ['postgres', 'redshift'] %}
  do $$
  begin
    create table if not exists {{ etl_meta_schema() }}.etl_cdc_watermark (
      source_table varchar(250) primary key,
      last_cursor varchar(200),
      last_log_pos varchar(200),
      last_sync_ts timestamp,
      updated_at timestamp default current_timestamp
    );
  exception
    when duplicate_table then
      null;
    when duplicate_object then
      null;
    when unique_violation then
      null;
  end
  $$;
  {% else %}
  create table if not exists {{ etl_meta_schema() }}.etl_cdc_watermark (
    source_table varchar(250) primary key,
    last_cursor varchar(200),
    last_log_pos varchar(200),
    last_sync_ts timestamp,
    updated_at timestamp default current_timestamp
  );
  {% endif %}
{% endmacro %}

{% macro init_etl_metadata_tables() %}
  {{ init_etl_metadata_schema() }}
  {{ create_etl_batch_history() }}
  {{ create_etl_cdc_watermark() }}
  {{ create_pipeline_state() }}
{% endmacro %}

{# ============================================================================
   pipeline_state (Kimchinam v7 — GLOBAL CONTROL)
   - Single source of truth pointer: (last_log_file, last_log_pos)
   - last_log_file: varchar — Airbyte có thể là số (chuỗi), MySQL binlog là tên file (vd mysql-bin.000009)
   - So sánh incremental dùng cdc_log_file_sort_key() (rank số ổn định), không cast trực tiếp bigint.
   - Atomic commit must happen after full pipeline success (handled by orchestration/runner)
   ============================================================================ #}

{# Rank số dùng cho so sánh watermark: số thuần (Airbyte) hoặc hậu tố số sau dấu chấm cuối (MySQL binlog). #}
{% macro cdc_log_file_sort_key(col) %}
{# col: SQL expression as string (vd 'src."_ab_cdc_log_file"') — tránh Jinja parse qualified name #}
{% if target.type in ['postgres', 'redshift'] %}
(coalesce(
  case
    when trim(both from coalesce(({{ col }})::text, '')) ~ '^[0-9]+$'
    then trim(both from coalesce(({{ col }})::text, ''))::bigint
    else null::bigint
  end,
  nullif(substring(trim(both from coalesce(({{ col }})::text, '')) from '\.([0-9]+)$'), '')::bigint,
  nullif(substring(trim(both from coalesce(({{ col }})::text, '')) from '([0-9]+)$'), '')::bigint,
  0::bigint
))
{% elif target.type == 'mysql' %}
(coalesce(
  if(trim(coalesce(({{ col }}), '')) regexp '^[0-9]+$', cast(trim(coalesce(({{ col }}), '')) as signed), null),
  cast(nullif(substring_index(trim(coalesce(({{ col }}), '')), '.', -1), '') as signed),
  0
))
{% else %}
(cast(coalesce(({{ col }}), 0) as bigint))
{% endif %}
{% endmacro %}

{# last_log_file trong pipeline_state (varchar) -> cùng rank với cột CDC nguồn #}
{% macro pipeline_state_last_file_key(pipeline_name) %}
{% if target.type in ['postgres', 'redshift'] %}
(coalesce(
  (
    select {{ cdc_log_file_sort_key('p.last_log_file') }}
    from {{ etl_meta_schema() }}.pipeline_state p
    where p.pipeline_name = '{{ pipeline_name }}'
    limit 1
  ),
  0::bigint
))
{% elif target.type == 'mysql' %}
(coalesce(
  (
    select {{ cdc_log_file_sort_key('p.last_log_file') }}
    from {{ etl_meta_schema() }}.pipeline_state p
    where p.pipeline_name = '{{ pipeline_name }}'
    limit 1
  ),
  0
))
{% else %}
(coalesce(
  (select cast(p.last_log_file as bigint) from {{ etl_meta_schema() }}.pipeline_state p where p.pipeline_name = '{{ pipeline_name }}' limit 1),
  0
))
{% endif %}
{% endmacro %}

{# Khóa mặc định pipeline_state: schema__identifier vật lý (this = relation sau alias), không dùng model.name — tránh adhoc_xxx khi runner đặt alias=stg_*. #}
{% macro dimfact_pipeline_state_key_default() -%}
{{- this.schema }}__{{- this.identifier -}}
{%- endmacro %}

{% macro dimfact_pipeline_state_key_default_sql_literal() -%}
'{{ (this.schema ~ "__" ~ this.identifier) | replace("'", "''") }}'
{%- endmacro %}

{% macro create_pipeline_state() %}
  {% if target.type in ['postgres', 'redshift'] %}
  do $$
  begin
    create table if not exists {{ etl_meta_schema() }}.pipeline_state (
      pipeline_name varchar(512) primary key,
      last_log_file varchar(512) not null default '',
      last_log_pos bigint not null default 0,
      updated_at timestamp default current_timestamp
    );
  exception
    when duplicate_table then
      null;
    when duplicate_object then
      null;
    when unique_violation then
      null;
  end
  $$;
  {% else %}
  create table if not exists {{ etl_meta_schema() }}.pipeline_state (
    pipeline_name varchar(512) primary key,
    last_log_file varchar(512) not null default '',
    last_log_pos bigint not null default 0,
    updated_at timestamp default current_timestamp
  );
  {% endif %}
{% endmacro %}

{# Returns a SELECT ... FOR UPDATE row lock statement (to be executed inside a transaction). #}
{% macro lock_pipeline_state(pipeline_name) %}
  {% if target.type in ['postgres', 'redshift'] %}
    select pipeline_name, last_log_file, last_log_pos
    from {{ etl_meta_schema() }}.pipeline_state
    where pipeline_name = '{{ pipeline_name }}'
    for update;
  {% elif target.type == 'mysql' %}
    select pipeline_name, last_log_file, last_log_pos
    from {{ etl_meta_schema() }}.pipeline_state
    where pipeline_name = '{{ pipeline_name }}'
    for update;
  {% else %}
    select pipeline_name, last_log_file, last_log_pos
    from {{ etl_meta_schema() }}.pipeline_state
    where pipeline_name = '{{ pipeline_name }}';
  {% endif %}
{% endmacro %}

{# Unified interface (Kimchinam v7 contract-first) #}
{% macro init_metadata_tables() %}
  {{ init_etl_metadata_tables() }}
{% endmacro %}

{# Returns exactly one row with numeric watermark values (defaults to 0 if not present). #}
{% macro stage_event_watermark_read(pipeline_name) %}
  select
    coalesce(
      {% if target.type in ['postgres', 'redshift'] %}
      (select last_log_file::text from {{ etl_meta_schema() }}.pipeline_state where pipeline_name = '{{ pipeline_name }}'),
      {% elif target.type == 'mysql' %}
      (select cast(last_log_file as char(512)) from {{ etl_meta_schema() }}.pipeline_state where pipeline_name = '{{ pipeline_name }}'),
      {% else %}
      (select cast(last_log_file as varchar(512)) from {{ etl_meta_schema() }}.pipeline_state where pipeline_name = '{{ pipeline_name }}'),
      {% endif %}
      ''
    ) as last_log_file,
    coalesce(
      (select last_log_pos from {{ etl_meta_schema() }}.pipeline_state where pipeline_name = '{{ pipeline_name }}'),
      0
    ) as last_log_pos
{% endmacro %}

{# Atomic commit primitive: upsert new watermark pointer. #}
{% macro commit_pipeline_state(pipeline_name, new_last_log_file, new_last_log_pos) %}
  {% if target.type in ['postgres', 'redshift'] %}
    insert into {{ etl_meta_schema() }}.pipeline_state (
      pipeline_name, last_log_file, last_log_pos, updated_at
    )
    values (
      '{{ pipeline_name }}',
      left(coalesce(({{ new_last_log_file }})::text, ''), 512),
      cast(({{ new_last_log_pos }}) as bigint),
      current_timestamp
    )
    on conflict (pipeline_name) do update set
      last_log_file = excluded.last_log_file,
      last_log_pos = excluded.last_log_pos,
      updated_at = current_timestamp;
  {% elif target.type == 'mysql' %}
    insert into {{ etl_meta_schema() }}.pipeline_state (
      pipeline_name, last_log_file, last_log_pos, updated_at
    )
    values (
      '{{ pipeline_name }}',
      left(cast(({{ new_last_log_file }}) as char(512)), 512),
      cast(({{ new_last_log_pos }}) as signed),
      current_timestamp
    )
    on duplicate key update
      last_log_file = values(last_log_file),
      last_log_pos = values(last_log_pos),
      updated_at = current_timestamp;
  {% else %}
    insert into {{ etl_meta_schema() }}.pipeline_state (
      pipeline_name, last_log_file, last_log_pos, updated_at
    )
    values (
      '{{ pipeline_name }}',
      cast(({{ new_last_log_file }}) as varchar(512)),
      cast(({{ new_last_log_pos }}) as bigint),
      current_timestamp
    );
  {% endif %}
{% endmacro %}

{# ============================================================================
  Update pipeline_state watermark by looking up latest from staging table.
  This avoids passing complex SELECT expressions into commit_pipeline_state()
  as macro arguments (dbt/Jinja parse can break around commas inside ORDER BY).
  Usage: commit_pipeline_state_from_staging('source.schema.Table', 'Table')
  where staging relation is `stg_<raw_table>`.
  ============================================================================ #}
{% macro commit_pipeline_state_from_staging(pipeline_name, raw_table) %}
  {% set stg_name = 'stg_' ~ raw_table %}
  {% if target.type in ['postgres', 'redshift'] %}
    insert into {{ etl_meta_schema() }}.pipeline_state (
      pipeline_name, last_log_file, last_log_pos, updated_at
    )
    values (
      '{{ pipeline_name }}',
      coalesce(
        (select {{ cdc_log_file_sort_key('__w.cdc_log_file') }} from {{ source('staging', stg_name) }} as __w
          order by {{ cdc_log_file_sort_key('__w.cdc_log_file') }} desc, __w.cdc_log_pos desc limit 1
        ),
        0
      ),
      cast((
        select cdc_log_pos from {{ source('staging', stg_name) }} as __w
          order by {{ cdc_log_file_sort_key('__w.cdc_log_file') }} desc, __w.cdc_log_pos desc limit 1
      ) as bigint),
      current_timestamp
    )
    on conflict (pipeline_name) do update set
      last_log_file = excluded.last_log_file,
      last_log_pos = excluded.last_log_pos,
      updated_at = current_timestamp;
  {% elif target.type == 'mysql' %}
    insert into {{ etl_meta_schema() }}.pipeline_state (
      pipeline_name, last_log_file, last_log_pos, updated_at
    )
    values (
      '{{ pipeline_name }}',
      left(cast((
        select cdc_log_file from {{ source('staging', stg_name) }} as __w
          order by __w.cdc_log_file desc, __w.cdc_log_pos desc limit 1
      ) as char(512)), 512),
      cast((
        select cdc_log_pos from {{ source('staging', stg_name) }} as __w
          order by __w.cdc_log_file desc, __w.cdc_log_pos desc limit 1
      ) as signed),
      current_timestamp
    )
    on duplicate key update
      last_log_file = values(last_log_file),
      last_log_pos = values(last_log_pos),
      updated_at = current_timestamp;
  {% else %}
    insert into {{ etl_meta_schema() }}.pipeline_state (
      pipeline_name, last_log_file, last_log_pos, updated_at
    )
    values (
      '{{ pipeline_name }}',
      cast((
        select cdc_log_file from {{ source('staging', stg_name) }} as __w
          order by __w.cdc_log_file desc, __w.cdc_log_pos desc limit 1
      ) as varchar(512)),
      cast((
        select cdc_log_pos from {{ source('staging', stg_name) }} as __w
          order by __w.cdc_log_file desc, __w.cdc_log_pos desc limit 1
      ) as bigint),
      current_timestamp
    );
  {% endif %}
{% endmacro %}

{# Sau khi stg incremental build xong: ghi max(cdc_log_file, cdc_log_pos) lexicographic từ {{ this }} vào pipeline_state.
   Bảng rỗng → SELECT 0 dòng → không insert (giữ cursor cũ). Chạy trong post_hook.
   Khóa mặc định = this.schema__this.identifier (khớp cdc_state). Model adhoc_* không alias → không ghi (tránh pipeline_name kiểu …__adhoc_70c98e41) trừ var dimfact_commit_adhoc_pipeline_state=true. #}
{% macro commit_pipeline_state_from_this(state_pipeline_key=none) %}
{% if state_pipeline_key is not none and (state_pipeline_key | string | trim) != '' %}
  {% set _pn = state_pipeline_key | string | trim %}
{% else %}
  {% set _id = this.identifier | string %}
  {% if (_id.startswith('adhoc_')) and not var('dimfact_commit_adhoc_pipeline_state', false) %}
    {% set _pn = '' %}
  {% else %}
    {% set _pn = this.schema ~ '__' ~ this.identifier %}
  {% endif %}
{% endif %}
{% if (_pn | string | trim) == '' %}
{# no-op #}
{% else %}
{% set _pn_sql = _pn | replace("'", "''") %}
{% if target.type in ['postgres', 'redshift'] %}
insert into {{ etl_meta_schema() }}.pipeline_state (
  pipeline_name, last_log_file, last_log_pos, updated_at
)
select
  '{{ _pn_sql }}',
  left(trim(both from coalesce(cast(_w."cdc_log_file" as varchar), '')), 512),
  coalesce(cast(_w."cdc_log_pos" as bigint), 0::bigint),
  current_timestamp
from (
  select "cdc_log_file", "cdc_log_pos"
  from {{ this }}
  order by "cdc_log_file" desc nulls last, "cdc_log_pos" desc nulls last
  limit 1
) as _w
on conflict (pipeline_name) do update set
  last_log_file = excluded.last_log_file,
  last_log_pos = excluded.last_log_pos,
  updated_at = excluded.updated_at;
{% elif target.type == 'mysql' %}
insert into {{ etl_meta_schema() }}.pipeline_state (
  pipeline_name, last_log_file, last_log_pos, updated_at
)
select
  '{{ _pn_sql }}',
  left(trim(both from coalesce(cast(_w.cdc_log_file as char), '')), 512),
  coalesce(cast(_w.cdc_log_pos as signed), 0),
  current_timestamp
from (
  select cdc_log_file, cdc_log_pos
  from {{ this }}
  order by cdc_log_file desc, cdc_log_pos desc
  limit 1
) as _w
on duplicate key update
  last_log_file = values(last_log_file),
  last_log_pos = values(last_log_pos),
  updated_at = values(updated_at);
{% endif %}
{% endif %}
{% endmacro %}

{% macro upsert_etl_batch_history(batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at) %}
  {% if target.type in ['postgres', 'redshift'] %}
    insert into {{ etl_meta_schema() }}.etl_batch_history (
      batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at, updated_at
    )
    values (
      '{{ batch_id }}',
      '{{ run_id }}',
      '{{ status }}',
      '{{ max_cdc_cursor_in_batch }}',
      cast('{{ max_cdc_updated_at }}' as timestamp),
      current_timestamp
    )
    on conflict (batch_id) do update set
      run_id = excluded.run_id,
      status = excluded.status,
      max_cdc_cursor_in_batch = excluded.max_cdc_cursor_in_batch,
      max_cdc_updated_at = excluded.max_cdc_updated_at,
      updated_at = current_timestamp;
  {% elif target.type == 'mysql' %}
    insert into {{ etl_meta_schema() }}.etl_batch_history (
      batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at, updated_at
    )
    values (
      '{{ batch_id }}',
      '{{ run_id }}',
      '{{ status }}',
      '{{ max_cdc_cursor_in_batch }}',
      cast('{{ max_cdc_updated_at }}' as datetime),
      current_timestamp
    )
    on duplicate key update
      run_id = values(run_id),
      status = values(status),
      max_cdc_cursor_in_batch = values(max_cdc_cursor_in_batch),
      max_cdc_updated_at = values(max_cdc_updated_at),
      updated_at = current_timestamp;
  {% else %}
    insert into {{ etl_meta_schema() }}.etl_batch_history (
      batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at, updated_at
    )
    values (
      '{{ batch_id }}',
      '{{ run_id }}',
      '{{ status }}',
      '{{ max_cdc_cursor_in_batch }}',
      cast('{{ max_cdc_updated_at }}' as timestamp),
      current_timestamp
    );
  {% endif %}
{% endmacro %}

{% macro upsert_etl_batch_history_from_relation(batch_id, run_id, status, relation) %}
  {% if target.type in ['postgres', 'redshift'] %}
    insert into {{ etl_meta_schema() }}.etl_batch_history (
      batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at
    )
    values (
      '{{ batch_id }}',
      '{{ run_id }}',
      '{{ status }}',
      (
        select cast(max("_ab_cdc_cursor") as varchar)
        from {{ relation }}
      ),
      (
        select cast(max("cdc_updated_at") as timestamp)
        from {{ relation }}
      )
    )
    on conflict (batch_id) do update set
      run_id = excluded.run_id,
      status = excluded.status,
      max_cdc_cursor_in_batch = excluded.max_cdc_cursor_in_batch,
      max_cdc_updated_at = excluded.max_cdc_updated_at,
      updated_at = current_timestamp;
  {% elif target.type == 'mysql' %}
    insert into {{ etl_meta_schema() }}.etl_batch_history (
      batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at
    )
    values (
      '{{ batch_id }}',
      '{{ run_id }}',
      '{{ status }}',
      (
        select cast(max(`_ab_cdc_cursor`) as char)
        from {{ relation }}
      ),
      (
        select cast(max(`cdc_updated_at`) as datetime)
        from {{ relation }}
      )
    )
    on duplicate key update
      run_id = values(run_id),
      status = values(status),
      max_cdc_cursor_in_batch = values(max_cdc_cursor_in_batch),
      max_cdc_updated_at = values(max_cdc_updated_at),
      updated_at = current_timestamp;
  {% else %}
    insert into {{ etl_meta_schema() }}.etl_batch_history (
      batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at
    )
    values (
      '{{ batch_id }}',
      '{{ run_id }}',
      '{{ status }}',
      (
        select cast(max("_ab_cdc_cursor") as varchar)
        from {{ relation }}
      ),
      (
        select cast(max("cdc_updated_at") as timestamp)
        from {{ relation }}
      )
    );
  {% endif %}
{% endmacro %}

{% macro upsert_etl_cdc_watermark(source_table, last_cursor, last_log_pos, last_sync_ts) %}
  {% if target.type in ['postgres', 'redshift'] %}
    insert into {{ etl_meta_schema() }}.etl_cdc_watermark (
      source_table, last_cursor, last_log_pos, last_sync_ts, updated_at
    )
    values (
      '{{ source_table }}',
      '{{ last_cursor }}',
      '{{ last_log_pos }}',
      cast('{{ last_sync_ts }}' as timestamp),
      current_timestamp
    )
    on conflict (source_table) do update set
      last_cursor = excluded.last_cursor,
      last_log_pos = excluded.last_log_pos,
      last_sync_ts = excluded.last_sync_ts,
      updated_at = current_timestamp;
  {% elif target.type == 'mysql' %}
    insert into {{ etl_meta_schema() }}.etl_cdc_watermark (
      source_table, last_cursor, last_log_pos, last_sync_ts, updated_at
    )
    values (
      '{{ source_table }}',
      '{{ last_cursor }}',
      '{{ last_log_pos }}',
      cast('{{ last_sync_ts }}' as datetime),
      current_timestamp
    )
    on duplicate key update
      last_cursor = values(last_cursor),
      last_log_pos = values(last_log_pos),
      last_sync_ts = values(last_sync_ts),
      updated_at = current_timestamp;
  {% else %}
    insert into {{ etl_meta_schema() }}.etl_cdc_watermark (
      source_table, last_cursor, last_log_pos, last_sync_ts, updated_at
    )
    values (
      '{{ source_table }}',
      '{{ last_cursor }}',
      '{{ last_log_pos }}',
      cast('{{ last_sync_ts }}' as timestamp),
      current_timestamp
    );
  {% endif %}
{% endmacro %}

{% macro upsert_etl_cdc_watermark_from_relation(source_table, relation) %}
  {% if target.type in ['postgres', 'redshift'] %}
    insert into {{ etl_meta_schema() }}.etl_cdc_watermark (
      source_table, last_cursor, last_log_pos, last_sync_ts, updated_at
    )
    values (
      '{{ source_table }}',
      coalesce(
        (select max("_ab_cdc_cursor")::text from {{ relation }}),
        (select last_cursor from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        '0'
      ),
      coalesce(
        (select last_log_pos from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        '0'
      ),
      coalesce(
        (select max("cdc_updated_at")::timestamp from {{ relation }}),
        (select last_sync_ts from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        current_timestamp
      ),
      current_timestamp
    )
    on conflict (source_table) do update set
      last_cursor = excluded.last_cursor,
      last_log_pos = excluded.last_log_pos,
      last_sync_ts = excluded.last_sync_ts,
      updated_at = current_timestamp;
  {% elif target.type == 'mysql' %}
    insert into {{ etl_meta_schema() }}.etl_cdc_watermark (
      source_table, last_cursor, last_log_pos, last_sync_ts, updated_at
    )
    values (
      '{{ source_table }}',
      coalesce(
        (select cast(max(`_ab_cdc_cursor`) as char) from {{ relation }}),
        (select last_cursor from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        '0'
      ),
      coalesce(
        (select last_log_pos from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        '0'
      ),
      coalesce(
        (select cast(max(`cdc_updated_at`) as datetime) from {{ relation }}),
        (select last_sync_ts from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        current_timestamp
      ),
      current_timestamp
    )
    on duplicate key update
      last_cursor = values(last_cursor),
      last_log_pos = values(last_log_pos),
      last_sync_ts = values(last_sync_ts),
      updated_at = current_timestamp;
  {% else %}
    insert into {{ etl_meta_schema() }}.etl_cdc_watermark (
      source_table, last_cursor, last_log_pos, last_sync_ts, updated_at
    )
    values (
      '{{ source_table }}',
      coalesce(
        (select cast(max("_ab_cdc_cursor") as varchar) from {{ relation }}),
        (select last_cursor from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        '0'
      ),
      coalesce(
        (select last_log_pos from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        '0'
      ),
      coalesce(
        (select cast(max("cdc_updated_at") as timestamp) from {{ relation }}),
        (select last_sync_ts from {{ etl_meta_schema() }}.etl_cdc_watermark where source_table = '{{ source_table }}'),
        current_timestamp
      ),
      current_timestamp
    );
  {% endif %}
{% endmacro %}

