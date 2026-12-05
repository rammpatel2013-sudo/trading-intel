"""Vol Read report (2026-11-13 overnight; Lakha checks + fear release, SPX v1).

HTML to reports/vol_read/ + Telegram document. NAS DSM Mon-Fri 17:45 ET:
  sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh vol_read_report
Descriptive regime context only (rule 4).
"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from trading_intel.config import get_settings
from trading_intel.memory.db import make_session_factory
from trading_intel.synthesis.vol_read import build

def render(vr: dict) -> str:
    """2026-12-04: the standard report look (trading_intel/report_pages/vol_read.py)."""
    from trading_intel.report_pages.vol_read import render as page

    return page(vr)


def main() -> None:
    p = argparse.ArgumentParser(description="SPX vol read (Lakha checks + fear release)")
    p.add_argument("--no-telegram", action="store_true")
    a = p.parse_args()
    s = get_settings()
    with make_session_factory(s)() as session:
        vr = build(session)
    out = Path("reports/vol_read")
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"vol_read_{date.today():%Y%m%d}.html"
    f.write_text(render(vr), encoding="utf-8")
    print("wrote", f, vr.get("verdict"))
    if not a.no_telegram and vr.get("found"):
        from trading_intel.clients.telegram import TelegramClient
        from trading_intel.synthesis.vol_read import brief_line
        t = TelegramClient(s)
        t.send_message(brief_line(vr))
        t.send_document(f, caption="SPX vol read")


if __name__ == "__main__":
    main()
