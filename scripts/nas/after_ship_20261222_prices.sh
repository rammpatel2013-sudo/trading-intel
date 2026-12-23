#!/usr/bin/env bash
# after_ship_20261222_prices.sh - created 2026-12-22. NAS steps after the prices part (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261222_prices.sh
# One close: restarts the price owner on the new image, fills the missing index closes. Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
bad=0
step() {
    local what="$1" log="$2"; shift 2
    if "$@" >/tmp/ti_after_prices.out 2>&1; then echo "  [OK]     $what"
    else echo "  [FAILED] $what"; tail -5 /tmp/ti_after_prices.out; tail -8 "$log" 2>/dev/null; bad=1; fi
}
echo "=== One close: about 10 minutes ==="
step "price owner restart (with the test cockpit)" $H/ti_cvxmap_test.log bash $N/run_cvxmap_test.sh start
step "daily prices, every watchlist name"          $H/ti_quotes_daily.log bash $N/run_job.sh quotes_daily
step "index closes: no gaps in the last 10 days"   $H/ti_index_close.log bash $N/run_job.sh index_close --heal 10
grep -hE "^(index_close|SPX|NDX|IXIC|NYA|VIX) " $H/ti_index_close.log 2>/dev/null | tail -6
grep -h "symbol_failed\|write_failed" $H/ti_quotes_daily.log 2>/dev/null | tail -5
if [ $bad = 0 ]; then echo "=== ALL GOOD ==="; else echo "=== SOMETHING FAILED: copy this to Claude ==="; exit 1; fi
