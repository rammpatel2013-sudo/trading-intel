#!/bin/bash
# proofs_20261220.sh - created 2026-12-20. One-off: the NAS proof steps of the combined ship ship_20261220_rest
# (odte, expsnap, fearcards, posts, volroll, breadthfix, weekcalls, oneflip). Run by the ship with sudo.
# A step that passed is remembered in ~/.proofs_20261220_ok, so a second run only repeats what failed.
H="/var/services/homes/drmithil"
R="$H/trading-intel"
N="$R/scripts/nas"
DOCKER="/usr/local/bin/docker"
OK="$H/.proofs_20261220_ok"
FAILED=""
touch "$OK"

# step <name> <log> <text the new log lines must hold, or -> <command ...>
step() {
    local name="$1" log="$2" want="$3" before rc new
    shift 3
    if grep -qx "$name" "$OK"; then echo "[ok already] $name"; return; fi
    echo "[running] $name ..."
    before=0
    [ -f "$log" ] && before=$(wc -l < "$log")
    "$@"
    rc=$?
    new="$(tail -n "+$((before + 1))" "$log" 2>/dev/null)"
    if [ "$rc" -eq 0 ] && { [ "$want" = "-" ] || echo "$new" | grep -qE "$want"; }; then
        echo "[ok] $name"
        echo "$name" >> "$OK"
    else
        echo "[FAILED] $name (exit $rc) - last lines of $log:"
        echo "$new" | tail -n 15
        FAILED="$FAILED $name"
    fi
}

# run_script.sh cannot start a script inside a subfolder (the / breaks its log and container name): run it directly.
snap() {
    local db
    db="$(grep -oP '(?<=^NAS_DATABASE_URL=).*' "$R/.env" 2>/dev/null | tr -d '"'"'" || true)"
    "$DOCKER" run --rm --network trading-intel-net \
        -v "$R/.env:/app/.env" -v "$R/scripts:/app/scripts" -v "$R/reports:/app/reports" \
        -e "PYTHONPATH=/app" -e "DASH_DIR=/app/scripts/cvxmap/data" \
        -e "DATABASE_URL=${db:-postgresql+psycopg://intel:intel@trading-intel-pg:5432/trading_intel}" \
        trading-intel python scripts/cvxmap/exposure_snap.py --at 2026-12-18T14:00 >> "$H/ti_exposure_snap.log" 2>&1
}

step post_list      "$H/ti_posts.log"         "listed"                          bash "$N/run_job.sh" posts --sync
step discord_test   "$H/ti_posts.log"         "test sent"                       bash "$N/run_job.sh" posts story --test
step telegram_test  "$H/ti_posts.log"         "test sent"                       bash "$N/run_job.sh" posts oi_am --test
step rolloff_0dte   "$H/ti_rolloff_card.log"  "-"                               bash "$N/run_script.sh" rolloff_card
step exposure_snap  "$H/ti_exposure_snap.log" "\] posted"                       snap
step fear_cards     "$H/ti_fear_cards.log"    "posted to Discord|already posted" bash "$N/run_job.sh" fear_cards --set full --date 2026-12-18
step vol_rolloff    "$H/ti_vol_rolloff.log"   "-"                               bash "$N/run_job.sh" vol_rolloff --post --day 2026-12-21
step week_calls     "$H/ti_week_calls.log"    "posted [0-9]+ cards"             bash "$N/run_job.sh" week_calls --practice --force --date 2026-12-20
step house_levels   "$H/ti_house_levels.log"  "session_levels: [1-9][0-9]* rows stored" bash "$N/run_script.sh" house_levels
step dsm_list       "$H/ti_dsm_tasks.log"     "-"                               bash "$N/dsm_sync.sh"

echo
echo "---- flips (copy these to Claude) ----"
tail -n 24 "$H/ti_house_levels.log" 2>/dev/null
echo "--------------------------------------"
if [ -n "$FAILED" ]; then echo "NOT OK:$FAILED"; exit 1; fi
echo "ALL 10 NAS CHECKS OK"
