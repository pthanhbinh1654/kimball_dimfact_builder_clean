## Phase 0 Audit — Current implementation vs Kimchinam v7 (Contract)

Reference: [`stagingdimfact/deploy/Kimchinam.md`](stagingdimfact/deploy/Kimchinam.md)

### 0) Contract (v7) — what must be true
From Kimchinam v7:

1. CDC log = single source of truth
2. Incremental = 100% CDC log ordering (log_file, log_pos)
3. Exactly-once / deterministic replay / idempotent
4. State in DB
5. Watermark control must be global, atomic transaction, and must not be committed early
6. Staging = append-only event stream (event-level idempotency PK(log_file, log_pos))
7. Dim = SCD2 ordered apply (event-driven fan-in, close+insert on change, delete => close)
8. Fact = has 2 patterns + idempotent merge
9. Orchestration = stateless (Airflow only executes SQL artifacts)

### 1) Current implementation — evidence map (code-level)

#### 1.1 Metadata layer
* Macros: [`stagingdimfact/deploy/macros/etl_metadata.sql`](stagingdimfact/deploy/macros/etl_metadata.sql)
  * `etl_cdc_watermark(source_table, last_cursor, last_log_pos, last_sync_ts)`
  * `etl_batch_history(batch_id, run_id, status, max_cdc_cursor_in_batch, max_cdc_updated_at)`
  * Watermark update macro: `upsert_etl_cdc_watermark_from_relation(...)`

Evidence:
* `upsert_etl_cdc_watermark_from_relation(...)` uses `max(_ab_cdc_cursor)` for `last_cursor` and `max(cdc_updated_at)` for `last_sync_ts` (not log_file/log_pos driven).
* Batch history is updated from relation (`max(_ab_cdc_cursor)`, `max(cdc_updated_at)`).

#### 1.2 Staging generator + template
* Generator: [`stagingdimfact/deploy/scripts/dwgen/generator/staging.py`](stagingdimfact/deploy/scripts/dwgen/generator/staging.py)
* Template (latest/join-safe): [`stagingdimfact/deploy/scripts/dwgen/templates/staging_latest.sql.j2`](stagingdimfact/deploy/scripts/dwgen/templates/staging_latest.sql.j2)
* Optional legacy history template exists: [`stagingdimfact/deploy/scripts/dwgen/templates/staging_history.sql.j2`](stagingdimfact/deploy/scripts/dwgen/templates/staging_history.sql.j2)

Evidence:
* `staging_latest.sql.j2`:
  * CDC incremental filter uses `where _ab_cdc_cursor > last_cursor` (cursor-driven, not (log_file, log_pos)-driven).
  * Output is *latest deduped* (row_number / distinct_on), not an append-only event stream.
  * Incremental strategy uses `delete+insert` (unique_key = dedup grain).
* `staging_history.sql.j2`:
  * explicitly says “HISTORY: keep 100% CDC history”, but does not implement cursor-driven WHERE filtering in the shown template (and appears to be legacy/unwired in deploy generator).
* Deploy generator (`staging.py`) returns only `sql_latest` (no `sql_history` emitted in the current deploy generator path).

Conclusion:
* Current deploy path strongly behaves as “latest-dedup staging”, not “append-only event stream staging” as required by Kimchinam v7.

#### 1.3 Dim generator + template
* Generator: [`stagingdimfact/deploy/scripts/dwgen/generator/dimension.py`](stagingdimfact/deploy/scripts/dwgen/generator/dimension.py)
* Template: [`stagingdimfact/deploy/scripts/dwgen/templates/dimension.sql.j2`](stagingdimfact/deploy/scripts/dwgen/templates/dimension.sql.j2)

Evidence:
* Dim joins staging input via dbt `source(source_name, stg_...)` (recent hardening).
* SCD2 logic uses `staged_latest` (row_number partition by business key) and hash_diff change detection.
* Uses `merge` incremental strategy for SCD2/6.
* Includes `etl_batch_id` projection and in prior versions may filter by batch (runtime errors observed indicate schema coupling).

Conclusion:
* Dim is not “event-driven ordered apply” at log_file/log_pos granularity; it is “change detection vs staged_latest” at natural key level.

#### 1.4 Fact generator + template
* Generator: [`stagingdimfact/deploy/scripts/dwgen/generator/fact.py`](stagingdimfact/deploy/scripts/dwgen/generator/fact.py)
* Template: [`stagingdimfact/deploy/scripts/dwgen/templates/fact.sql.j2`](stagingdimfact/deploy/scripts/dwgen/templates/fact.sql.j2)

Evidence:
* Fact source reads staging via dbt `ref(stg_...)` in deploy template.
* Fact dedups source by fact grain and orders by `_ab_cdc_cursor desc`.
* Incremental idempotency is `pre_hook delete where etl_batch_id = ...` then re-insert.
* Watermark update happens inside fact `post_hook` by calling `upsert_etl_cdc_watermark_from_relation` per source table.

