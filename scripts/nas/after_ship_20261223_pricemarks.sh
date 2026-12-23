#!/usr/bin/env bash
# after_ship_20261223_pricemarks.sh - created 2026-12-23. NAS steps after the image is rebuilt (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261223_pricemarks.sh
# Runs in the background and shows the log here: closing the window does not stop it. Log: ~/ti_after_pricemarks.log. Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
D=/usr/local/bin/docker
L=$H/ti_after_pricemarks.log
P=/tmp/ti_after_pricemarks.pid
if [ "${1:-}" != "--inside" ]; then
    if [ -f $P ] && kill -0 "$(cat $P)" 2>/dev/null; then echo "Already running, showing its log."
    else
        : > $L
        nohup setsid bash "$0" --inside >> $L 2>&1 </dev/null &
        echo $! > $P
        sleep 1
    fi
    pid=$(cat $P)
    tail -n +1 -f $L & t=$!
    while kill -0 "$pid" 2>/dev/null; do sleep 2; done
    sleep 1; kill $t 2>/dev/null
    grep -q "^=== RESULT: ALL GOOD" $L; exit $?
fi
echo $$ > $P
bad=0
step() {   # step "<what>" <log name> <command...>
    local what="$1" log="$H/ti_$2.log"; shift 2
    if "$@" >/tmp/ti_after_pricemarks.out 2>&1; then echo "  [OK]     $(date '+%H:%M') $what"
    else echo "  [FAILED] $(date '+%H:%M') $what"; tail -5 /tmp/ti_after_pricemarks.out; tail -6 "$log" 2>/dev/null; bad=1; fi
}
echo "=== $(date '+%H:%M') prices. You can close this window: it keeps running ==="
step "price feed restarted on the new code"           cvxmap_test     bash $N/run_cvxmap_test.sh start
if $D ps -q -f name='^cvxmap-es$' | grep -q .; then       # only when it is running now (08:00-17:00); it refills today's bars
    $D rm -f cvxmap-es >/dev/null 2>&1
    step "ES and ETF stream restarted on the new code"  cvxmap          bash $N/run_cvxmap.sh esup
    sleep 45
fi
step "SPY, QQQ, IWM, DIA minutes and auction repaired" foundation_heal bash $N/run_job.sh foundation_heal --stream 14
grep -h "foundation_heal.stream" $H/ti_foundation_heal.log | tail -1
step "splits since 2023 carried back (copy kept)"     price_marks     bash $N/run_job.sh price_marks --steps splits --check-splits-since 2023-01-01
grep -h "^price_marks splits" $H/ti_price_marks.log | tail -1 | cut -c1-900
step "all-time highs and lows, every stock"           price_marks     bash $N/run_job.sh price_marks --steps records
grep -h "^price_marks records" $H/ti_price_marks.log | tail -1 | cut -c1-600
echo "  pre-market and after-hours of the last 5 days, about 40 minutes"
if bash $N/run_job.sh price_marks --steps ext >/dev/null 2>&1; then echo "  [OK]     $(date '+%H:%M') pre-market and after-hours"
else echo "  [LATER]  $(date '+%H:%M') pre-market and after-hours: CVForge did not answer. Tonight's 20:10 run fills these days by itself."; fi
grep -h "^price_marks ext" $H/ti_price_marks.log | tail -1 | cut -c1-400
step "check"                                          price_marks     bash $N/run_job.sh price_marks --check
grep -h "price_marks.check" $H/ti_price_marks.log | tail -1
if [ $bad = 0 ]; then echo "=== RESULT: ALL GOOD $(date '+%H:%M') ==="; else echo "=== RESULT: SOMETHING FAILED, copy this to Claude ==="; fi
