## Phase 1 Implementation Progress (Kimchinam v7)

### Inputs / Contract assumptions
* Kimchinam v7 contract:
  * Watermark incremental predicate must use `(log_file, log_pos)`:
    * `log_file > last_log_file OR (log_file = last_log_file AND log_pos > last_log_pos)`
  * Staging is required to support event-level idempotency (PK: `log_file, log_pos`) and commit watermark only after the full pipeline succeeds.
* Your clarifications for this implementation:
  1. Airflow runs `staging + dim + fact` in the same `dbt` invocation.
  2. Keep “exactly-once by event” as the guiding semantics.

### What I implemented (now)
This phase focused on introducing `pipeline_state` primitives and wiring watermark read/commit into existing templates (without yet rewriting staging into the full append-only event-layer).

#### 1) Metadata store: `pipeline_state` + primitives
Added `pipeline_state(pipeline_name, last_log_file, last_log_pos, updated_at)` and the following dbt macro primitives (implemented in both duplicated macro locations):
* `create_pipeline_state()`
* `lock_pipeline_state(pipeline_name)` (interface only; current wiring does not yet enforce lock-before-staging across the whole pipeline transaction)
* `commit_pipeline_state(pipeline_name, new_last_log_file, new_last_log_pos)`
* Wrapper / interface alignment:
  * `init_metadata_tables()` (aliases `init_etl_metadata_tables()`)
  * `stage_event_watermark_read(pipeline_name)` (returns exactly one row with default 0)

Locations:
* `macros/etl_metadata.sql`
* `stagingdimfact/deploy/macros/etl_metadata.sql`

#### 2) Staging watermark read: `staging_latest.sql.j2`
Updated the incremental filter predicate in `staging_latest.sql.j2` to read from `pipeline_state` using `(log_file, log_pos)` ordering, instead of using the legacy `etl_cdc_watermark.last_cursor`.

Also modified staging output to ensure `cdc_log_file` and `cdc_log_pos` are kept in the final SELECT even when UI excludes “system columns”, because fact commit now depends on them.

Locations:
* `stagingdimfact/deploy/scripts/dwgen/templates/staging_latest.sql.j2`
* `stagingdimfact/scripts/dwgen/templates/staging_latest.sql.j2` (kept consistent for template behavior)

#### 3) Watermark commit: `fact.sql.j2` post_hook
Replaced `upsert_etl_cdc_watermark_from_relation(...)` with `commit_pipeline_state(...)` in the incremental fact `post_hook`.

The commit computes:
* `max(cdc_log_file)` and `max(cdc_log_pos)` from the corresponding staging latest relation.

Location:
* `stagingdimfact/deploy/scripts/dwgen/templates/fact.sql.j2`

### Remaining gaps vs “strict Kimchinam v7 atomic runner”
* Current dbt execution model still commits watermark from fact model post-hooks, which is not yet the “single DUY NHẤT transaction that spans staging+dim+fact” runner described in Kimchinam.
* Staging is still using the “latest dedup” template shape; the full “event-layer append-only PK(log_file, log_pos) + replay-ready stream semantics” rewrite is still a later Phase (generator/template rewrite).
* Dimension/fact idempotency guards are not yet fully expressed as “NOT EXISTS(id + log_file + log_pos)” semantics across all layers (also part of later template rewrites).

### Next Phase suggestion (Phase 2/3 direction)
To fully realize “exactly-once by event” and atomic watermark commit, the next implementation should:
* Rewrite staging generator/template into the true append-only event-layer with `PRIMARY KEY (log_file, log_pos)` and event_id columns surfaced end-to-end.
* Then rewrite dim/fact generators to use event-driven ordered apply + event-level idempotent guards.
* Finally, introduce a deterministic “pipeline end commit” artifact (runner model or equivalent) so `pipeline_state` updates happen only after the entire pipeline succeeds.

