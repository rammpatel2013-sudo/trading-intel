#!/bin/sh
# seven_tests_v2_backfill_20261203.sh (created 2026-12-03) - one-shot back-fill of seven tests v2 for every NAS raw file
# 2026-10-28 -> 2026-12-03: steps the cockpit page over each day, reads the PROJECTED 15:50 lines, writes
# reports/replay/YYYYMMDD/seven_tests_v2.json only (v1 files untouched). These nights are IN-SAMPLE (the v2 rules were
# set after seeing them) and the scorecard keeps them apart. Waits until 03:30 UTC (22:30 ET) so the nightly replay
# (22:15) and the live collector are done. Log: ~/ti_cvx_replay.log. Delete this file after it has run.
while :; do T=$(date -u +%H%M); [ "$T" -ge 0330 ] && [ "$T" -lt 1100 ] && break; sleep 60; done
D=/var/services/homes/drmithil/trading-intel/scripts/cvxmap/data
for f in $(ls "$D"/raw_2026*.ndjson.gz 2>/dev/null | sort); do
  ymd=$(basename "$f" | sed 's/raw_\([0-9]*\).*/\1/')
  [ "$ymd" -lt 20261028 ] && continue
  [ "$ymd" -gt 20261203 ] && continue
  bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh cvx_replay --date "$ymd" --v2-only
done
echo "seven_tests_v2_backfill DONE $(date)" >> /var/services/homes/drmithil/ti_cvx_replay.log
