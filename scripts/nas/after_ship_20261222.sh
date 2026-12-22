#!/usr/bin/env bash
# after_ship_20261222.sh - created 2026-12-22. All NAS steps after ship_20261222_all (user root, safe to run again):
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261222.sh            everything
#   sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/after_ship_20261222.sh discord    only the two channels
# Re-makes the 12/21 numbers that were built too early or on the wrong price, restarts what changed, fills the new
# charts, asks for the two new Discord addresses. Posts only one thing: the first charm card, to the test channel.
H=/var/services/homes/drmithil
R=$H/trading-intel
N=$R/scripts/nas
D=/usr/local/bin/docker
O=/tmp/ti_after_ship.out
bad=0
todo=0
step() {
    local what="$1"; shift
    if "$@" >$O 2>&1 && ! grep -q "FAILED" $O; then echo "  [OK]     $what"
    else echo "  [FAILED] $what"; tail -5 $O; ls -t $H/ti_*.log | head -1 | xargs tail -4; bad=1; fi
}
charm() {
    local url; url="$(grep -oP '(?<=^NAS_DATABASE_URL=).*' "$R/.env" 2>/dev/null | tr -d '"'"'" || true)"
    $D run --rm --name ti_charm_score --network trading-intel-net \
        -v "$R/.env:/app/.env" -v "$R/scripts:/app/scripts" -v "$R/reports:/app/reports" -e PYTHONPATH=/app \
        -e "DATABASE_URL=${url:-postgresql+psycopg://intel:intel@trading-intel-pg:5432/trading_intel}" \
        trading-intel python scripts/cvxmap/charm_score.py "$@"
}
address() {   # address <.env name> <channel>: true when the line is there (asks once; Enter = later)
    grep -q "^$1=." "$R/.env" && return 0
    local u=""
    echo; echo "  Discord channel #$2: paste its webhook address and press Enter (just Enter = later)"
    read -r -p "  > " u </dev/tty || u=""
    case "$u" in
        https://discord.com/api/webhooks/*|https://discordapp.com/api/webhooks/*) printf '\n%s=%s\n' "$1" "$u" >> "$R/.env"; return 0 ;;
        "") return 1 ;;
        *) echo "  That is not a Discord webhook address, nothing saved."; return 1 ;;
    esac
}

if [ "${1:-}" != "discord" ]; then
    echo "=== after ship 2026-12-22: about 10 to 15 minutes ==="
    step "post list (new posts, channels risk + test)"  bash $N/run_job.sh posts --sync
    step "stock options per name + walls, all names"    bash $N/run_job.sh oi_chain_daily wall_levels
    step "GEX transition, closing numbers"              bash $N/run_job.sh gex_transition
    step "gamma flips for 12/22"                        bash $N/run_script.sh house_levels
    step "next-day call for 12/22 (page only)"          bash $N/run_job.sh next_day_call --date 2026-12-21 --no-telegram
    step "old flow packages: other names taken out"     bash $N/run_job.sh flow_snapshot --clean-packages
    step "breadth line, history from 2023"              bash $N/run_job.sh exchange_breadth --top1000 2023-01-03
    step "Safety page"                                  bash $N/run_script.sh safety_page
    step "charm test, the 15 look-back days"            charm --date 20261221 --no-post
    step "test cockpit restart"                         bash $N/run_cvxmap_test.sh start
    step "Discord stock bot restart"                    bash $N/run_bot.sh restart
    nohup sh -c "bash $N/run_job.sh desk_brief --rebuild-gamma 2026-11-23; bash $N/run_script.sh stock_feed --no-h4" >/tmp/ti_after_ship_bg.log 2>&1 </dev/null &
    echo "  [STARTED] desk brief gamma from 11/23, then the Stock pages: 30 to 45 minutes, runs by itself"
fi

if address DISCORD_RISK_WEBHOOK_URL risk; then echo "  [OK]     channel risk"; else echo "  [TO DO]  channel risk has no address"; todo=1; fi
if address DISCORD_TEST_WEBHOOK_URL test; then
    for p in goal_board health_report map_compare; do step "post $p goes to the test channel" bash $N/run_job.sh posts $p --to test; done
    step "first charm card to the test channel"         charm --date 20261221
else echo "  [TO DO]  channel test has no address (main vs test map pictures go to #map until then)"; todo=1; fi
sleep 3
if [ "$bad" = 1 ]; then echo "=== SOMETHING FAILED: copy this to Claude ==="; exit 1; fi
if [ "$todo" = 1 ]; then echo "=== ALL GOOD, only the Discord address is left ==="; exit 2; fi
echo "=== ALL GOOD ==="
