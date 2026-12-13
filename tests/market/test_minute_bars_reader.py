"""One reader for bars_1m (2026-12-13): house source order + no direct reads.

Mithil 12/13 14:06 "schwab first, optiondata second, fmp third and cvforge 4th"; volume from the first source that
has it. Every tool reads bars_1m through trading_intel.market.prices.minute_bars.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from trading_intel.market.prices import BAR_PRICE_ORDER, pick_bar

ROOT = Path(__file__).resolve().parents[2]
T = datetime(2026, 12, 11, 10, 15)

# writers and their own-source checks (they read back only what they wrote) - may shrink, never grow
OWNERS = {
    "trading_intel/market/prices.py",          # the reader itself + the price owner's own bars
    "scripts/cvxmap/price_feed.py",            # writer (reads back its own bars / the ES bars it needs)
    "scripts/cvxmap/es_stream.py",             # writer (own source 'schwab')
    "trading_intel/flow/bank.py",              # writer (save_bars_1m)
    "trading_intel/scheduler/jobs/gap_intel.py",   # writer: "which names already have bars" before fetching
    "trading_intel/market/gaps.py",            # newest stored quote time of its own sources (freshness)
    "trading_intel/scheduler/jobs/data_watch.py",  # table health
}
def _tracked(patterns):
    """Files git tracks (untracked scratch folders, e.g. scripts/cvxmap/test_gexchg/ copies of the page, are never
    code); falls back to a plain scan when git is not there."""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "--", *patterns], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.split()
        return [ROOT / p for p in out if (ROOT / p).is_file()]   # a file the build removes is still listed until committed
    except Exception:
        files = []
        for pat in patterns:
            files += list(ROOT.glob(pat.replace("*", "**/*", 1) if pat.count("/") else pat))
        return files


PAT = re.compile(r"select\([^)]*Bars1m|FROM\s+bars_1m", re.S)


def test_order_is_mithils():
    assert BAR_PRICE_ORDER[:2] == ("schwab", "price_feed")
    assert BAR_PRICE_ORDER.index("od") < BAR_PRICE_ORDER.index("fmp") < BAR_PRICE_ORDER.index("cvforge_mas")


def test_price_schwab_first_volume_from_first_with_volume():
    rows = [{"symbol": "SPY", "ts": T, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 900, "source": "fmp"},
            {"symbol": "SPY", "ts": T, "open": 1.1, "high": 2.1, "low": 0.6, "close": 1.6, "volume": None,
             "source": "price_feed"}]
    b = pick_bar(rows)
    assert b["close"] == 1.6 and b["src"] == "price_feed"
    assert b["volume"] == 900 and b["vol_src"] == "fmp"
    rows.append({"symbol": "SPY", "ts": T, "open": 1, "high": 2, "low": 1, "close": 1.55, "volume": 1000,
                 "source": "schwab"})
    b = pick_bar(rows)
    assert b["src"] == "schwab" and b["volume"] == 1000


def test_index_without_volume():
    b = pick_bar([{"symbol": "SPX", "ts": T, "open": 1, "high": 1, "low": 1, "close": 7000.0, "volume": None,
                   "source": "price_feed"}])
    assert b["close"] == 7000.0 and b["volume"] is None and b["vol_src"] is None


def test_no_direct_reads():
    bad = []
    for p in _tracked(["trading_intel/*.py", "scripts/*.py"]):
        rel = p.relative_to(ROOT).as_posix()
        if "__pycache__" in rel or "/research/" in rel or rel.startswith("scripts/cvxmap/test_cockpit/") \
                or "/data/" in rel:
            continue
        if rel in OWNERS:
            continue
        if PAT.search(p.read_text(encoding="utf-8", errors="ignore")):
            bad.append(rel)
    assert not bad, f"read bars_1m through prices.minute_bars: {bad}"
