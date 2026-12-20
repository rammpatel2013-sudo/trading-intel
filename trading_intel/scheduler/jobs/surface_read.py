"""surface_read - created 2026-12-20. Nightly SPX surface read -> 4 Gamma Lab cards + story to Discord "volatility".

Mithil 12/20 ("yes"): the tier1alpha "Change In Fixed Strike Volatility" read, built on the NAS from our own close
books instead of a screenshot: front + next SPX monthly, option price (vol) change at the same strikes vs the prior
session, crash insurance / at today's price / upside tiles, headline-vs-real split, plain verdict, tonight's bottom
watch state, last 5 sessions. Maths: trading_intel/vol/surface_read.py. Cards: report_pages/surface_read_card.py.
Doc: claude/surface-read-build-20261220.md.

Reads (DB only, rule 8): oi_chain_eod SPX 16:00 books, source convex_eod_set (Convex AM monthly, vendor IV) and
equity_bars SPX closes; the BOTTOM_WATCH signals row when the bottom watch ran first. Writes no table: the night's
numbers go to reports/surface_read/surface_read_<day>.json + the cards (market-level read = job JSON, rule 8).
Chained right after bottom_watch in the one_read task (19:05); before 16:00 ET it does nothing (the morning run of
the same task). A re-run builds the same files and posts again (use --no-discord to rebuild quietly).

    python -m trading_intel.scheduler.jobs.surface_read [--date 2026-12-18] [--no-discord] [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import structlog

from trading_intel.timeutils import eastern_now
from trading_intel.vol import surface_read as sr

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "surface_read"
SOURCE = "convex_eod_set"
BOOK_TIME = time(16, 0)
TREND = 5
WEBHOOK = "DISCORD_IV_WEBHOOK_URL"     # Discord "volatility" channel


# ---------------------------------------------------------------- DB reads
def book_days(session: Any, upto: date, n: int = TREND + 1) -> list[date]:  # noqa: ANN401
    from sqlalchemy import func, select

    from trading_intel.memory.models import OiChainEod

    q = (select(OiChainEod.ts).where(OiChainEod.symbol == "SPX", OiChainEod.source == SOURCE,
                                     func.date(OiChainEod.ts) <= upto)
         .group_by(OiChainEod.ts).order_by(OiChainEod.ts.desc()).limit(n * 3))
    days = [ts.date() for ts in session.execute(q).scalars() if ts.time() == BOOK_TIME]
    return sorted(days)[-n:]


def load_books(session: Any, days: list[date]) -> dict[date, dict[date, list[dict[str, Any]]]]:  # noqa: ANN401
    """day -> expiry -> rows {strike, cp, iv, oi} (monthly AM expiries only, 7-75 days left)."""
    from sqlalchemy import select

    from trading_intel.memory.models import OiChainEod

    out: dict[date, dict[date, list[dict[str, Any]]]] = {}
    for d in days:
        q = select(OiChainEod.expiry, OiChainEod.strike, OiChainEod.cp, OiChainEod.iv, OiChainEod.oi).where(
            OiChainEod.symbol == "SPX", OiChainEod.source == SOURCE,
            OiChainEod.ts == datetime.combine(d, BOOK_TIME), OiChainEod.iv.isnot(None))
        by: dict[date, list[dict[str, Any]]] = defaultdict(list)
        for e, k, cp, iv, oi in session.execute(q).all():
            by[e].append({"strike": float(k), "cp": cp, "iv": float(iv), "oi": oi})
        out[d] = {e: rows for e, rows in by.items() if sr.is_monthly(e) and 7 <= (e - d).days <= 75}
    return out


def load_closes(session: Any, days: list[date]) -> dict[date, float]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar

    rows = session.execute(select(EquityBar.date, EquityBar.close).where(EquityBar.symbol == "SPX",
                                                                         EquityBar.date.in_(days))).all()
    return {r.date: float(r.close) for r in rows if r.close is not None}


def load_bottom(session: Any, day: date) -> dict[str, Any] | None:  # noqa: ANN401
    from sqlalchemy import func, select

    from trading_intel.memory.models import Signal

    row = session.execute(select(Signal.payload).where(Signal.signal_type == "BOTTOM_WATCH",
                                                       func.date(Signal.ts) == day)
                          .order_by(Signal.id.desc()).limit(1)).scalar()
    if not row:
        return None
    return {"state": row.get("state"), "headline": row.get("headline"), "event": row.get("event")}


# ---------------------------------------------------------------- build (pure)
def build(days: list[date], closes: dict[date, float], books: dict[date, dict[date, list[dict[str, Any]]]],
          bottom: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Payload for the last day in ``days`` vs the session before it, or None when the data is too thin."""
    days = [d for d in days if d in closes and d in books]
    if len(days) < 2:
        return None
    prev, day = days[-2], days[-1]
    mons = sr.pick_monthlies([e for e in books[day] if e in books[prev]], day)
    if not mons:
        return None
    p_spot, spot = closes[prev], closes[day]
    ret = spot / p_spot - 1

    def cmp(e: date, a: date, b: date) -> dict[str, Any] | None:
        if e not in books[a] or e not in books[b]:
            return None
        return sr.compare(books[a][e], books[b][e], closes[a], closes[b])

    front = mons[0]
    t = cmp(front, prev, day)
    if t is None:
        return None
    p: dict[str, Any] = {"day": day.isoformat(), "prev_day": prev.isoformat(), "spot": spot, "prev_spot": p_spot,
                         "ret": ret, "expiry": front.isoformat(), "dte": (front - day).days, "t": t,
                         "v": sr.verdict(ret, t), "bottom": bottom}
    if len(mons) > 1:
        tn = cmp(mons[1], prev, day)
        p["next"] = {"expiry": mons[1].isoformat(), "dte": (mons[1] - day).days, "t": tn} if tn else None
    trend = []
    for a, b in zip(days, days[1:], strict=False):
        tt = cmp(front, a, b)
        if tt:
            trend.append({"day": b.isoformat(), "ret": closes[b] / closes[a] - 1, "insurance": tt["insurance"],
                          "at_price": tt["at_price"], "upside": tt["upside"]})
    p["trend"] = trend[-TREND:]
    return p


