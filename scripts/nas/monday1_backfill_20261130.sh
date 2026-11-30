#!/bin/sh
# monday1_backfill_20261130.sh (created 2026-11-30) - heavy back-fills from ship_20261122_monday1.bat [2/3],
# moved out of market hours so they do not compete with the live minute collector on the 2-core NAS.
# The bat starts it in the background: sh monday1_backfill_20261130.sh <start epoch seconds> (19:30 ET).
# Log: ~/ti_monday1_backfill.log  (last line: === DONE ... failed: none ===). One-shot; delete after it ran.
AT="${1:-0}"
N=/var/services/homes/drmithil/trading-intel/scripts/nas
FAILS=""
echo "=== monday1 backfill queued $(date) - starts at epoch $AT ==="
while [ "$(date +%s)" -lt "$AT" ]; do sleep 60; done
echo "=== start $(date) ==="
run() { echo "--- $* ($(date +%H:%M:%S))"; "$@" || { echo "[FAIL] $*"; FAILS="$FAILS | $*"; }; }
run bash $N/run_script.sh seed_norseman_lines
run bash $N/run_script.sh norseman_report
run bash $N/run_job.sh stage_breadth --all
run bash $N/run_job.sh cboe_putcall --backfill 400
run bash $N/run_job.sh exchange_breadth --backfill 260
tail -n 2 /var/services/homes/drmithil/ti_exchange_breadth.log || true
run bash $N/run_job.sh overnight_bars --backfill 260
run bash $N/run_script.sh backfill_quotes --symbol TSX --period 3y
run bash $N/run_script.sh safe_buy_report
run bash $N/run_job.sh skew_tilt --all
tail -n 3 /var/services/homes/drmithil/ti_skew_tilt.log || true
run bash $N/run_script.sh backfill_quotes --symbol SPX --period max
run bash $N/run_script.sh backfill_quotes --symbol NDX --period max
run bash $N/run_job.sh stage_breadth
run bash $N/run_script.sh mcelligott_tests
run bash $N/run_job.sh pos_packages --backfill
run bash $N/run_job.sh pos_book --days 15 --no-telegram
run bash $N/run_job.sh theme_baskets --force
tail -n 2 /var/services/homes/drmithil/ti_theme_baskets.log || true
run bash $N/run_script.sh rare_flow_page
run bash $N/run_script.sh risk_page
echo "=== DONE $(date) failed:${FAILS:- none} ==="
