#!/usr/bin/env bash
set -euo pipefail

# Sequential dbt pipeline runner for Airflow/CLI.
# Order is fixed: staging -> dim -> fact.
# Includes lock, thread cap, per-stage timeout, and DIM bootstrap auto-detect.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="${PROJECT_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
# Default to the current user's dbt profile dir so the script works across servers/users.
PROFILES_DIR="${DBT_PROFILES_DIR:-${HOME}/.dbt}"
LOCK_FILE="${PIPELINE_LOCK_FILE:-/tmp/stagingdimfact_pipeline.lock}"
DBT_THREADS="${DBT_THREADS:-2}"
STAGE_TIMEOUT_SEC="${STAGE_TIMEOUT_SEC:-1800}"
AUTO_BOOTSTRAP_DIM="${AUTO_BOOTSTRAP_DIM:-1}"
# Cleanup staging BASE TABLEs after full pipeline run (mode=all).
# Default OFF để giữ lại toàn bộ bảng staging.
CLEANUP_STAGING_TABLES="${CLEANUP_STAGING_TABLES:-0}"

SELECT_STAGING="${SELECT_STAGING:-path:models/staging}"
SELECT_DIM="${SELECT_DIM:-path:models/dimensions}"
SELECT_FACT="${SELECT_FACT:-path:models/facts}"

# Optional: pass explicit vars JSON from Airflow if needed.
# Example:
# export DBT_VARS_JSON='{"raw_schema":"test_raw","staging_schema":"test_staging","dim_schema":"test_dim","fact_schema":"test_fact"}'
DBT_VARS_JSON="${DBT_VARS_JSON:-}"

if [[ -x "$PROJECT_DIR/.venv/bin/dbt" ]]; then
  DBT_BIN="${DBT_BIN:-$PROJECT_DIR/.venv/bin/dbt}"
else
  DBT_BIN="${DBT_BIN:-dbt}"
fi

MODE="all" # all|staging|dim|fact
while [[ $# -gt 0 ]]; do
  case "$1" in
    all|staging|dim|dimension|dimensions|fact|facts)
      MODE="$1"
      ;;
    --cleanup)
      CLEANUP_STAGING_TABLES=1
      # Khi bật --cleanup, mặc định dọn toàn bộ BASE TABLE trong schema staging.
      # Có thể override lại bằng env nếu cần chỉ dọn stg_*.
      CLEANUP_ONLY_STG_PREFIX="${CLEANUP_ONLY_STG_PREFIX:-0}"
      ;;
    -h|--help)
      MODE="--help"
      ;;
    *)
      echo "Unknown argument: $1"
      echo "Usage: $0 [all|staging|dim|fact] [--cleanup]"
      exit 2
      ;;
  esac
  shift
done

if [[ "$MODE" == "--help" ]]; then
  echo "Usage: $0 [all|staging|dim|fact] [--cleanup]"
  echo
  echo "Examples:"
  echo "  $0 all"
  echo "  $0 all --cleanup"
  echo "  CLEANUP_STAGING_TABLES=1 $0 all"
  exit 0
fi

ts() { date '+%Y-%m-%d %H:%M:%S'; }
log() { echo "[$(ts)] $*"; }
line() { printf '%*s\n' 90 '' | tr ' ' '-'; }
title() {
  line
  log "$*"
  line
}
TMP_PROFILE_DIRS=()

cleanup_tmp_profiles() {
  local d
  for d in "${TMP_PROFILE_DIRS[@]:-}"; do
    [[ -n "$d" && -d "$d" ]] && rm -rf "$d" || true
  done
}
trap cleanup_tmp_profiles EXIT

