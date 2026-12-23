#!/usr/bin/env bash
# after_ship_20261222_vol.sh - created 2026-12-22. NAS steps after ship_20261222_vol (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261222_vol.sh
# One owner for IV and skew: fills the past sessions, re-makes the 12/22 numbers, checks the sources. Posts nothing.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
O=/tmp/ti_after_vol.out
bad=0
step() {
    local what="$1"; shift
    if "$@" >$O 2>&1 && ! grep -q "FAILED\|failed:" $O; then echo "  [OK]     $what"
    else echo "  [FAILED] $what"; tail -5 $O; ls -t $H/ti_*.log | head -1 | xargs tail -6; bad=1; fi
}
echo "=== IV and skew, one owner: about 30 to 45 minutes ==="
step "SPY and QQQ closing books, past sessions"        bash $N/run_job.sh oi_chain_eod --rebook 2026-12-07
step "SPX, SPY, QQQ and big seven IV + skew, 31 days"  bash $N/run_job.sh house_vol --backfill 47
step "stock skew of the last 2 days, gap taken out"      bash $N/run_job.sh house_vol --bank-backfill 2
step "12/22 again: every stock, then the vol tables"   bash $N/run_job.sh house_vol --day 2026-12-22 --late
step "12/22 name rows (ranks)"                         bash $N/run_job.sh compass --day 2026-12-22 --steps build
step "option volume, walls and 30-day IV per name"     bash $N/run_job.sh oi_chain_daily --since=2026-12-07
step "walls table"                                     bash $N/run_job.sh wall_levels
step "do our sources agree?"                           bash $N/run_job.sh source_check
echo; grep -hE "^(ok|off|not checked) " $H/ti_source_check.log 2>/dev/null | tail -7
nohup sh -c "bash $N/run_job.sh house_vol --bank-backfill 30" >/dev/null 2>&1 </dev/null &
echo "  [STARTED] stock skew of the past weeks with the call/put gap taken out: runs by itself, log ~/ti_house_vol.log"
sleep 2
if [ $bad = 0 ]; then echo "=== ALL GOOD ==="; else echo "=== SOMETHING FAILED: copy this to Claude ==="; exit 1; fi
