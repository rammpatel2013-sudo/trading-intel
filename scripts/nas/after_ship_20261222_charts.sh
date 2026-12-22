#!/usr/bin/env bash
# after_ship_20261222_charts.sh - created 2026-12-22. NAS steps after ship_20261222_charts (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261222_charts.sh
# Builds the charts page, then in the background: the Schwab test at 09:45 ET (read only), and float / sales /
# short interest / old history for every stock (about an hour), then the page again. Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
if bash $N/run_script.sh charts_feed && tail -3 $H/ti_charts_feed.log | grep -q "charts_feed.done\|EXIT 0"; then
    echo "  [OK]     charts page: http://192.168.1.211:8899/charts.html"
else echo "  [FAILED] charts page"; tail -15 $H/ti_charts_feed.log; echo "=== SOMETHING FAILED: copy this to Claude ==="; exit 1; fi
nohup sh -c "bash $N/run_script.sh schwab_market_probe --wait" >/dev/null 2>&1 </dev/null &
nohup sh -c "bash $N/run_job.sh stock_facts; bash $N/run_script.sh charts_feed" >/dev/null 2>&1 </dev/null &
echo "  [STARTED] company size, float, sales growth, short interest, old prices: about an hour, runs by itself"
echo "  [STARTED] Schwab test for live scans: waits for 9:45 AM on a trading day, runs by itself"
sleep 2
echo "=== ALL GOOD ==="
