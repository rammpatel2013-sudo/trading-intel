"""trade_grader.py - created 2026-12-02. Grade an option trade, or find the best ones for a symbol.

    python scripts/trade_grader.py AAPL --legs "+1 P350 -2 P340 +1 P330" [--expiry 2027-01-08] [--budget 250]
    python scripts/trade_grader.py AAPL --find [--expiry 2027-01-08] [--budget 250] [--telegram]

Writes the phone card to reports/grader/<SYM>_<grade|find>_<YYYYMMDD_HHMM>.html and prints the result.
``--telegram`` also sends the card. Reads the database and FMP bars via CVForge; writes nothing to the DB.
Descriptor, not a signal (rule 4).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trading_intel.config import get_settings
from trading_intel.grader import run_find, run_grade
from trading_intel.mcp.grader_tools import _cv, _write
from trading_intel.memory.db import make_session_factory


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("symbol")
    ap.add_argument("--legs", help='e.g. "+1 P350 -2 P340 +1 P330"')
    ap.add_argument("--find", action="store_true", help="rank candidate trades instead of grading one")
    ap.add_argument("--expiry", type=date.fromisoformat)
    ap.add_argument("--budget", type=float, default=250.0, help="dollars the stop may cost (default 250)")
    ap.add_argument("--telegram", action="store_true")
    a = ap.parse_args(argv)
    if not a.find and not a.legs:
        ap.error("give --legs or --find")
    settings = get_settings()
    with make_session_factory(settings)() as session:
        if a.find:
            res, page = run_find(session, _cv(settings), a.symbol, expiry=a.expiry, budget=a.budget)
        else:
            res, page = run_grade(session, _cv(settings), a.symbol, a.legs, expiry=a.expiry, budget=a.budget)
    path = _write(a.symbol, "find" if a.find else "grade", page)
    if a.find:
        for g in res["ranked"]:
            print(f"{g['letter']} {g['total']:5.1f}  {g['family']:5s} {g['name']:34s} entry {g['entry']:7.2f}  "
                  f"target-first {g['odds']['flat']['target_first']*100:3.0f}%  lots {g['lots']}")
    else:
        t = res["trade"]
        print(json.dumps({k: t[k] for k in ("name", "letter", "total", "entry", "lots", "exit_take", "exit_stop")}))
    print(path)
    if a.telegram:
        from trading_intel.clients.telegram import TelegramClient

        print("telegram_sent=", TelegramClient(settings).send_document(path, caption=f"{a.symbol.upper()} trade grader"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