def summary(p: dict[str, Any]) -> str:
    t = p["t"]
    return (f"surface_read {p['day']} {p['expiry']}: SPX {p['ret'] * 100:+.2f}% insurance {t['insurance']} "
            f"at_price {t['at_price']} upside {t['upside']} headline {t['headline']} -> {p['v']['key']}")


# ---------------------------------------------------------------- run
def run(args: argparse.Namespace) -> dict[str, Any] | None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    now = eastern_now().replace(tzinfo=None)
    if not args.force and not args.date and now.time() < time(16, 0):
        print("surface_read: before 16:00 ET - nothing to do (evening job)")
        return None
    settings = get_settings()
    upto = date.fromisoformat(args.date) if args.date else now.date()
    with make_session_factory(settings)() as s:
        days = book_days(s, upto)
        if not days or (not args.date and days[-1] != upto and not args.force):
            print(f"surface_read: no 16:00 SPX book for {upto} yet (latest {days[-1] if days else None}) - skipped")
            return None
        closes = load_closes(s, days)
        p = build(days, closes, load_books(s, days), load_bottom(s, days[-1]))
    if p is None:
        print(f"surface_read: not enough clean data for {days[-1]} - skipped")
        return None
    print(summary(p))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"surface_read_{p['day']}.json").write_text(json.dumps(p, default=str, indent=1), encoding="utf-8")
    from trading_intel.report_pages.surface_read_card import discord_text, write_cards

    _, pngs = write_cards(p, OUT)
    if not args.no_discord:
        from trading_intel.clients.discord import post_files, webhook

        url = webhook(settings, WEBHOOK)
        if not url:
            print(f"surface_read: {WEBHOOK} not set - not posted")
        elif post_files(url, discord_text(p), pngs, username="SPX surface read"):
            print(f"surface_read: posted to Discord volatility ({len(pngs)} cards)")
        else:
            print("surface_read: Discord post failed")
    from trading_intel.scheduler import track

    track.report(rows_attempted=1, rows_written=1)
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="session to build (YYYY-MM-DD); default = today")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--force", action="store_true", help="run before 16:00 ET / without today's book")
    run(ap.parse_args(argv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
