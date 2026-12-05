"""safe_buy_report.py - created 2026-11-23. "Is it SAFE for new buying?" phone card -> reports/safe_buy.html + Telegram.

Mithil's daily paper sheet (TSX / QQQ / SPY / IWM), filled from our own data every evening
(trading_intel/market/safe_buy.py). Phone rule: everything written into the HTML, no scripts, big text,
no sideways scroll at 390 px. Descriptor only (rule 4) - not a buy or sell signal.

    python scripts/safe_buy_report.py [--date YYYY-MM-DD] [--telegram]
DSM: step on "TI equity daily" (18:45), after the day's bars are in.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trading_intel.market import safe_buy as sb  # noqa: E402

def render(r) -> str:
    """2026-12-04: the standard report look (trading_intel/report_pages/safe_buy.py)."""
    from trading_intel.report_pages.safe_buy import render as page

    return page(r)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports" / "safe_buy.html"))
    ap.add_argument("--date")
    ap.add_argument("--telegram", action="store_true")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    st = get_settings()
    with make_session_factory(st)() as s:
        r = sb.read(s, date.fromisoformat(a.date) if a.date else None)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(r), encoding="utf-8", newline="\n")
    print("safe_buy_report", r["as_of"], "safe indexes:", r["n_safe"], "->", out)
    if a.telegram:
        from trading_intel.clients.telegram import TelegramClient

        cap = "Safe for new buying? %s - %d of 4 indexes pass" % (r["as_of"], r["n_safe"])
        print("telegram_sent=", TelegramClient(st).send_document(out, caption=cap))


if __name__ == "__main__":
    main()
