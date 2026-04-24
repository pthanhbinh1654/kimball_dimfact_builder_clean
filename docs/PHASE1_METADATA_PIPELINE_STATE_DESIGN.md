## Phase 1 Design — Kimchinam v7 `pipeline_state` + atomic watermark commit

Reference: [`stagingdimfact/deploy/Kimchinam.md`](stagingdimfact/deploy/Kimchinam.md)

### 1) Problem statement (why current metadata is insufficient)
Kimchinam v7 requires:
* Global control via `pipeline_state`
* Strict rule: do not commit/update watermark early
* Use `BEGIN; SELECT ... FOR UPDATE; staging; dim; fact; UPDATE pipeline_state; COMMIT;`

Current implementation uses:
* `etl_cdc_watermark(source_table, last_cursor, last_log_pos, last_sync_ts)`
* `etl_batch_history(batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at)`
* Watermark update happens in `fact.sql.j2` `post_hook` via `upsert_etl_cdc_watermark_from_relation(...)`

This is logically “commit-after-fact” but not “atomic+locked transaction across the pipeline”.

### 2) Proposed metadata schema: `pipeline_state`

#### 2.1 Minimal schema (v7-aligned)
* `pipeline_state(pipeline_name PRIMARY KEY, last_log_file, last_log_pos, updated_at)`

#### 2.2 How to interpret `pipeline_name` for multi-table fan-out
Kimchinam v7 also states “multi-table critical” and “per-table watermark”.
To reconcile both without adding more global columns, recommended mapping:
* `pipeline_name = source_table` (one pipeline_state row per raw CDC table)
* For staging/dim/fact fan-in/out across multiple source_tables, Airflow executes pipelines per `source_table` (possibly in parallel) but each pipeline has its own atomic commit barrier.

If your Airbyte CDC guarantees a single global ordering across all tables and you truly want one global pointer, you can set:
* `pipeline_name = <single pipeline id>`
But then per-table watermark requirement must be revisited.

### 3) Proposed dbt macro interface (DB-only; server stateless)

Recommended macros (names are placeholders; adapt to your existing macro namespace):

1. `init_pipeline_state()`
   * DDL create table if not exists

2. `lock_pipeline_state(pipeline_name)`
   * `BEGIN; SELECT ... FOR UPDATE` or a DB-specific lock primitive
   * Returns row values (`last_log_file`, `last_log_pos`)

3. `read_pipeline_watermark(pipeline_name)`
   * Used by staging/dim/fact templates as the single watermark source

4. `commit_pipeline_state(pipeline_name, new_last_log_file, new_last_log_pos)`
   * Update only once at the end of the pipeline (after success)

### 4) Atomic transaction strategy: two viable approaches

#### Approach A (strictest): Single “pipeline runner” SQL model or stored procedure
To satisfy Kimchinam’s “no commit between staging/dim/fact” strictly, you need one execution unit that wraps:
* staging writes (events insert)
* dim SCD2 ordered apply
* fact merge
* watermark commit

In practice with dbt:
* Generate a dedicated dbt model per `pipeline_name` (or per run) that performs the full pipeline under one DB transaction.
* Internally, it may call other logic via SQL (CTEs / temp tables / dynamic SQL).

Alternative:
* Create DB stored procedure (e.g., Postgres function) `run_pipeline(pipeline_name, batch_id, run_id, ...)` that encapsulates all steps.
* dbt executes `CALL run_pipeline(...)`.

This makes the “atomic + locked transaction” explicit and enforceable.

#### Approach B (pragmatic): Lock+commit only in fact model (current style, but upgraded lock discipline)
You can strengthen current behavior by:
* Taking a row lock on `pipeline_state` in fact post_hook
* Recomputing/validating that staged/dim/fact completed for the same batch/run
* Updating `pipeline_state` in the same locked step

But you cannot fully guarantee Kimchinam’s “single transaction over all pipeline steps across multiple dbt models” unless you restructure execution (Approach A).

### 5) Migration mapping from current `etl_*` tables
Depending on final choice:

* Keep `etl_cdc_watermark` temporarily as compatibility layer (optional)
* `pipeline_state` becomes the authoritative watermark pointer
* `etl_batch_history` becomes pipeline audit/history only (not watermark state)

Concretely:
* Replace any logic reading `etl_cdc_watermark.last_cursor` with `pipeline_state.last_log_file/last_log_pos`
* Replace any watermark upsert macro with `commit_pipeline_state`

### 6) Next steps (for Phase 1 execution plan)
1. Decide Approach A vs B (strict vs pragmatic)
2. Define how `pipeline_name` is chosen for multi-table runs
3. Implement schema + macro interface in `macros/` (follow your naming conventions)
4. Update staging template contract to read watermark from `pipeline_state`
5. Update dim/fact to stop updating watermark and only commit once at pipeline end