get_project_schemas() {
  python3 - "$PROJECT_DIR/dbt_project.yml" <<'PY'
import sys, yaml
fp = sys.argv[1]
data = yaml.safe_load(open(fp, 'r', encoding='utf-8')) or {}
v = data.get('vars') or {}
raw = (v.get('raw_schema') or 'raw').strip()
stg = (v.get('staging_schema') or v.get('input_schema') or 'staging').strip()
dim = (v.get('dim_schema') or v.get('output_schema') or 'dim').strip()
fact = (v.get('fact_schema') or 'fact').strip()
print(f"{raw}|{stg}|{dim}|{fact}")
PY
}

get_profile_conn() {
  python3 - "$PROJECT_DIR/dbt_project.yml" "$PROFILES_DIR/profiles.yml" <<'PY'
import sys, yaml
project_fp, profiles_fp = sys.argv[1], sys.argv[2]
project = yaml.safe_load(open(project_fp, 'r', encoding='utf-8')) or {}
profile_name = project.get('profile') or 'dimfact_profile'
profiles = yaml.safe_load(open(profiles_fp, 'r', encoding='utf-8')) or {}
prof = profiles.get(profile_name) or {}
target = prof.get('target') or 'dev'
outputs = prof.get('outputs') or {}
cfg = outputs.get(target) or {}
host = str(cfg.get('host') or 'localhost')
port = str(cfg.get('port') or 5432)
user = str(cfg.get('user') or '')
pwd = str(cfg.get('password') or '')
dbname = str(cfg.get('dbname') or cfg.get('database') or '')
print(f"{host}|{port}|{user}|{pwd}|{dbname}|{profile_name}|{target}")
PY
}

merge_vars_json() {
  local base="${1:-}"
  local extra="${2:-}"
  python3 - "$base" "$extra" <<'PY'
import sys, json
base_s = sys.argv[1].strip()
extra_s = sys.argv[2].strip()
obj = {}
if base_s:
    obj.update(json.loads(base_s))
if extra_s:
    obj.update(json.loads(extra_s))
print(json.dumps(obj, ensure_ascii=False))
PY
}

warn_case_conflicts() {
  local schema="$1"
  if ! command -v psql >/dev/null 2>&1; then
    return 0
  fi
  local q="
select lower(table_name) as folded, string_agg(table_name, ', ' order by table_name) as variants
from information_schema.tables
where table_schema = '$schema'
group by lower(table_name)
having count(*) > 1
order by folded
limit 20;"
  local out
  out=$(PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -At -F '|' -c "$q" 2>/dev/null || true)
  if [[ -n "$out" ]]; then
    log "WARNING: case-conflict relations detected in schema=$schema"
    while IFS='|' read -r folded variants; do
      log "  folded=${folded} variants=[${variants}]"
    done <<<"$out"
  fi
}

dim_bootstrap_needed() {
  if [[ "${AUTO_BOOTSTRAP_DIM}" != "1" ]]; then
    return 1
  fi
  if ! command -v psql >/dev/null 2>&1; then
    return 1
  fi
  local expected_dim_names
  expected_dim_names="$(python3 - "$PROJECT_DIR/models/dimensions" <<'PY'
import os, pathlib, sys
dim_dir = pathlib.Path(sys.argv[1])
if not dim_dir.exists():
    print("")
    raise SystemExit(0)
names = []
for p in sorted(dim_dir.glob("dim_*.sql")):
    stem = p.stem.strip()
    if not stem:
        continue
    # dim_date là table tĩnh, không dùng để quyết định bootstrap SCD2/incremental dims.
    if stem.lower() == "dim_date":
        continue
    names.append(stem.lower())
print(",".join(names))
PY
)"
  if [[ -z "${expected_dim_names}" ]]; then
    return 1
  fi

  local q_existing="
select lower(table_name)
from information_schema.tables
where table_schema = '$DIM_SCHEMA'
  and table_type in ('BASE TABLE', 'VIEW');"
  local existing_csv
  existing_csv="$(PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -At -c "$q_existing" 2>/dev/null | paste -sd, - || true)"

  python3 - "$expected_dim_names" "$existing_csv" <<'PY'
