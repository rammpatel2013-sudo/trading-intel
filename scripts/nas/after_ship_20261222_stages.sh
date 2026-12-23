#!/usr/bin/env bash
# after_ship_20261222_stages.sh - created 2026-12-22. NAS steps after ship_20261222_stages (user root, safe to run again).
# Rebuilds the charts page with stages (also pulls 4-hour bars of the stocks without options, ~10 min), then starts the
# 20-minute flip check in the background. Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
echo "Building the charts page with stages, 10 to 15 minutes"
bash $N/run_script.sh charts_feed
if tail -4 $H/ti_charts_feed.log | grep -q "charts_feed.done"; then echo "  [OK]     charts page with stages"
else echo "  [FAILED] charts page"; tail -15 $H/ti_charts_feed.log; echo "=== SOMETHING FAILED: copy this to Claude ==="; exit 1; fi
nohup sh -c "bash $N/run_script.sh stage_flip_check" >/dev/null 2>&1 </dev/null &
echo "  [STARTED] 20-minute flip check, about 10 minutes, runs by itself"
sleep 2
echo "=== ALL GOOD ==="
