#!/usr/bin/env bash
# after_ship_20261222_stagecards.sh - created 2026-12-22. NAS steps after the image is rebuilt (user root, safe to run again).
# 1 proof: sends the three stage cards once  2 restarts the Discord bot so it knows the word  stages
N=/var/services/homes/drmithil/trading-intel/scripts/nas
echo "Stage cards"
bash $N/run_job.sh stage_cards --explain || { echo "  [FAILED] stage cards: copy this to Claude"; tail -15 /var/services/homes/drmithil/ti_stage_cards.log; exit 1; }
bash $N/run_bot.sh restart || { echo "  [FAILED] bot restart: copy this to Claude"; exit 1; }
echo "=== ALL GOOD: 3 stage cards in Discord (internal). Type  stages  in #stocks any time ==="