import sys
expected = {x for x in (sys.argv[1] or "").split(",") if x}
existing = {x for x in (sys.argv[2] or "").split(",") if x}
missing = sorted(expected - existing)
if missing:
    print("[dim-bootstrap] Missing dim relations:", ", ".join(missing))
    raise SystemExit(0)
raise SystemExit(1)
PY
}

run_stage() {
  local stage_name="$1"
  local selector="$2"
  local extra_vars_json="${3:-}"
  local merged_vars=""
  local stage_schema=""
  local stage_profiles_dir="$PROFILES_DIR"

  case "$stage_name" in
    staging) stage_schema="$STAGING_SCHEMA" ;;
    dim) stage_schema="$DIM_SCHEMA" ;;
    fact) stage_schema="$FACT_SCHEMA" ;;
    *) stage_schema="" ;;
  esac

  if [[ -n "$stage_schema" ]]; then
    stage_profiles_dir="$(python3 - "$PROJECT_DIR/dbt_project.yml" "$PROFILES_DIR/profiles.yml" "$stage_schema" <<'PY'
import sys, tempfile, yaml, pathlib
project_fp, profiles_fp, schema = sys.argv[1], sys.argv[2], sys.argv[3]
project = yaml.safe_load(open(project_fp, 'r', encoding='utf-8')) or {}
profile_name = project.get('profile') or 'dimfact_profile'
profiles = yaml.safe_load(open(profiles_fp, 'r', encoding='utf-8')) or {}
prof = profiles.get(profile_name) or {}
target = prof.get('target') or 'dev'
outputs = prof.get('outputs') or {}
if target in outputs and isinstance(outputs[target], dict):
    outputs[target]['schema'] = schema
tmp = tempfile.mkdtemp(prefix='dbt-stage-profile-')
pathlib.Path(tmp, 'profiles.yml').write_text(
    yaml.safe_dump(profiles, sort_keys=False, allow_unicode=True),
    encoding='utf-8',
)
print(tmp)
PY
)"
    TMP_PROFILE_DIRS+=("$stage_profiles_dir")
  fi

  if [[ -n "$DBT_VARS_JSON" || -n "$extra_vars_json" ]]; then
    merged_vars="$(merge_vars_json "$DBT_VARS_JSON" "$extra_vars_json")"
  fi

  title "START stage=${stage_name} selector=${selector} threads=${DBT_THREADS} target_schema=${stage_schema}"
  if [[ -n "$merged_vars" ]]; then
    log "dbt vars=${merged_vars}"
  fi
  log "Model list for stage=${stage_name}:"
  "$DBT_BIN" ls \
    --project-dir "$PROJECT_DIR" \
    --profiles-dir "$stage_profiles_dir" \
    --select "$selector" | sed 's/^/  - /'

  local -a cmd=(
    "$DBT_BIN" run
    --project-dir "$PROJECT_DIR"
    --profiles-dir "$stage_profiles_dir"
    --threads "$DBT_THREADS"
    --select "$selector"
  )
  if [[ -n "$merged_vars" ]]; then
    cmd+=(--vars "$merged_vars")
  fi

  if command -v timeout >/dev/null 2>&1; then
    timeout "$STAGE_TIMEOUT_SEC" "${cmd[@]}"
  else
    "${cmd[@]}"
  fi
  title "DONE stage=${stage_name}"
}

run_dim_stage() {
  if dim_bootstrap_needed; then
    log "DIM bootstrap auto-detected: no dim_* table in schema=${DIM_SCHEMA}"
    run_stage "dim" "$SELECT_DIM" '{"dimfact_runtime_disable_incremental": true}'
  else
    run_stage "dim" "$SELECT_DIM"
  fi
}

