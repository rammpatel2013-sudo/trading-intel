"""Market breadth board — A-D line, % above 50/200DMA, new highs-lows, McClellan.

Line graphs over the banked ``breadth_snapshots`` (FMP S&P-500 constituents).
Server-side inline SVG only, no <script>, so it opens in Telegram on a phone.

Only TRADING SESSIONS are banked (``timeutils.is_trading_session`` gates the
collector). Before that gate existed, weekend runs re-banked Friday's stale
counts and cumulated them into ``ad_line`` -- 13 such rows were removed and the
line recomputed on 2026-09-21.

Descriptor only (FlashAlpha rule 4).

Run:
    python scripts/breadth_report.py [--days 120] [--no-push]
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import structlog

log = structlog.get_logger(__name__)

def build(*, days: int = 120, out_path: str | None = None, settings=None) -> str:  # noqa: ANN001
    import sqlalchemy as sa

    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    st = settings or get_settings()
    with make_session_factory(st)() as s:
        rows = s.execute(sa.text(
            "select ts::date d, advancers, decliners, net_adv, ad_line, new_highs, new_lows,"
            " pct_above_50, pct_above_200, mcclellan_osc, spx_close, divergence_state"
            " from breadth_snapshots where source = 'fmp_sp500'"
            " and ts >= now() - (:n || ' days')::interval order by ts"
        ), {"n": days}).all()
        small = dict(s.execute(sa.text(
            "select ts::date, ad_line from breadth_snapshots where source = 'fmp_sp600'"
            " and ts >= now() - (:n || ' days')::interval order by ts"
        ), {"n": days}).all())
    if not rows:
        raise ValueError("no breadth rows banked")
    from trading_intel.report_pages.breadth import render  # 2026-12-04: the standard report look

    doc = render({"rows": [tuple(r) for r in rows], "small": small})
    out = Path(out_path) if out_path else (Path(__file__).resolve().parents[1] / "reports") / f"breadth_{dt.date.today()}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    return str(out)


def main() -> None:
    structlog.configure(processors=[structlog.processors.add_log_level,
                                    structlog.processors.TimeStamper(fmt="iso"),
                                    structlog.processors.JSONRenderer()])
    ap = argparse.ArgumentParser(description="Build the market-breadth board.")
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    from trading_intel.config import get_settings

    st = get_settings()
    p = build(days=a.days, out_path=a.out, settings=st)
    print(f"breadth board: {p}")
    if not a.no_push:
        from trading_intel.clients.telegram import TelegramClient

        print("telegram_sent=", TelegramClient(st).send_document(p, caption="Market Breadth - A-D line, participation, H/L, McClellan"))


if __name__ == "__main__":
    main()
