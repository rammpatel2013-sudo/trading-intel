#!/bin/bash
# dsm_sync.sh - created 2026-12-20. Copies the Synology Task Scheduler list into the dsm_tasks table.
# The scheduler is the truth for what runs when; the table is a read-only copy (list page :8899/posts.html, Claude).
# Runs at the end of backup_db.sh (03:15 daily) - no task of its own. By hand (root):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/dsm_sync.sh
HOME_DIR="/var/services/homes/drmithil"
REPO_DIR="$HOME_DIR/trading-intel"
ENV_FILE="$REPO_DIR/.env"
DOCKER="/usr/local/bin/docker"
DB_URL="$(grep -oP '(?<=^NAS_DATABASE_URL=).*' "$ENV_FILE" 2>/dev/null | tr -d '"'"'" || true)"
DB_URL="${DB_URL:-postgresql+psycopg://intel:intel@trading-intel-pg:5432/trading_intel}"
set -uo pipefail
LOG="$HOME_DIR/ti_dsm_tasks.log"
{
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') start dsm_tasks ==="
    /usr/syno/bin/synoschedtask --get | "$DOCKER" run -i --rm --network trading-intel-net \
        -v "${ENV_FILE}:/app/.env" -v "${REPO_DIR}/scripts:/app/scripts" -v "${REPO_DIR}/reports:/app/reports" \
        -e "DATABASE_URL=${DB_URL}" trading-intel python -m trading_intel.scheduler.track dsm_tasks
    rc=$?
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') dsm_tasks EXIT ${rc} ==="
} >> "$LOG" 2>&1
exit "${rc:-1}"
