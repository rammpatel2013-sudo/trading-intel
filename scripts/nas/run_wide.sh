#!/bin/bash
# run_wide.sh - created 2026-11-09. Orbs + Volume profile feed (scripts/cvxmap/wide_feed.py) on the NAS.
# Its OWN container, cvxmap-wide. run_cvxmap.sh and the production cvxmap-* containers are never touched.
# It only READS raw_YYYYMMDD.ndjson.gz (the collector's file) and writes wide_*.json + flow_orbs.html into
# scripts/cvxmap/data/, which the existing cvxmap-serve already serves:
#     http://192.168.1.211:8899/flow_orbs.html
# 2026-11-09: one block per pull (1 minute), looks for a new pull every 3 s and writes wide_live_<SYM>.json (newest
# minute only) for the cockpit's Orbs tab, plus vixmap_YYYYMMDD.json for the VIX tab's map (from the same raw file).
#
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh start            # live loop (DSM task Mon-Fri 09:26 ET); exits by itself 16:20
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh stop
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh status
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh days             # rebuild EVERY stored day that has a raw file
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh days 20261106    # rebuild named days
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh vixdays          # 2026-11-21 VIX map C4: replay
#        only the VIX pulls of every stored day before today, oldest first (volume by VIX level + zones), in the
#        background at low priority; progress in scripts/cvxmap/data/vixdays.log
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh vixall           # 2026-12-10 VIX map page:
#        replay the VIX pulls of EVERY stored day with the current vix_map / vix_zones (charm book, volume at price, graded
#        zones), oldest first, in the FOREGROUND (the caller backgrounds it); then today: rebuilt from its raw file when the
#        live window is over (after 16:20 / weekend), or the live feed is restarted so it re-reads the day with the new
#        code and the rebuilt history. Progress in scripts/cvxmap/data/vixdays.log
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh vixday 20261210  # 2026-12-10: rebuild
#        the VIX map of the given days only (foreground)
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_wide.sh swdays [N]       # 2026-12-04 switches: bank
#        the wing-speed history (scripts/cvxmap/switches.py --backfill N, default 20) from the last N stored raw days,
#        in the background at low priority; progress in scripts/cvxmap/data/swdays.log
REPO_DIR="/var/services/homes/drmithil/trading-intel"
DATA_DIR="${REPO_DIR}/scripts/cvxmap/data"
DOCKER="/usr/local/bin/docker"
IMAGE="trading-intel"
NAME="cvxmap-wide"
LOG="/var/services/homes/drmithil/ti_cvxmap_wide.log"
set -uo pipefail

