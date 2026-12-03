#!/bin/sh
# stage_scan_backfill_20261202.sh (created 2026-12-02) - one-shot after ship_20261202_stages.bat:
#  1. 3-year daily-bar history for every NYSE + Nasdaq stock (exchange_breadth --since 2023-01-01: bars only,
#     insert-only, ~5,300 CVForge calls, ~10-15 min)
#  2. first stage_scan run (profiles from the screener, scores, groups, stages.html / stages.json)
# The bat starts it in the background. Log: ~/ti_stage_scan_backfill.log (last line: === DONE ... failed: none ===).
# Delete after it ran.
N=/var/services/homes/drmithil/trading-intel/scripts/nas
H=/var/services/homes/drmithil
FAILS=""
echo "=== stage scan backfill start $(date) ==="
run() { echo "--- $* ($(date +%H:%M:%S))"; "$@" || { echo "[FAIL] $*"; FAILS="$FAILS | $*"; }; }
run bash $N/run_job.sh exchange_breadth --since 2023-01-01
tail -n 3 $H/ti_exchange_breadth.log || true
run bash $N/run_job.sh stage_scan
tail -n 3 $H/ti_stage_scan.log || true
echo "=== DONE $(date) failed: ${FAILS:-none} ==="
