#!/usr/bin/env bash
# Bootstrap Dimfact from scratch on any Linux host.
# This script sets up Python venv, dependencies, frontend build, dbt deps,
# and optional systemd service. It DOES NOT create/modify CLI config files:
#   - ~/.dbt/profiles.yml
#   - dbt_project.yml
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="${SERVICE_NAME:-stagingdimfact}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
DBT_ADAPTER="${DBT_ADAPTER:-dbt-postgres}"   # or dbt-mysql
SETUP_SYSTEMD="${SETUP_SYSTEMD:-1}"          # 1=create/update service, 0=skip
RUN_DBT_DEBUG="${RUN_DBT_DEBUG:-0}"          # 1=run dbt debug at end

ts() { date '+%Y-%m-%d %H:%M:%S'; }
log() { echo "[$(ts)] $*"; }
line() { printf '%*s\n' 90 '' | tr ' ' '-'; }
title() { line; log "$*"; line; }
need_cmd() { command -v "$1" >/dev/null 2>&1 || { log "ERROR: missing command: $1"; exit 2; }; }

title "Dimfact bootstrap start"
log "Project root: $ROOT"
log "Python: ${PYTHON_BIN}"
log "dbt adapter: ${DBT_ADAPTER}"
log "Systemd setup: ${SETUP_SYSTEMD}"

need_cmd "$PYTHON_BIN"
need_cmd pip
need_cmd npm

cd "$ROOT"

title "Step 1/5: Create venv and install Python dependencies"
"$PYTHON_BIN" -m venv .venv
# shellcheck disable=SC1091
source "$ROOT/.venv/bin/activate"
python -m pip install --upgrade pip
pip install -r "$ROOT/scripts/requirements.txt" "$DBT_ADAPTER"

title "Step 2/5: Install frontend and build production UI"
npm --prefix "$ROOT/web" install
npm --prefix "$ROOT/web" run build

title "Step 3/5: Install dbt packages"
dbt deps --project-dir "$ROOT"

title "Step 4/5: Ensure local runtime folders"
mkdir -p "$ROOT/logs" "$ROOT/models/.runtime"

if [[ "$SETUP_SYSTEMD" == "1" ]]; then
  title "Step 5/5: Create/update systemd service"
  if ! command -v sudo >/dev/null 2>&1; then
    log "WARNING: sudo not found. Skip systemd setup."
  else
    SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
    RUN_USER="$(id -un)"

    sudo tee "$SERVICE_FILE" >/dev/null <<EOF
[Unit]
Description=DimFact Web
After=network.target

[Service]
User=${RUN_USER}
WorkingDirectory=${ROOT}
Environment="PATH=${ROOT}/.venv/bin:/usr/bin"
Environment="VIRTUAL_ENV=${ROOT}/.venv"
ExecStart=${ROOT}/.venv/bin/python ${ROOT}/scripts/dimfact_web.py
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

    sudo systemctl daemon-reload
    sudo systemctl enable "$SERVICE_NAME"
    sudo systemctl restart "$SERVICE_NAME"
    sudo systemctl status "$SERVICE_NAME" --no-pager || true
    log "Service ready: ${SERVICE_NAME}"
  fi
else
  title "Step 5/5: Skip systemd setup (SETUP_SYSTEMD=0)"
fi

if [[ "$RUN_DBT_DEBUG" == "1" ]]; then
  title "Optional check: dbt debug"
  if ! dbt debug --project-dir "$ROOT"; then
    log "WARNING: dbt debug failed. Check ~/.dbt/profiles.yml and dbt_project.yml vars."
  fi
fi

title "Bootstrap completed"
log "CLI config files are intentionally untouched:"
log "  - ~/.dbt/profiles.yml"
log "  - ${ROOT}/dbt_project.yml"
log "Next: configure CLI profiles manually, then run:"
log "  bash ${ROOT}/scripts/run_pipeline_cli.sh all"
