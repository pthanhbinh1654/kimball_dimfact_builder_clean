#!/usr/bin/env bash
set -euo pipefail

# Drop all BASE TABLEs in a staging schema (for test/deploy cleanup).
# Required env:
#   DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME, STAGING_SCHEMA
# Optional:
#   CLEANUP_STAGING_TABLES=1|0 (default 1)
#   CLEANUP_ONLY_STG_PREFIX=1|0 (default 1)  -> only drop tables starting with stg_
#   CLEANUP_DRY_RUN=1|0 (default 0)          -> print targets, do not drop

CLEANUP_STAGING_TABLES="${CLEANUP_STAGING_TABLES:-1}"
CLEANUP_ONLY_STG_PREFIX="${CLEANUP_ONLY_STG_PREFIX:-1}"
CLEANUP_DRY_RUN="${CLEANUP_DRY_RUN:-0}"

ts() { date '+%Y-%m-%d %H:%M:%S'; }
log() { echo "[$(ts)] $*"; }

if [[ "${CLEANUP_STAGING_TABLES}" != "1" ]]; then
  log "Skip staging cleanup (CLEANUP_STAGING_TABLES=${CLEANUP_STAGING_TABLES})"
  exit 0
fi

for v in DB_HOST DB_PORT DB_USER DB_PASSWORD DB_NAME STAGING_SCHEMA; do
  if [[ -z "${!v:-}" ]]; then
    log "ERROR: missing required env ${v}"
    exit 2
  fi
done

if ! command -v psql >/dev/null 2>&1; then
  log "ERROR: psql not found"
  exit 2
fi

name_filter=""
if [[ "${CLEANUP_ONLY_STG_PREFIX}" == "1" ]]; then
  name_filter="and table_name like 'stg\\_%' escape '\\'"
fi

list_q="
select table_name
from information_schema.tables
where table_schema = '${STAGING_SCHEMA}'
  and table_type = 'BASE TABLE'
  ${name_filter}
order by table_name;"

table_names="$(PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -At -c "$list_q" 2>/dev/null || true)"

if [[ -z "$table_names" ]]; then
  log "No BASE TABLE found in staging schema=${STAGING_SCHEMA}, nothing to cleanup."
  exit 0
fi

if [[ "${CLEANUP_DRY_RUN}" == "1" ]]; then
  log "DRY_RUN=1. Candidate tables in schema=${STAGING_SCHEMA}:"
  while IFS= read -r t; do
    [[ -n "$t" ]] && log "  would_drop ${STAGING_SCHEMA}.${t}"
  done <<<"$table_names"
  log "Dry-run done."
  exit 0
fi

log "Cleanup staging schema=${STAGING_SCHEMA}: dropping BASE TABLEs."
dropped=0
while IFS= read -r t; do
  [[ -z "$t" ]] && continue
  if PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
    -v ON_ERROR_STOP=1 \
    -c "drop table if exists \"${STAGING_SCHEMA}\".\"${t}\" cascade;" >/dev/null 2>&1; then
    dropped=$((dropped + 1))
    log "  dropped ${STAGING_SCHEMA}.${t}"
  else
    log "WARNING: failed to drop ${STAGING_SCHEMA}.${t}"
  fi
done <<<"$table_names"

log "Cleanup done: dropped=${dropped} schema=${STAGING_SCHEMA}"
