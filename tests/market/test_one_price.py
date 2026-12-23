"""One price source (2026-12-22, Mithil "one source of trust. One close, one live, one open, one ATH, one low").

A NEW file may not read the daily bar tables itself, nor ask a vendor for daily prices or a quote. It uses
trading_intel.market.prices: close_of / latest_close / closes (a close with its day, or None + the reason), price()
(named prices), minute_bars(). The files that did it before are listed in tests/fixtures/one_price_files.txt; the list
may only get shorter: switch a file, delete its line. Audit: project doc claude/price-one-source-audit-20261222.md.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIST = ROOT / "tests" / "fixtures" / "one_price_files.txt"
TABLES = re.compile(r"\b(?:EquityBar|QuoteDaily|DeskBar)\b(?!WeekOld)|\b(?:FROM|JOIN)\s+(?:equity_bars|quotes_daily|desk_bars)\b", re.I)
VENDOR = re.compile(r"historical-price-eod|\.daily_history\(|fmp\(\s*[\"']quote[\"']")
OWNERS = {"trading_intel/market/prices.py", "trading_intel/scheduler/jobs/index_close.py",
          "trading_intel/scheduler/jobs/quotes_daily.py", "trading_intel/clients/fmp_prices.py", "trading_intel/clients/prices.py",
          "trading_intel/clients/__init__.py", "scripts/cvxmap/price_feed.py",
          "trading_intel/scheduler/jobs/foundation_heal.py",      # repairs the table itself, picks no price
          "trading_intel/scheduler/jobs/price_marks.py"}          # carries splits back, builds the all-time records


def _files() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files", "--", "trading_intel", "scripts"], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        out = [p.relative_to(ROOT).as_posix() for d in ("trading_intel", "scripts") for p in (ROOT / d).rglob("*.py")]
    return [p for p in out if p.endswith(".py") and "/memory/models" not in p and p not in OWNERS and "test_gexchg" not in p
            and not re.search(r"_202\d{5}", p) and (ROOT / p).is_file()]


def _uses(path: str) -> bool:
    text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    return bool(TABLES.search(code) or VENDOR.search(code))


def _known() -> set[str]:
    return {ln.strip() for ln in LIST.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}


def test_no_new_file_picks_its_own_price():
    new = sorted(p for p in _files() if _uses(p) and p not in _known())
    assert not new, "read prices through trading_intel.market.prices (close_of / latest_close / closes / price): " + ", ".join(new)


def test_the_list_only_gets_shorter():
    files = set(_files())
    done = sorted(p for p in _known() if p in files and not _uses(p))
    assert not done, "these no longer read prices themselves, delete their line in tests/fixtures/one_price_files.txt: " + ", ".join(done)