run_cleanup_staging() {
  if [[ ! -f "$PROJECT_DIR/scripts/cleanup_staging_tables.sh" ]]; then
    log "WARNING: cleanup script not found: $PROJECT_DIR/scripts/cleanup_staging_tables.sh"
    return 0
  fi
  title "START cleanup staging tables schema=${STAGING_SCHEMA} enabled=${CLEANUP_STAGING_TABLES} only_stg_prefix=${CLEANUP_ONLY_STG_PREFIX:-1} dry_run=${CLEANUP_DRY_RUN:-0}"
  DB_HOST="$DB_HOST" DB_PORT="$DB_PORT" DB_USER="$DB_USER" DB_PASSWORD="$DB_PASSWORD" \
  DB_NAME="$DB_NAME" STAGING_SCHEMA="$STAGING_SCHEMA" CLEANUP_STAGING_TABLES="$CLEANUP_STAGING_TABLES" \
  CLEANUP_ONLY_STG_PREFIX="${CLEANUP_ONLY_STG_PREFIX:-1}" CLEANUP_DRY_RUN="${CLEANUP_DRY_RUN:-0}" \
  bash "$PROJECT_DIR/scripts/cleanup_staging_tables.sh"
  title "DONE cleanup staging tables"
}

mkdir -p "$(dirname "$LOCK_FILE")"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  log "Another pipeline run is active. Exit without overlap."
  exit 0
fi

title "Pipeline start mode=${MODE} threads=${DBT_THREADS} timeout=${STAGE_TIMEOUT_SEC}s"
log "Project=${PROJECT_DIR} Profiles=${PROFILES_DIR}"

IFS='|' read -r RAW_SCHEMA STAGING_SCHEMA DIM_SCHEMA FACT_SCHEMA <<<"$(get_project_schemas)"
IFS='|' read -r DB_HOST DB_PORT DB_USER DB_PASSWORD DB_NAME DBT_PROFILE_NAME DBT_TARGET <<<"$(get_profile_conn)"
log "Resolved schemas: raw=${RAW_SCHEMA} staging=${STAGING_SCHEMA} dim=${DIM_SCHEMA} fact=${FACT_SCHEMA}"
log "Resolved db profile=${DBT_PROFILE_NAME} target=${DBT_TARGET} host=${DB_HOST} db=${DB_NAME}"

# Always provide core schema vars from dbt_project.yml so model-level `var(...)`
# in dbt_project config does not fallback to legacy defaults (test_*).
BASE_DBT_VARS_JSON="$(python3 - "$RAW_SCHEMA" "$STAGING_SCHEMA" "$DIM_SCHEMA" "$FACT_SCHEMA" <<'PY'
import json, sys
raw, stg, dim, fact = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
print(json.dumps({
    "raw_schema": raw,
    "staging_schema": stg,
    "dim_schema": dim,
    "fact_schema": fact,
    # legacy vars for backward compatibility in templates/macros
    "input_schema": stg,
    "output_schema": dim,
}, ensure_ascii=False))
PY
)"
if [[ -n "${DBT_VARS_JSON:-}" ]]; then
  DBT_VARS_JSON="$(merge_vars_json "$BASE_DBT_VARS_JSON" "$DBT_VARS_JSON")"
else
  DBT_VARS_JSON="$BASE_DBT_VARS_JSON"
fi
log "Resolved dbt vars baseline=${DBT_VARS_JSON}"

warn_case_conflicts "$STAGING_SCHEMA"

case "$MODE" in
  all)
    run_stage "staging" "$SELECT_STAGING"
    run_dim_stage
    run_stage "fact" "$SELECT_FACT"
    run_cleanup_staging
    ;;
  staging)
    run_stage "staging" "$SELECT_STAGING"
    ;;
  dim|dimension|dimensions)
    run_dim_stage
    ;;
  fact|facts)
    run_stage "fact" "$SELECT_FACT"
    ;;
  *)
    echo "Usage: $0 [all|staging|dim|fact]"
    exit 2
    ;;
esac

title "Pipeline finished successfully."
