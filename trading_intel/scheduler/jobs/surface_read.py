"""surface_read - created 2026-12-20. Nightly SPX surface read -> 3 VIX cards + 4 Gamma Lab cards + story to Discord.

2026-12-22 (Mithil "yes"): + "VIX explained", two cards in front: where each VIX point came from (week + today) and what
to watch (SPX there = VIX about). Maths vol/vix_points.py, cards report_pages/vix_points_card.py, quotes = oi_chain_eod
od_full (16:28 every evening), VIX = vix_data. No clean quotes that night = the four old cards still go out.
2026-12-22 FIX: tonight's SPX close reaches equity_bars only later at night, so the 19:05 run dropped today without a word
and posted the session before again. Closes now come from the house order (positions/book_data.close_on) when
equity_bars has no row yet, and a night whose read is not for the newest book is skipped, not posted.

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
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog

from trading_intel.timeutils import eastern_now
from trading_intel.vol import surface_read as sr
from trading_intel.vol import vix_points as vp

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "surface_read"
SOURCE = "convex_eod_set"
BOOK_TIME = time(16, 0)
TREND = 5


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
    out = {r.date: float(r.close) for r in rows if r.close is not None}
    from trading_intel.positions.book_data import close_on

    for d in days:                                   # tonight's row lands after 19:05: house close order instead
        if d not in out and (c := close_on(session, d)):
            out[d] = c
    return out


# ---------------------------------------------------------------- VIX explained (2026-12-22)
def session_days(upto: date, n: int = 12) -> list[date]:
    from trading_intel.timeutils import is_trading_session

    out, d = [], upto
    while len(out) < n:
        if is_trading_session(d):
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def load_curves(session: Any, days: list[date]) -> dict[date, vp.Curve]:  # noqa: ANN401
    """day -> 30-day curve from that close's real bid / ask (oi_chain_eod od_full; SPX = AM monthly, SPXW = PM)."""
    from sqlalchemy import select

    from trading_intel.greeks import defs
    from trading_intel.memory.models import OiChainEod as O
    from trading_intel.timeutils import session_close

    fam = {"od_full:SPX": "AM", "od_full:SPXW": "PM"}
    out = {}
    for d in days:
        ts = datetime.combine(d, session_close(d))
        q = select(O.source, O.expiry, O.strike, O.cp, O.bid_price, O.ask_price).where(
            O.symbol == "SPX", O.ts == ts, O.source.in_(list(fam)), O.expiry >= d + timedelta(days=15),
            O.expiry <= d + timedelta(days=46))
        chain: vp.Chain = defaultdict(dict)
        for src, e, k, cp, b, a in session.execute(q).all():
            chain[(e, fam[src])][(float(k), cp)] = (b, a)
        c = vp.curve(chain, ts, defs.load_rate_curve(session, d).rate) if chain else None
        if c is not None:
            out[d] = c
    return out


def load_vix(session: Any, days: list[date]) -> dict[date, float]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import VixData

    rows = session.execute(select(VixData.date, VixData.vix).where(VixData.date.in_(days))).all()
    return {r.date: float(r.vix) for r in rows if r.vix is not None}


