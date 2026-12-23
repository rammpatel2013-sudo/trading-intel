#!/bin/bash
# after_ship_20261223_ifthen.sh - created 2026-12-23. One proof post of the new Exposure snapshot (if / then + flow + MAP):
# a replay of the last half hour of the day in live.json, to the snapshot's own Discord channel. Safe to run again.
H="/var/services/homes/drmithil"
R="$H/trading-intel"
LOG="$H/ti_exposure_snap.log"
db="$(grep -oP '(?<=^NAS_DATABASE_URL=).*' "$R/.env" 2>/dev/null | tr -d '"'"'" || true)"
before=0
[ -f "$LOG" ] && before=$(wc -l < "$LOG")
/usr/local/bin/docker run --rm --network trading-intel-net \
    -v "$R/.env:/app/.env" -v "$R/scripts:/app/scripts" -v "$R/reports:/app/reports" \
    -e "PYTHONPATH=/app" -e "DASH_DIR=/app/scripts/cvxmap/data" \
    -e "DATABASE_URL=${db:-postgresql+psycopg://intel:intel@trading-intel-pg:5432/trading_intel}" \
    trading-intel python scripts/cvxmap/exposure_snap.py --proof >> "$LOG" 2>&1
new="$(tail -n "+$((before + 1))" "$LOG")"
if echo "$new" | grep -q "no half hour to replay"; then echo "[OK] nothing to replay yet, first live post at 10:00"; exit 0; fi
bad=0
echo "$new" | grep -q "\] posted" && echo "[OK] posted to Discord" || { echo "[FAILED] not posted"; bad=1; }
echo "$new" | grep -q "IF .* breaks" && echo "[OK] if / then lines" || { echo "[FAILED] no if / then lines"; bad=1; }
echo "$new" | grep -q "map picture failed" && { echo "[FAILED] MAP picture"; bad=1; } || echo "[OK] MAP picture"
[ $bad = 0 ] || { echo "$new" | tail -n 15; exit 1; }
