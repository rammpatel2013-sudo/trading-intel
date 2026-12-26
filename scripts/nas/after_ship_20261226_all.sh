#!/usr/bin/env bash
# after_ship_20261226_all.sh - created 2026-12-26. NAS steps of ship_20261226_all, about 20 minutes. Safe to run again:
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261226_all.sh
# Runs in the background and shows the log here: closing the window does not stop it. Log: ~/ti_after_all1226.log
# Sends: the first Turn watch card (Discord "signal") and one Jaguar brief (Telegram). Turns off the five posts Turn watch
# replaces, only when Turn watch worked (undo: run_job.sh "posts <name> --on").
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
D=/usr/local/bin/docker
L=$H/ti_after_all1226.log
P=/tmp/ti_after_all1226.pid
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
O=/tmp/ti_after_all1226.out
step() {   # step "<what>" <log name> <command...>
    local what="$1" log="$H/ti_$2.log"; shift 2
    if "$@" >$O 2>&1; then echo "  [OK]     $(date '+%H:%M') $what"; return 0
    else echo "  [FAILED] $(date '+%H:%M') $what"; tail -5 $O; tail -8 "$log" 2>/dev/null | cut -c1-900; bad=1; return 1; fi
}
echo "=== $(date '+%H:%M') NAS steps, about 20 minutes. You can close this window: it keeps running ==="
for c in cvxmap-serve cvxmap-test; do            # the cockpit pages; a stopped one is left stopped
    if $D ps --format '{{.Names}}' | grep -qx $c; then step "restart $c" none $D restart $c; else echo "  [--]     $c is not running, nothing to restart"; fi
done
echo "--- 1. what the 12/24 ship left open"
step "12/24 skew, IV and swing tables filled up from the owner, and checked" house_vol bash $N/run_job.sh house_vol --follow 2026-12-24
echo "--- 2. Turn watch"
step "Auction page (the stream copies it only when it starts at 08:00)" none cp $N/../cvxmap/auction_live_page.html $N/../cvxmap/data/auction_live.html
step "VIX closes: empty days filled, quotes set to the official close" vix_snapshot bash $N/run_job.sh vix_snapshot --as-of 2026-12-24
step "Yahoo backup answers from the NAS" none $D run --rm trading-intel python -c "import httpx; from trading_intel.clients import yahoo_index as y; r = httpx.get(y.URL.format(name='VIX'), headers=y.HEADERS, timeout=20, follow_redirects=True); r.raise_for_status(); print(r.json()['chart']['result'][0]['meta']['regularMarketPrice'])"
step "spike-fade rows since 11/20 (nothing sent)" vol_fade bash $N/run_job.sh vol_fade --backfill 30
step "bottom watch for 12/23 (nothing sent)" bottom_watch bash $N/run_job.sh bottom_watch --date 2026-12-23 --no-discord --force
step "the new post is on the list" posts bash $N/run_job.sh posts --sync
if step "Turn watch: first read, card to Discord" turn_watch bash $N/run_job.sh turn_watch; then
    grep -h "^turn_watch" $H/ti_turn_watch.log | tail -1
    for p in bottom_watch vol_fade lowry breadth_thrust breadth_washout; do step "old post off: $p" posts bash $N/run_job.sh "posts $p --off"; done
fi
step "Safety page" safety_page bash $N/run_script.sh safety_page
if [ "$(date +%u)" -lt 6 ]; then step "Auction read with value shift and Big-day hold (nothing sent)" auction_read bash $N/run_job.sh auction_read --no-telegram
else echo "  [--]     Auction read: weekend, Monday's 08:10 run shows the value shift line"; fi
echo "--- 3. Jaguar"
step "Jaguar tab, last 30 days" jaguar_tab bash $N/run_job.sh jaguar_tab
step "Jaguar brief to Telegram" jaguar_brief bash $N/run_job.sh jaguar_brief
echo "--- 4. Citrini"
step "Citrini tab, first build" citrini_tab bash $N/run_job.sh citrini_tab
C=$(grep -h "^{'" $H/ti_citrini_tab.log | tail -1); echo "$C" | cut -c1-600
case "$C" in *bars_error*) echo "  [FAILED] Citrini: the vendor gave no prices"; bad=1 ;; esac
if [ $bad = 0 ]; then echo "=== RESULT: ALL GOOD $(date '+%H:%M') ==="; else echo "=== RESULT: SOMETHING FAILED, copy this to Claude ==="; fi