def load_levels(session: Any, day: date, spot: float) -> list[tuple[float, str]]:  # noqa: ANN401
    """(strike, plain name), most important first, each from its owner table: dealer position lines (pos_book_daily),
    30-day walls (wall_levels), the week flip and the zero-vanna line (sd_levels). Books older than a week are not used."""
    from sqlalchemy import func, select

    from trading_intel.memory.models import SdLevel, WallLevel
    from trading_intel.memory.models_positions import PosBookDaily as B

    old, end = day - timedelta(days=6), datetime.combine(day, time(23, 59))
    out: list[tuple[float | None, str]] = []
    last = session.execute(select(func.max(B.date)).where(B.symbol == "SPX", B.date <= day, B.date >= old)).scalar()
    if last:
        g = func.sum(B.mm_gamma_usd_1pct)
        rows = session.execute(select(B.strike, g).where(B.symbol == "SPX", B.date == last, B.strike.between(0.95 * spot, 1.05 * spot))
                               .group_by(B.strike)).all()
        away = [(float(k), float(v)) for k, v in rows if v is not None and abs(float(k) / spot - 1) >= 0.0035]
        if away:
            lo, hi = min(away, key=lambda x: x[1]), max(away, key=lambda x: x[1])
            out += [(lo[0], "dealers most short")] if lo[1] < 0 else []
            out += [(hi[0], "dealers most long")] if hi[1] > 0 else []
    w = session.execute(select(WallLevel.call_wall, WallLevel.put_wall).where(
        WallLevel.symbol == "SPX", WallLevel.book == "eod", WallLevel.dte_max == 30, WallLevel.ts <= day, WallLevel.ts >= old)
        .order_by(WallLevel.ts.desc()).limit(1)).first()
    if w:
        out += [(w[0], "call wall"), (w[1], "put wall")]
    for book, col, name in (("week_n", SdLevel.gamma_flip, "flip"), ("week", SdLevel.vanna_zero, "zero-vanna line")):
        v = session.execute(select(col).where(SdLevel.symbol == "SPX", SdLevel.book == book, SdLevel.ts <= end,
                                              SdLevel.ts >= datetime.combine(old, time(0)), col.is_not(None))
                            .order_by(SdLevel.ts.desc()).limit(1)).scalar()
        out.append((round(v / 5) * 5 if v else None, name))
    return [(float(k), n) for k, n in out if k]


def vix_part(session: Any, day: date) -> dict[str, Any] | None:  # noqa: ANN401
    """Payload for the two VIX cards; None (with a printed reason) must never stop the surface read."""
    try:
        days = session_days(day, vp.HIST + 8)
        curves, closes = load_curves(session, days), load_closes(session, days)
        try:
            levels = load_levels(session, day, closes[day]) if day in closes else []
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            log.warning("surface_read.levels_failed", day=day.isoformat(), error=f"{type(exc).__name__}: {exc}"[:200])
            levels = []
        p = vp.build(curves, closes, load_vix(session, days), day, levels=levels)
        if p is None:
            print(f"surface_read: no VIX cards for {day} (clean curves on {len(curves)} of {len(days)} sessions)")
        return p
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        log.warning("surface_read.vix_part_failed", day=day.isoformat(), error=f"{type(exc).__name__}: {exc}"[:200])
        print(f"surface_read: VIX cards failed ({type(exc).__name__}) - the surface read goes out without them")
        return None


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
        if p is not None and p["day"] != days[-1].isoformat():
            print(f"surface_read: only {p['day']} can be read, not {days[-1]} (no SPX close or book yet) - not posted")
            return None
        if p is not None:
            p["vix_points"] = vix_part(s, days[-1])
    if p is None:
        print(f"surface_read: not enough clean data for {days[-1]} - skipped")
        return None
    print(summary(p))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"surface_read_{p['day']}.json").write_text(json.dumps(p, default=str, indent=1), encoding="utf-8")
    from trading_intel.report_pages.surface_read_card import discord_text, write_cards

    _, pngs = write_cards(p, OUT)
    text = discord_text(p)
    if p["vix_points"]:
        from trading_intel.report_pages import vix_points_card as vc

        first, notes = vc.write(p["vix_points"], OUT)
        pngs = [*first, *pngs]
        text = vc.text(p["vix_points"]) + "\n\n" + text
        for n in notes:
            print(f"surface_read: {n}")
    if not args.no_discord:
        from trading_intel.posts.deliver import send

        ok = send("surface_read", text, pngs, settings=settings)
        print(f"surface_read: {'sent' if ok else 'sending FAILED'} ({len(pngs)} cards)")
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
