#!/bin/bash
# Schwab phone-login server on the NAS (2026-12-02, ADR-010).
#
# One long-lived container, restarted by Docker after a reboot (no DSM task needed):
#
#     sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_schwab.sh start
#     sudo bash .../run_schwab.sh stop | status | logs
#
# Listens on 127.0.0.1:8182 on the NAS only (not the LAN). Tailscale serve publishes it to the
# tailnet at https://cockpit.tailbb1c89.ts.net/schwab (one-time, see docs/SETUP_schwab_phone_login.md).
# scripts/ is bind-mounted, so a change to scripts/schwab_login_server.py ships with a tarball pull
# + `run_schwab.sh start`; trading_intel/clients/schwab_auth.py needs the image rebuild (deploy.sh).
#
# The token file lives in secrets/ (bind-mounted, gitignored, kept by tarball pulls):
#     .env  SCHWAB_TOKEN_PATH=secrets/schwab_token.json
#
HOME_DIR="/var/services/homes/drmithil"
REPO_DIR="$HOME_DIR/trading-intel"
ENV_FILE="$REPO_DIR/.env"
IMAGE="trading-intel"
DOCKER="/usr/local/bin/docker"
NAME="schwab-login"
PORT=8182

set -uo pipefail
LOG="$HOME_DIR/ti_schwab_login.log"

case "${1:-}" in
  start)
    {
      echo "=== $(date '+%Y-%m-%d %H:%M:%S') schwab-login START ==="
      "$DOCKER" rm -f "$NAME" >/dev/null 2>&1 || true
      "$DOCKER" run -d --name "$NAME" --restart unless-stopped \
          -p "127.0.0.1:${PORT}:${PORT}" \
          -v "${ENV_FILE}:/app/.env" \
          -v "${REPO_DIR}/scripts:/app/scripts" \
          -v "${REPO_DIR}/secrets:/app/secrets" \
          -e "PYTHONPATH=/app" \
          "$IMAGE" sh -c "python scripts/schwab_login_server.py --port ${PORT}" \
        && echo "  started $NAME on 127.0.0.1:${PORT}"
    } 2>&1 | tee -a "$LOG"
    ;;
  stop)
    "$DOCKER" rm -f "$NAME" && echo "stopped $NAME" | tee -a "$LOG"
    ;;
  status)
    "$DOCKER" ps --filter "name=^${NAME}$" --format '{{.Names}}  {{.Status}}'
    curl -s "http://127.0.0.1:${PORT}/schwab/healthz" && echo "  (healthz)"
    ;;
  logs)
    "$DOCKER" logs --tail 50 "$NAME"
    ;;
  *)
    echo "usage: run_schwab.sh start|stop|status|logs" >&2
    exit 2
    ;;
esac
