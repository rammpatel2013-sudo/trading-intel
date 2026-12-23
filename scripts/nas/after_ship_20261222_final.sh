#!/usr/bin/env bash
# after_ship_20261222_final.sh - created 2026-12-22. All NAS steps of the merged 12/22 ship, in order (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261222_final.sh               all six parts
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261222_final.sh prices etfwalls   only these
# Runs by itself in the background and shows the log here: closing the window does not stop it. A part that fails does not
# stop the others. Log: ~/ti_after_final.log
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
L=$H/ti_after_final.log
P=/tmp/ti_after_final.pid
ALL="vol prices stages vixpoints stagecards etfwalls"
if [ "${1:-}" != "--inside" ]; then
    for p in "$@"; do case " $ALL " in *" $p "*) ;; *) echo "No part called $p. Parts: $ALL"; exit 2 ;; esac; done
    if [ $# = 0 ] && [ -n "$(find $L -mmin -720 2>/dev/null)" ] && grep -q "^=== RESULT: ALL GOOD" $L; then
        echo "Already finished, all good:"; grep -E "^#####|OK|RESULT" $L; exit 0      # the window was closed before the end
    fi
    if [ -f $P ] && kill -0 "$(cat $P)" 2>/dev/null; then echo "Already running, showing its log."
    else
        : > $L
        nohup setsid bash "$0" --inside ${@:-$ALL} >> $L 2>&1 </dev/null &
        echo $! > $P
        sleep 1
    fi
    pid=$(cat $P)
    tail -n +1 -f $L & t=$!
    while kill -0 "$pid" 2>/dev/null; do sleep 2; done
    sleep 1; kill $t 2>/dev/null
    grep -q "^=== RESULT: ALL GOOD" $L; exit $?
fi
shift
echo $$ > $P
echo "=== $(date '+%H:%M') merged 12/22 ship, about 90 minutes. You can close this window: it keeps running ==="
old="$(/usr/local/bin/docker ps --no-trunc --format '{{.RunningFor}} | {{.Command}}' | grep pos_packages)"
[ -n "$old" ] && echo "  [NOTE]   pos_packages is still running: $old"
failed=""
for p in "$@"; do
    echo; echo "##### $(date '+%H:%M') $p"
    bash $N/after_ship_20261222_$p.sh || failed="$failed $p"
done
echo
if [ -z "$failed" ]; then echo "=== RESULT: ALL GOOD $(date '+%H:%M') ==="
else echo "=== RESULT: these parts failed:$failed. Copy the [FAILED] lines to Claude ==="; fi