case "${1:-}" in
  start)
    {
      echo "=== $(date '+%Y-%m-%d %H:%M:%S') wide feed START ==="
      "$DOCKER" rm -f "$NAME" >/dev/null 2>&1 || true
      "$DOCKER" run -d --rm --name "$NAME" \
          -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
          "$IMAGE" python scripts/cvxmap/wide_feed.py >/dev/null \
        && echo "  started $NAME -> http://192.168.1.211:8899/flow_orbs.html" \
        || echo "  FAILED to start $NAME"
    } 2>&1 | tee -a "$LOG"
    ;;
  stop)
    "$DOCKER" rm -f "$NAME" >/dev/null 2>&1 && echo "  stopped $NAME" || echo "  $NAME was not running"
    ;;
  status)
    "$DOCKER" ps --filter "name=${NAME}" --format '{{.Names}}  {{.Status}}' | sed 's/^/  /'
    "$DOCKER" logs --tail 5 "$NAME" 2>/dev/null | sed 's/^/  log: /'
    ls -la "$DATA_DIR"/wide_*.json "$DATA_DIR"/vixmap_*.json "$DATA_DIR"/flow_orbs.html 2>/dev/null | tail -10 | sed 's/^/  /'
    ;;
  days)
    shift
    if [ "$#" -eq 0 ]; then
      set -- $(ls "$DATA_DIR"/raw_2*.ndjson.gz 2>/dev/null | sed -E 's#.*/raw_([0-9]{8})\.ndjson\.gz#\1#')
    fi
    if [ "$#" -eq 0 ]; then echo "  no raw files in $DATA_DIR"; exit 1; fi
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') wide feed rebuild: $* ===" | tee -a "$LOG"
    "$DOCKER" run --rm --name "${NAME}-days" \
        -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
        "$IMAGE" python scripts/cvxmap/wide_feed.py --date "$@" 2>&1 | tee -a "$LOG"
    ;;
  vixdays)
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') VIX map C4 backfill (vix only, every stored day) ===" | tee -a "$LOG"
    "$DOCKER" rm -f "${NAME}-vix" >/dev/null 2>&1 || true
    "$DOCKER" run -d --rm --name "${NAME}-vix" \
        -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
        "$IMAGE" sh -c "nice -n 15 python scripts/cvxmap/wide_feed.py --date --vix-only --all-raw >> /app/scripts/cvxmap/data/vixdays.log 2>&1" >/dev/null \
      && echo "  started ${NAME}-vix (log: ${DATA_DIR}/vixdays.log)" | tee -a "$LOG" \
      || echo "  FAILED to start ${NAME}-vix" | tee -a "$LOG"
    ;;
  vixall)
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') VIX map page: replay every stored day (vix only) ===" | tee -a "$LOG"
    "$DOCKER" rm -f "${NAME}-vix" >/dev/null 2>&1 || true
    "$DOCKER" run --rm --name "${NAME}-vix" \
        -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
        "$IMAGE" sh -c "nice -n 15 python scripts/cvxmap/wide_feed.py --date --vix-only --all-raw >> /app/scripts/cvxmap/data/vixdays.log 2>&1"
    TODAY="$(date +%Y%m%d)"; HM="$(date +%H%M)"; DOW="$(date +%u)"
    if [ -f "${DATA_DIR}/raw_${TODAY}.ndjson.gz" ] && { [ "$DOW" -ge 6 ] || (( 10#$HM > 1620 )); }; then
      echo "  today ${TODAY}: live window over - rebuilding it" | tee -a "$LOG"
      # 2026-12-10: own container name - the first --rm container's removal is async, so reusing "${NAME}-vix" here
      # failed "name already in use" and today was never rebuilt. DONE line in vixdays.log either way.
      "$DOCKER" rm -f "${NAME}-vixtoday" >/dev/null 2>&1 || true
      "$DOCKER" run --rm --name "${NAME}-vixtoday" \
          -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
          "$IMAGE" sh -c "nice -n 15 python scripts/cvxmap/wide_feed.py --date --vix-only ${TODAY} >> /app/scripts/cvxmap/data/vixdays.log 2>&1" \
        && echo "vixall.today_done day=${TODAY}" >> "${DATA_DIR}/vixdays.log" \
        || echo "vixall.today_FAILED day=${TODAY}" >> "${DATA_DIR}/vixdays.log"
    elif [ "$DOW" -le 5 ] && (( 10#$HM >= 926 )); then
      echo "  today ${TODAY}: live window open - restarting the live feed with the new code" | tee -a "$LOG"
      bash "$0" start
    fi
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') VIX map page replay DONE ===" | tee -a "$LOG"
    ;;
  vixday)
    # 2026-12-10: rebuild the VIX map of the given past days only (YYYYMMDD ...), e.g. a day vixall missed
    shift
    for D in "$@"; do
      echo "=== $(date '+%Y-%m-%d %H:%M:%S') VIX map rebuild ${D} ===" | tee -a "$LOG"
      "$DOCKER" rm -f "${NAME}-vixday" >/dev/null 2>&1 || true
      "$DOCKER" run --rm --name "${NAME}-vixday" \
          -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
          "$IMAGE" sh -c "nice -n 15 python scripts/cvxmap/wide_feed.py --date --vix-only ${D} >> /app/scripts/cvxmap/data/vixdays.log 2>&1" \
        && echo "  rebuilt ${D}" | tee -a "$LOG" || echo "  FAILED ${D}" | tee -a "$LOG"
    done
    ;;
  swdays)
    N="${2:-20}"
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') switches wing history backfill (last ${N} raw days) ===" | tee -a "$LOG"
    "$DOCKER" rm -f "${NAME}-sw" >/dev/null 2>&1 || true
    "$DOCKER" run -d --rm --name "${NAME}-sw" \
        -v "${REPO_DIR}/scripts:/app/scripts" -e "PYTHONPATH=/app" \
        "$IMAGE" sh -c "nice -n 15 python scripts/cvxmap/switches.py --backfill ${N} >> /app/scripts/cvxmap/data/swdays.log 2>&1" >/dev/null \
      && echo "  started ${NAME}-sw (log: ${DATA_DIR}/swdays.log)" | tee -a "$LOG" \
      || echo "  FAILED to start ${NAME}-sw" | tee -a "$LOG"
    ;;
  *)
    echo "usage: run_wide.sh start | stop | status | days [YYYYMMDD ...] | vixdays | vixall | vixday YYYYMMDD ... | swdays [N]"
    exit 2
    ;;
esac
