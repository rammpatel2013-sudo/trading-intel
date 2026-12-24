#!/usr/bin/env bash
# after_ship_20261224_all.sh - created 2026-12-24. NAS steps after the image is rebuilt (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261224_all.sh
# Runs in the background and shows the log here: closing the window does not stop it. Log: ~/ti_after_all1224.log. Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
D=/usr/local/bin/docker
L=$H/ti_after_all1224.log
P=/tmp/ti_after_all1224.pid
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
    if "$@" >/tmp/ti_after_all1224.out 2>&1; then echo "  [OK]     $(date '+%H:%M') $what"
    else echo "  [FAILED] $(date '+%H:%M') $what"; tail -5 /tmp/ti_after_all1224.out; tail -6 "$log" 2>/dev/null; bad=1; fi
}
echo "=== $(date '+%H:%M') NAS steps, about 1 to 2 hours. You can close this window: it keeps running ==="
for c in cvxmap-serve cvxmap-test; do            # the cockpit pages; a stopped one is left stopped
    if $D ps --format '{{.Names}}' | grep -qx $c; then step "restart $c" none $D restart $c; else echo "  [--]     $c is not running, nothing to restart"; fi
done
step "tape reader on the new code (NDX from 1k dollars)" tas_daemon sh -c "$D rm -f ti-tas-daemon >/dev/null 2>&1; bash $N/run_tas_daemon.sh"
step "index closes, last 5 days" index_close bash $N/run_job.sh index_close --heal 5
step "stock walls and open interest from the full chain, since 11/24" wall_levels bash $N/run_job.sh wall_levels --history
grep -h "^wall_levels.history" $H/ti_wall_levels.log | tail -3 | cut -c1-600
step "broken skews out, tables refreshed from the owner, check" house_vol bash $N/run_job.sh house_vol --repair 35
grep -h "^house_vol.done" $H/ti_house_vol.log | tail -1 | cut -c1-900
if [ $bad = 0 ]; then echo "=== RESULT: ALL GOOD $(date '+%H:%M') ==="; else echo "=== RESULT: SOMETHING FAILED, copy this to Claude ==="; fi
