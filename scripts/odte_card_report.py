#!/usr/bin/env python
# ruff: noqa: E501, N806, RUF001, RUF100
"""odte_card_report.py - created 2026-11-14 for Mithil. The SPX 0DTE map card as one phone page.

Learned grammar (project doc claude/card-visual-grammar-20261114.md): price axis to scale, colour = regime only,
three line weights (wall / step / gap box), close odds as a rail ON the price axis plus one bar, 50% / 80%
close ranges as brackets, if/then rows keyed by the same up / range / down marks, every number's source at the
bottom. Data: trading_intel.market.odte_card (one book + one spot). Python writes every number and the map
(inline SVG) at build time - no scripts, so Telegram's phone preview shows all of it.

    python scripts/odte_card_report.py                 # 08:45: today's 08:35 book -> html + png + Telegram
    python scripts/odte_card_report.py --live          # 09:45: one live chain pull, "since 08:35" block
    python scripts/odte_card_report.py --as-of 2026-11-13 --no-telegram
NAS (DSM): sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh odte_card_report
Descriptor, not a signal (rule 4).
"""
from __future__ import annotations

import argparse
import html
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

OUT_DIR = REPO / "reports" / "odte_card"

from trading_intel.market.odte_card_render import (  # noqa: E402 - 2026-11-24: renderer moved into the package
    caption,
    checks_html,
    f0,
    headline,
    map_svg,
    overnight_html,
    render_section,
    since_html,
    since_morning,
    spread_labels,
)


def _live_rows(settings: Any, symbol: str) -> tuple[list[dict[str, Any]], datetime]:
    """One live chain pull (Convex, 1 call) shaped like the stored book's rows."""
    from trading_intel.clients.convex import ConvexClient
    from trading_intel.scheduler.jobs.oi_chain_eod import _chain_to_records
    from trading_intel.timeutils import eastern_now
    now = eastern_now().replace(second=0, microsecond=0)
    recs = _chain_to_records(ConvexClient(settings).chain_long(symbol), symbol=symbol, ts=now, window_days=60,
                             source="convex_live")
    return ([{"expiry": r["expiry"], "strike": r["strike"], "cp": r["cp"], "oi": r.get("oi") or 0,
              "bid": r.get("bid_price"), "ask": r.get("ask_price"), "source": r["source"], "iv": r.get("iv")}
             for r in recs], now)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--symbol", default="SPX")
    ap.add_argument("--as-of", dest="as_of", default=None)
    ap.add_argument("--live", action="store_true", help="09:45 refresh: one live chain pull, vs the 08:35 card")
    ap.add_argument("--no-telegram", action="store_true")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.market.odte_card import build_odte_card
    from trading_intel.memory.db import make_session_factory
    st = get_settings()
    with make_session_factory(st)() as s:
        c = build_odte_card(s, a.symbol, as_of=date.fromisoformat(a.as_of) if a.as_of else None)
        if a.live and c.get("found"):
            rows, now = _live_rows(st, a.symbol)
            live = build_odte_card(s, a.symbol, live_rows=rows, live_dt=now)
            if live.get("found"):
                live["since_morning"] = since_morning(c, live)
                c = live
            else:
                print("odte_card.live_failed", live.get("reason"))
                sys.exit(1)
    if not c.get("found"):
        print("odte_card.not_found", c.get("reason"))
        sys.exit(1)
    with make_session_factory(st)() as s:   # 2026-12-17: our plan + Doc's, the card's "Today's plan" section
        from trading_intel.scheduler.jobs.day_plan import attach
        c["plan"] = attach(s, c, live=a.live)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = OUT_DIR / f"odte_card_{c['session']}_{datetime.now():%H%M}{'_live' if a.live else ''}"
    page = stem.with_suffix(".html")
    from trading_intel.market.odte_card_v2 import render_v2  # 2026-12-04: standard report look
    page.write_text(render_v2(c), encoding="utf-8")
    png = stem.with_suffix(".png")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page(viewport={"width": 390, "height": 900}, java_script_enabled=False,
                            color_scheme="light", device_scale_factor=2)
            pg.goto(page.as_uri())
            pg.screenshot(path=str(png), full_page=True)
            b.close()
    except Exception as exc:  # noqa: BLE001 - the HTML still goes out
        print("odte_card.png_failed", exc)
        png = None
    cap = ("09:45 REFRESH · " if a.live else "") + caption(c)
    print("odte_card.done", page, "|", cap.replace("\n", " | "))
    if not a.no_telegram:
        from trading_intel.clients.telegram import TelegramClient
        tg = TelegramClient(st)
        if png is not None:
            print("telegram_photo=", tg.send_photo(png, caption=cap))
        print("telegram_doc=", tg.send_document(page, caption="SPX 0DTE map card (full page)"))


if __name__ == "__main__":
    main()
