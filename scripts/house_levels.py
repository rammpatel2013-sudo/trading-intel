#!/usr/bin/env python3
"""house_levels.py - created 2026-12-20. Store and print the next session's gamma flips per book (SPX / SPY / QQQ).

The nightly chain job and the 08:35 job already do this by themselves; this is the by-hand run (and the proof step of
ship_20261220_oneflip). Maths and storage: trading_intel/greeks/session_levels.py. No vendor call, no post.

Run (NAS):  bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh house_levels
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

if __name__ == "__main__":
    from trading_intel.greeks.session_levels import main

    raise SystemExit(main())
