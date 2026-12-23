#!/usr/bin/env bash
# after_ship_20261222_etfwalls.sh - created 2026-12-22. NAS steps after the image is rebuilt (user root, safe to run again).
# 1 the 7 new ETFs join the watchlist (first option books the next evening)  2 post list  3 the read as it
# stands (QQQ, DIA, IWM; no new names yet)  4 did it say anything about the next 5 / 10 sessions? Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
bad=0
run() {   # run "<what>" <log name> <command...>
    local what="$1" log="$2"; shift 2
    if "$@" >/tmp/ti_etfwalls.out 2>&1; then echo "  [OK]     $what"; else echo "  [FAILED] $what: copy this to Claude"; tail -5 /tmp/ti_etfwalls.out "$H/ti_$log.log"; bad=1; fi
}
for s in MTUM MDY EEM RSP EFA MGK IVE; do run "watchlist: $s" add_watchlist bash $N/run_script.sh add_watchlist $s --rationale ETF-walls; done
run "post list" posts bash $N/run_job.sh posts --sync
run "the read today" wall_strength bash $N/run_job.sh wall_strength
grep -E "score|news" $H/ti_wall_strength.log | tail -11
echo "Look-back on about 25 ETFs, 5 to 10 minutes"
run "look-back" wall_strength bash $N/run_job.sh wall_strength --test
grep -E "Against SPY|beat" $H/ti_wall_strength.log | tail -8
[ $bad = 0 ] && echo "=== ALL GOOD: copy the look-back lines to Claude ===" || exit 1
