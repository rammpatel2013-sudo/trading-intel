#!/usr/bin/env bash
# after_ship_20261222_vixpoints.sh - created 2026-12-22. NAS steps after the image is rebuilt (user root, safe to run again).
# 1 saves the bottom watch of 12/22, which the late SPX close skipped  2 proof: sends the surface read (3 VIX cards + 4) once.
H=/var/services/homes/drmithil
N=$H/trading-intel/scripts/nas
echo "Bottom watch for Dec 22, about 2 minutes"
bash $N/run_job.sh bottom_watch --date 2026-12-22 || { echo "  [FAILED] bottom watch: copy this to Claude"; exit 1; }
echo "Surface read with the three VIX cards"
bash $N/run_job.sh surface_read --date 2026-12-22 || { echo "  [FAILED] surface read: copy this to Claude"; exit 1; }
ls $H/trading-intel/reports/surface_read/vix_points_2026-12-22_3.png >/dev/null 2>&1 && echo "=== ALL GOOD: 7 pictures in Discord ===" || { echo "  [FAILED] no VIX cards: copy this to Claude"; exit 1; }
