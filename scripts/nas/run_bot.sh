#!/bin/bash
# run_bot.sh - created 2026-12-20. The Discord stock-card bot (scripts/discord_bot.py) as one long-running container.
# Type a ticker in the Discord "stocks" channel (or $NOW anywhere) -> the Stock page "Today and tomorrow" pictures.
# Not part of run_cvxmap.sh (locked file, and its 17:05 "stop" must not take the bot down).
# The container restarts itself after a crash or a NAS reboot (--restart unless-stopped).
#
# Usage (user root):
#     bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_bot.sh up        # start if not running
#     bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_bot.sh restart   # pick up a code / .env change
#     bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_bot.sh stop
#     bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_bot.sh status    # last log lines
HOME_DIR="/var/services/homes/drmithil"
REPO_DIR="$HOME_DIR/trading-intel"
ENV_FILE="$REPO_DIR/.env"
IMAGE="trading-intel"
NETWORK="trading-intel-net"
PG_CONTAINER="trading-intel-pg"
DOCKER="/usr/local/bin/docker"
NAME="ti-bot"
DB_URL="$(grep -oP '(?<=^NAS_DATABASE_URL=).*' "$ENV_FILE" 2>/dev/null | tr -d '"'"'" || true)"
DB_URL="${DB_URL:-postgresql+psycopg://intel:intel@trading-intel-pg:5432/trading_intel}"
set -uo pipefail
LOG="$HOME_DIR/ti_bot.log"

start() {
    "$DOCKER" network create "$NETWORK" 2>/dev/null || true
    "$DOCKER" network connect "$NETWORK" "$PG_CONTAINER" 2>/dev/null || true
    "$DOCKER" rm -f "$NAME" >/dev/null 2>&1 || true
    "$DOCKER" run -d --restart unless-stopped --name "$NAME" --network "$NETWORK" \
        -v "${ENV_FILE}:/app/.env" \
        -v "${REPO_DIR}/secrets:/app/secrets" \
        -v "${REPO_DIR}/scripts:/app/scripts" \
        -v "${REPO_DIR}/reports:/app/reports" \
        -e "PYTHONPATH=/app" -e "PYTHONUNBUFFERED=1" \
        -e "DATABASE_URL=${DB_URL}" \
        -e "STOCK_PAGE_BASE=http://cvxmap-serve:8899" \
        "$IMAGE" sh -c "python scripts/discord_bot.py" >/dev/null && echo "  started $NAME"
}

case "${1:-up}" in
  up)
    if "$DOCKER" ps -q -f name="^${NAME}\$" | grep -q .; then echo "  $NAME already running"; else start; fi ;;
  restart) start ;;
  stop) "$DOCKER" rm -f "$NAME" >/dev/null 2>&1 && echo "  stopped $NAME" || echo "  $NAME not running" ;;
  status) "$DOCKER" ps -f name="^${NAME}\$" --format '{{.Names}} {{.Status}}'; "$DOCKER" logs --tail 15 "$NAME" 2>&1 ;;
  *) echo "usage: run_bot.sh up|restart|stop|status" >&2; exit 2 ;;
esac 2>&1 | tee -a "$LOG"
