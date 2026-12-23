#!/bin/bash
# TEST cockpit on the NAS (created 2026-11-08). Separate from production: run_cvxmap.sh, the cvxmap-* production
# containers and port 8899 are never touched. One container, cvxmap-test, port 8898. It only READS the data files the
# production writers produce, and writes only under scripts/cvxmap/data/test/.
#
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_cvxmap_test.sh start    # start (stays up across reboots)
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_cvxmap_test.sh stop     # remove the test side completely
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_cvxmap_test.sh status
# 2026-12-01: start also ran cvxmap-spot (Fast spot v2). 2026-12-12: retired (Mithil 16:34 "i dont think we need that fast
#             spot anymore"); start runs cvxmap-price instead (scripts/cvxmap/price_feed.py, the D18 price owner: Schwab
#             quotes every 2 s 04:00-20:00 -> data/price.json + bars_1m source price_feed + price_source_age +
#             compass_daily px_*; 0 Convex calls). Started here, not in the locked run_cvxmap.sh, until it is proven.
# 2026-12-03: start also ran cvxmap-ladder (TEST LAD strike ladder feed). 2026-12-12: the ladder was removed from the test
#             page (Mithil 14:13 "ladder button useless"), so start no longer runs it; stop still removes it.
# 2026-12-12: start also runs cvxmap-odpre (od_near.py --pre-watch: the live chain 07:25-09:09 ET every trading day,
#             SPY / QQQ options trade 07:30-09:25 since 10/19; cvxmap-odnear takes over at 09:10).
# 2026-12-12: start also runs cvxmap-testbot (trading-intel image: playwright + headless Chromium): at 23:30 ET (CPU idle) it replays
#             the 15-minute live.json archive through the TEST PAGE ITSELF (replay_readouts.py --watch) so every candidate
#             is scored every day without anyone opening the page; first start back-fills every archived day (~10 min a
#             day). 0 vendor calls, writes only data/test/replay/. The goal board runs in cvxmap-test at 17:20 ET.
#
# Test page:        http://192.168.1.211:8898/cvx_cockpit_test.html
# Production page:  http://192.168.1.211:8899/cvx_cockpit.html   (unchanged)
REPO_DIR="/var/services/homes/drmithil/trading-intel"
DOCKER="/usr/local/bin/docker"
IMAGE="trading-intel"
NETWORK="trading-intel-net"
PORT=8898
NAME="cvxmap-test"
SPOT="cvxmap-spot"           # 2026-12-01 Fast spot v2 (retired 2026-12-12; only removed by start/stop now)
PRICE="cvxmap-price"         # 2026-12-12 D18 price owner (scripts/cvxmap/price_feed.py; idles Fri 17:00 -> Sun 18:00)
PG_CONTAINER="trading-intel-pg"
LADDER="cvxmap-ladder"       # 2026-12-03 TEST LAD (retired 2026-12-12; only removed by start/stop now)
PRE="cvxmap-odpre"           # 2026-12-12 pre-market live chain 07:25-09:09 ET (od_near.py --pre-watch)
BOT="cvxmap-testbot"         # 2026-12-12 background read-outs (replay_readouts.py --watch)
BOT_IMAGE="$IMAGE"           # the trading-intel image already carries playwright + Chromium (Dockerfile step 7)
ENV_FILE="${REPO_DIR}/.env"
DB_URL="$(grep -oP '(?<=^NAS_DATABASE_URL=).*' "$ENV_FILE" 2>/dev/null | tr -d '"'"'" || true)"   # same rule as run_cvxmap.sh
DB_URL="${DB_URL:-postgresql+psycopg://intel:intel@trading-intel-pg:5432/trading_intel}"
LOG="/var/services/homes/drmithil/ti_cvxmap_test.log"
set -uo pipefail
case "${1:-}" in
  start)
    {
      echo "=== $(date '+%Y-%m-%d %H:%M:%S') cvxmap TEST start ==="
      "$DOCKER" network create "$NETWORK" 2>/dev/null || true
      "$DOCKER" rm -f "$NAME" >/dev/null 2>&1 || true
      "$DOCKER" run -d --restart unless-stopped --name "$NAME" --network "$NETWORK" \
          -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" -p "${PORT}:${PORT}" \
          "$IMAGE" python scripts/cvxmap/test_cockpit/serve_cvx_test.py "$PORT" >/dev/null \
        && echo "  started $NAME  ->  http://192.168.1.211:${PORT}/cvx_cockpit_test.html" \
        || echo "  FAILED to start $NAME"
      "$DOCKER" rm -f "$SPOT" >/dev/null 2>&1 || true   # 2026-12-12 Fast spot retired
      "$DOCKER" network connect "$NETWORK" "$PG_CONTAINER" 2>/dev/null || true
      "$DOCKER" rm -f "$PRICE" >/dev/null 2>&1 || true
      "$DOCKER" run -d --restart unless-stopped --name "$PRICE" --network "$NETWORK" -e "TZ=America/New_York" \
          -v "${ENV_FILE}:/app/.env" -v "${REPO_DIR}/scripts:/app/scripts" -v "${REPO_DIR}/secrets:/app/secrets" \
          -v "${REPO_DIR}/reports:/app/reports" \
          -e "PYTHONPATH=/app" -e "DASH_DIR=/app/scripts/cvxmap/data" -e "DATABASE_URL=${DB_URL}" \
          "$IMAGE" python scripts/cvxmap/price_feed.py >/dev/null \
        && echo "  started $PRICE (D18 prices -> scripts/cvxmap/data/price.json + bars_1m / price_source_age / compass_daily)" \
        || echo "  FAILED to start $PRICE"
      "$DOCKER" rm -f "$LADDER" >/dev/null 2>&1 || true   # 2026-12-12 ladder retired
      "$DOCKER" rm -f "$PRE" >/dev/null 2>&1 || true
      "$DOCKER" run -d --restart unless-stopped --name "$PRE" --network "$NETWORK" \
          -v "${ENV_FILE}:/app/.env:ro" -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
          -e "DASH_DIR=/app/scripts/cvxmap/data" -e "DATABASE_URL=${DB_URL}" \
          "$IMAGE" python scripts/cvxmap/od_near.py --pre-watch >/dev/null \
        && echo "  started $PRE (pre-market chain 07:25-09:09 ET -> od_chain_snap + data/od_near/)" \
        || echo "  FAILED to start $PRE"
      "$DOCKER" rm -f "$BOT" >/dev/null 2>&1 || true
      "$DOCKER" run -d --restart unless-stopped --name "$BOT" --network "$NETWORK" --shm-size=512m \
          -v "${ENV_FILE}:/app/.env:ro" -v "${REPO_DIR}/scripts:/app/scripts" -v "${REPO_DIR}/reports:/app/reports" \
          -w /app -e "TZ=America/New_York" -e "PYTHONPATH=/app" -e "DATABASE_URL=${DB_URL}" \
          -e "TEST_PAGE_URL=http://${NAME}:${PORT}/cvx_cockpit_test.html" \
          "$BOT_IMAGE" python scripts/cvxmap/test_cockpit/replay_readouts.py --watch >/dev/null \
        && echo "  started $BOT (23:30 ET: replays -> data/test/replay/, then the goal board + Telegram)" \
        || echo "  FAILED to start $BOT"
    } 2>&1 | tee -a "$LOG"
    ;;
  stop)
    { echo "=== $(date '+%Y-%m-%d %H:%M:%S') cvxmap TEST stop ==="; "$DOCKER" rm -f "$NAME" >/dev/null 2>&1 && echo "  removed $NAME" || echo "  $NAME not running"; "$DOCKER" rm -f "$SPOT" >/dev/null 2>&1 && echo "  removed $SPOT"; "$DOCKER" rm -f "$PRICE" >/dev/null 2>&1 && echo "  removed $PRICE"; "$DOCKER" rm -f "$LADDER" >/dev/null 2>&1 && echo "  removed $LADDER"; "$DOCKER" rm -f "$BOT" >/dev/null 2>&1 && echo "  removed $BOT"; "$DOCKER" rm -f "$PRE" >/dev/null 2>&1 && echo "  removed $PRE"; } 2>&1 | tee -a "$LOG"
    ;;
  probe)   # 2026-12-12 one-time pre-market option check: waits for the next trading day 07:45 ET, 1 pull per feed, exits
    "$DOCKER" rm -f ti-premarket-probe >/dev/null 2>&1 || true
    "$DOCKER" run -d --rm --name ti-premarket-probe --network "$NETWORK" \
        -v "${ENV_FILE}:/app/.env:ro" -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
        -e "DASH_DIR=/app/scripts/cvxmap/data" -e "DATABASE_URL=${DB_URL}" \
        "$IMAGE" python scripts/cvxmap/premarket_probe.py --at 07:45 >/dev/null \
      && echo "  ti-premarket-probe waiting for the next trading day 07:45 ET (result: Telegram + scripts/cvxmap/data/premarket_probe_*.json)" \
      || echo "  FAILED to start ti-premarket-probe"
    ;;
  status)
    "$DOCKER" ps -a --filter "name=cvxmap-test" --filter "name=$SPOT" --filter "name=$PRICE" --filter "name=$LADDER" --filter "name=$BOT" --filter "name=$PRE" --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
    ls -la "${REPO_DIR}/scripts/cvxmap/data/test/" 2>/dev/null | tail -8
    ;;
  *) echo "usage: run_cvxmap_test.sh start|stop|status|probe" >&2; exit 2 ;;
esac