Conclusion:
* Fact incremental idempotency is batch-scoped (delete+insert), not event-idempotency via PK(log_file, log_pos) constraints.

### 2) Contract mismatch matrix (requirement -> current behavior -> impact)

#### 2.1 Incremental keying: (log_file, log_pos) required; current uses `_ab_cdc_cursor`
* Required: Kimchinam v7 staging WHERE and global pipeline_state are log_file/log_pos-driven.
* Current:
  * staging_latest WHERE: `_ab_cdc_cursor > last_cursor`
  * watermark macro: `max(_ab_cdc_cursor)` for last_cursor
* Impact:
  * If cursor ordering does not strictly preserve (log_file, log_pos) semantics for your pipeline, you risk missing/out-of-order events relative to contract.
  * Deterministic replay becomes harder when cursor is the only state pointer.

#### 2.2 Staging model semantics: append-only event stream required; current emits “latest dedup”
* Required: staging append-only event stream with PK(log_file, log_pos)
* Current:
  * staging_latest dedups before output; incremental uses delete+insert
* Impact:
  * Dim ordered apply cannot “replay every intermediate change” for SCD2 if staging does not keep event timeline per natural key.
  * Exactly-once at event-level is not guaranteed by PK constraint(log_file,log_pos) in staging output.

#### 2.3 Watermark atomicity: global locked transaction required; current is per-model upsert
* Required:
  * global `pipeline_state` with single transaction and lock; “commit after pipeline success only”.
* Current:
  * metadata tables are `etl_cdc_watermark` and `etl_batch_history`
  * watermark update is performed in fact post_hook per source table (upsert)
* Impact:
  * Not the same as “atomic+locked transaction over staging+dim+fact”.
  * Failure modes: if orchestration spans multiple dbt invocations, there is no guaranteed atomic barrier across models.

#### 2.4 Idempotency: constraint + merge required; current is delete+insert by batch_id
* Required:
  * event-level idempotency via constraint PK(log_file, log_pos), plus merge
* Current:
  * staging/fact incremental uses `delete+insert` with `unique_key` (grain) or batch_id scoped delete
* Impact:
  * Reprocessing can be correct only if delete+insert boundaries match exactly the intended event set.
  * Does not provide event-level exactly-once semantics.

#### 2.5 Multi-source dependency robustness: ref(stg_...) fragility risk
* Required:
  * orchestration stateless; Airflow executes exported SQL artifacts; templates should compile regardless of runtime staging node availability.
* Current:
  * deploy fact template uses `ref(stg_...)`
  * dimension hardening moved to `source()`, but fact may still depend on node existence.
* Impact:
  * “node not found: stg_xxx” failures when running dim/fact standalone (observed earlier in conversation).

#### 2.6 Template duplication (scripts vs deploy) is a systemic correctness risk
* Required:
  * single source of truth templates + versioning
* Current:
  * at least templates/generators exist in both:
    * `stagingdimfact/deploy/scripts/dwgen/templates/*`
    * `stagingdimfact/scripts/dwgen/templates/*`
  * unit tests may target `stagingdimfact/scripts/...`, while production runtime uses `stagingdimfact/deploy/...`
* Impact:
  * “fixed according to tests but still broken in deploy” class of bugs.

### 3) UI/UX mismatch with v7 orchestration statelessness
* UI surfaces presets for running staging/dim/fact separately.
* v7 expectation: Airflow executes exported DAG artifacts; server should primarily generate artifacts + show observability.
* Impact:
  * Users can create states where staging schema doesn’t match templates (etl_batch_id missing, staging not rebuilt), causing runtime failures.

### 4) Immediate findings (phase-0 conclusions)
1. Current deploy path does not satisfy v7’s staging append-only event stream semantics.
2. Incremental correctness is cursor-driven but v7 expects log_file/log_pos-driven semantics.
3. Watermark commit is not “global atomic+locked transaction” as v7 states; it is distributed via model post_hooks.
4. Idempotency is batch-scoped delete+insert rather than event-level constraint PK(log_file,log_pos) + merge.
5. There is a template duplication risk (scripts vs deploy), undermining the “single source of truth” platform requirement.

### 5) What Phase 1+ should explicitly deliver (design constraints)
To align with Kimchinam v7, the next refactor phases must:
* Introduce a canonical “event staging” model with PK(log_file,log_pos), append-only semantics.
* Make incremental filters and watermark pointers strictly (log_file,log_pos) driven.
* Implement global pipeline_state with locked transaction (single commit barrier after pipeline success).
* Refactor dim to apply SCD2 ordered over the event stream timeline (not only staged_latest).
* Ensure fact incremental and watermark commit are consistent with global atomic commit semantics.
* Eliminate template duplication and ensure preview/write/export/runtime all use the same canonical template engine.

