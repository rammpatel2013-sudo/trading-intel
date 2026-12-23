#!/usr/bin/env bash
# after_ship_20261223_foundation.sh - created 2026-12-23. NAS steps after the image is rebuilt (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261223_foundation.sh
# Runs in the background and shows the log here: closing the window does not stop it. Log: ~/ti_after_foundation.log. Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
L=$H/ti_after_foundation.log
P=/tmp/ti_after_foundation.pid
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
    if "$@" >/tmp/ti_after_foundation.out 2>&1; then echo "  [OK]     $(date '+%H:%M') $what"
    else echo "  [FAILED] $(date '+%H:%M') $what"; tail -5 /tmp/ti_after_foundation.out; tail -12 "$log" 2>/dev/null; bad=1; fi
}
echo "=== $(date '+%H:%M') database repair. You can close this window: it keeps running ==="
# left over from the 12/22 ship: the skew table of 12/22 (CRDO and LEN were missing from tickers; the job adds them itself now)
step "12/22 skew and vol tables"                     house_vol       bash $N/run_job.sh house_vol --day 2026-12-22 --late
step "weekend price rows out (copy kept)"            foundation_heal bash $N/run_job.sh foundation_heal --bars
grep -h "foundation_heal.bars" $H/ti_foundation_heal.log | tail -1
step "stages since Nov 27"                           stage_breadth   bash $N/run_job.sh stage_breadth --redo 25
step "market gate since Nov 27, candidate list"      foundation_heal bash $N/run_job.sh foundation_heal --gate 20
step "closing gamma without expired contracts"       foundation_heal bash $N/run_job.sh foundation_heal --gamma 35
step "desk brief gamma from the same rows"           desk_brief      bash $N/run_job.sh desk_brief --rebuild-gamma 2026-11-23
step "check"                                         foundation_heal bash $N/run_job.sh foundation_heal --check
grep -hE "foundation_heal\.(gate|check)" $H/ti_foundation_heal.log | tail -2
if [ $bad = 0 ]; then echo "=== RESULT: ALL GOOD $(date '+%H:%M') ==="; else echo "=== RESULT: SOMETHING FAILED, copy this to Claude ==="; fi
