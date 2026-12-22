"""Guard (2026-11-14 audit): never derive a spot time from an options book's ``ts`` with a clock offset.

oi_chain_eod / index_walls_am stamp each book at 00:00 of its day, so "snapshot <= book ts + N minutes"
lands on the PREVIOUS day (the 11/12 close-odds bug: every EOD book priced at yesterday's close). The one
place allowed to pick a book's spot is ``trading_intel/market/book_spot.py``.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAD = re.compile(r"GreeksSnapshot\.ts\s*[<>]=?\s*[A-Za-z_]*ts\s*[+-]\s*timedelta")


def test_no_book_ts_plus_offset_spot_lookups():
    hits = []
    for base in ("trading_intel", "scripts"):
        for f in (ROOT / base).rglob("*.py"):
            if f.name == "book_spot.py" or "archive" in f.parts:
                continue
            for n, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if BAD.search(line):
                    hits.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not hits, "spot from book ts + offset - use market.book_spot.book_spot():\n" + "\n".join(hits)


# 2026-12-21 audit: "the newest greeks_snapshots spot" is the 09:45 price, yesterday's price or an after-hours price for
# part of every evening. Ask market.book_spot.latest_price / close_price instead.
RAW = re.compile(r"select\(\s*GreeksSnapshot\.spot\b|(?i:select\s+spot\s+from\s+greeks_snapshots)", re.S)
KNOWN = {
    "trading_intel/market/week_map.py",      # that day's own row after 15:00 (scoring)
    "scripts/cvxmap/am_feed.py",             # locked production feed: morning lean, runs before the open
    "scripts/vs_flip_score.py",              # past days, the row of that day
}


def test_no_new_reader_takes_the_newest_snapshot_price():
    hits = []
    for base in ("trading_intel", "scripts"):
        for f in (ROOT / base).rglob("*.py"):
            rel = f.relative_to(ROOT).as_posix()
            if f.name == "book_spot.py" or "archive" in f.parts or rel in KNOWN:
                continue
            if RAW.search(f.read_text(encoding="utf-8", errors="ignore")):
                hits.append(rel)
    assert not hits, "newest snapshot price - use market.book_spot.latest_price():\n" + "\n".join(hits)
