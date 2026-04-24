# Phase 2 — Canonical templates & SQL versioning

## Single template root

- **Canonical directory:** `stagingdimfact/deploy/scripts/dwgen/templates/`
- **Resolution:** `dwgen.paths.get_templates_dir()`
  - Override: environment variable `DWGEN_TEMPLATES_ROOT`
  - Else: walk parents from `paths.py` until `stagingdimfact/deploy/scripts/dwgen/templates/staging_latest.sql.j2` exists
  - Fallback: package-local `dwgen/templates/`

All generator packages (`scripts/dwgen`, `stagingdimfact/scripts/dwgen`, `stagingdimfact/deploy/scripts/dwgen`) ship the same `paths.py` so imports resolve to the same templates when the repo layout is present.

## SQL artifact banner

Every generated model SQL is prefixed with parseable comments:

```sql
-- dimfact_sql_version: kimchinam-v7.2025.03.13
-- dimfact_generator: staging_latest
-- dimfact_model: ...
```

Bump `SQL_TEMPLATE_VERSION` in `dwgen/paths.py` when templates or generator contracts change.

## Extra template

- `intermediate.sql.j2` lives in the canonical folder (copied from legacy `scripts/dwgen/templates`) so intermediate generator uses the same root.

## Phase 4 (partial) — Dimension CDC ordering

- SCD2/6: inject `_ab_cdc_log_file` / `_ab_cdc_log_pos` into `source` when present in `attribute_types` or `tables_meta`.
- `dimension.sql.j2`: `staged_latest` / `transformed_raw` `row_number` **ORDER BY** prefers `_cdc_ord_file`, `_cdc_ord_pos` when both exist (Kimchinam v7 ordering).

### Multi-source fan-in (Kimchinam v7)

- **Default:** `dim_fanin_mode='join'` — dedup CTE per staging + `LEFT`/`INNER` join (entity assembly).
- **Union stream:** `dim_fanin_mode='union'` on `DimConfig` (hoặc `generate_from_raw(..., dim_fanin_mode='union')`) — `UNION ALL` các nhánh đã align cột từ `column_sources`; validator **không** bắt buộc `join_conditions`.
- **Tests:** `test_multi_table_union_fanin_kimchinam` trong `tests/test_dim_entity_assembly.py`.

Remaining t4 work: optional physical columns trên dim cho guard idempotency theo `(event_id, log_file, log_pos)` nếu cần vượt qua surrogate key; UI/API expose `dim_fanin_mode`.
