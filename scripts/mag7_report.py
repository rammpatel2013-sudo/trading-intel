"""Mag7 report (2026-11-13 overnight; backlog #91 #92 #93). One HTML page, big visuals, hover titles.
NAS DSM Fri 17:30 ET: sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh mag7_report
  1) weekly priced move vs what happened (cheap / rich options), 2) gamma by strike x expiry,
  3) 1-month ATM IV with earnings dates + call / put premium from the tape. Descriptor only (rule 4)."""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path



def render(data: dict[str, dict]) -> str:
    """2026-12-04: the standard report look (trading_intel/report_pages/mag7.py)."""
    from trading_intel.report_pages.mag7 import render as page

    return page(data)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--no-telegram", action="store_true")
    args = a.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.market.mag7_views import MAG7, gamma_grid, iv_history, weekly_moves
    from trading_intel.memory.db import make_session_factory
    s = get_settings()
    with make_session_factory(s)() as session:
        data = {m: {"weekly": weekly_moves(session, m), "gamma": gamma_grid(session, m), "iv": iv_history(session, m)} for m in MAG7}
    out = Path("reports/mag7")
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"mag7_{date.today():%Y%m%d}.html"
    f.write_text(render(data), encoding="utf-8")
    print("wrote", f)
    if not args.no_telegram:
        from trading_intel.clients.telegram import TelegramClient
        TelegramClient(s).send_document(f, caption="Mag7 options: priced vs real moves, gamma map, IV")


if __name__ == "__main__":
    main()
