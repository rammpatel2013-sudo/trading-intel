"""book_spot.py - created 2026-11-14. The ONE place that picks the spot belonging to an options book.

Why (2026-11-14 audit): ``oi_chain_eod`` stamps every book at 00:00 of its day (a same-day re-run must not
duplicate rows). The 11/12 close-odds fix read that stamp as a clock time ("last spot at or before the book
+ 30 min"), so every END-OF-DAY book was priced at the PREVIOUS session's close (11/13: 7,592 instead of
7,561). Rule: never derive a spot from a book's ``ts`` with a clock offset. Ask this module.

Two kinds of book share the 00:00 stamp:
  - EOD book (source ``convex_eod`` / ``convex_eod_set``, written ~17:15): positions + IVs at that day's
    close -> the last convex spot ON that day.
  - AM book (source ``convex_am`` / ``convex_am_set``, written ~08:35 by index_walls_am, replaced by the EOD
    book that evening): pre-open IVs -> the last convex spot BEFORE that day's 09:30 open (= prior close).
Anything else (old ``convex`` rows) is treated as an EOD book.

2026-11-21: SPX also gets a closing book (``convex_eod`` / ``convex_eod_set``, from the oi_chain_eod SPX full
pull) stamped 16:00 of the day instead of 00:00 - its 08:35 book keeps the 00:00 stamp, so the two never share a
``ts``. Same rule applies: EOD book -> last spot on that day.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.memory.models import GreeksSnapshot, OiChainEod

RTH_OPEN = time(9, 30)


def book_kind(session: Session, symbol: str, ts: datetime) -> str:
    """'eod' or 'am' for the book stamped ``ts`` (EOD wins when both are present)."""
    srcs = set(session.execute(
        select(OiChainEod.source).where(OiChainEod.symbol == symbol.upper(), OiChainEod.ts == ts).distinct()
    ).scalars().all())
    if any(str(s).startswith("convex_am") for s in srcs) and not any(
            str(s).startswith("convex_eod") for s in srcs):
        return "am"
    return "eod"


# 2026-12-21 (Mithil 20:10 "audit to make sure this kind of problem we don't have anywhere"): ONE rule for the price
# that goes with stored options. "The newest greeks_snapshots spot" was wrong three ways: before 18:10 the newest index
# row is the 09:45 pull (12/17: 7,092 against a 7,194 close); before 19:05 a stock's newest row is YESTERDAY's; and the
# evening rows of SPY / QQQ / stocks carry the after-hours price (12/17 QQQ 661 against 667), while option quotes stop
# at the close. So: a finished session = its close (close_price); during the session = the newest stored minute.
LIVE_SYMS = ("SPX", "SPY", "QQQ")          # priced every minute into sd_levels by the minute engine
# the minute the close is read at: SPX settles 16:00; SPY / QQQ options (and their quotes) run to 16:15
CLOSE_FROM, CLOSE_TO = time(16, 0), {"SPX": time(16, 5), "SPY": time(16, 14), "QQQ": time(16, 14)}


def _try(session: Session, fn: Any) -> Any:  # noqa: ANN401
    """A missing table must not take a price lookup down."""
    from sqlalchemy.exc import SQLAlchemyError

    try:
        with session.begin_nested():
            return fn()
    except SQLAlchemyError:
        return None


def _minute(session: Session, sym: str, lo: datetime, hi: datetime) -> tuple[float, datetime] | None:
    """Newest price the minute engine stored in [lo, hi] (index symbols only)."""
    from trading_intel.memory.models import SdLevel as L

    if sym not in LIVE_SYMS:
        return None
    x = _try(session, lambda: session.execute(
        select(L.spot, L.ts).where(L.symbol == sym, L.book == "all", L.spot.isnot(None), L.ts >= lo, L.ts <= hi)
        .order_by(L.ts.desc()).limit(1)).first())
    return (float(x[0]), x[1]) if x else None


def close_price(session: Session, symbol: str, day: date) -> tuple[float, datetime] | None:
    """The price ``day``'s closing option quotes belong to, or None when that close is not stored (yet)."""
    from trading_intel.memory.models import QuoteDaily

    sym = symbol.upper()
    got = _minute(session, sym, datetime.combine(day, CLOSE_FROM), datetime.combine(day, CLOSE_TO.get(sym, CLOSE_FROM)))
    if got:
        return got
    c = _try(session, lambda: session.execute(
        select(QuoteDaily.close).where(QuoteDaily.symbol == sym, QuoteDaily.date == day)).scalar())
    return (float(c), datetime.combine(day, CLOSE_FROM)) if c else None


def _naive(ts: datetime) -> datetime:
    return ts.replace(tzinfo=None)


def _snapshot(session: Session, sym: str, lo: datetime | None, hi: datetime) -> tuple[float, datetime] | None:
    q = select(GreeksSnapshot.spot, GreeksSnapshot.ts).where(
        GreeksSnapshot.symbol == sym, GreeksSnapshot.source == "convex",
        GreeksSnapshot.spot.isnot(None), GreeksSnapshot.ts < hi)
    if lo is not None:
        q = q.where(GreeksSnapshot.ts >= lo)
    row = session.execute(q.order_by(GreeksSnapshot.ts.desc()).limit(1)).first()
    return (float(row[0]), _naive(row[1])) if row and row[0] is not None else None


def _newest_quote_day(session: Session, sym: str, last: date) -> date | None:
    from trading_intel.memory.models import QuoteDaily

    return _try(session, lambda: session.execute(
        select(QuoteDaily.date).where(QuoteDaily.symbol == sym, QuoteDaily.date <= last, QuoteDaily.close.isnot(None))
        .order_by(QuoteDaily.date.desc()).limit(1)).scalar())


def latest_price(session: Session, symbol: str, as_of: date | None = None,
                 before: datetime | None = None) -> tuple[float, datetime] | None:
    """THE newest stored price of ``symbol`` (on / before ``as_of``, or earlier than ``before``): (price, its time).
    A finished session gives its close, never the after-hours print; inside a session the newest stored minute."""
    sym = symbol.upper()
    hi = before or datetime.combine((as_of or date(9998, 1, 1)) + timedelta(days=1), time.min)
    snap = _snapshot(session, sym, None, hi)
    days = {d for d in (snap[1].date() if snap else None, _newest_quote_day(session, sym, (hi - timedelta(hours=16, seconds=1)).date())) if d}
    if sym in LIVE_SYMS:
        m = _minute(session, sym, datetime.combine(max(days), time.min) if days else datetime.min, hi - timedelta(seconds=1))
        if m and _naive(m[1]).time() >= RTH_OPEN:            # the engine starts 09:10: a pre-market price is not a session price
            days.add(_naive(m[1]).date())
    for d in sorted(days, reverse=True):
        if hi > datetime.combine(d, CLOSE_FROM):
            c = close_price(session, sym, d)
            if c and c[1] < hi:
                return c[0], _naive(c[1])
        lo = datetime.combine(d, time.min)
        got = [x for x in (_snapshot(session, sym, lo, min(hi, lo + timedelta(days=1))),
                           _minute(session, sym, datetime.combine(d, RTH_OPEN), min(hi - timedelta(seconds=1), lo + timedelta(days=1)))) if x]
        if got:
            best = max(got, key=lambda x: _naive(x[1]))
            return best[0], _naive(best[1])
    return snap


def _last_spot(session: Session, symbol: str, lo: datetime | None, hi: datetime) -> tuple[float, datetime] | None:
    got = latest_price(session, symbol, before=hi)
    return got if got and (lo is None or got[1] >= lo) else None


def book_spot(session: Session, symbol: str, ts: datetime) -> dict[str, Any] | None:
    """Spot that belongs to the book stamped ``ts``: ``{"spot", "spot_ts", "kind", "rule", "matches_book"}``.

    ``matches_book`` is False when the right spot was missing (collector gap) and an older one had to be
    used - callers must show that, not hide it."""
    day: date = ts.date()
    kind = book_kind(session, symbol, ts)
    start = datetime.combine(day, time.min)
    if kind == "am":
        got = _last_spot(session, symbol, None, datetime.combine(day, RTH_OPEN))
        rule = "AM book: last spot before that day's 09:30 open (prior close)"
        same = got is not None and got[1].date() < day
    else:
        got = _last_spot(session, symbol, start, start + timedelta(days=1))
        rule = "EOD book: last spot on the book's own day"
        same = got is not None and got[1].time() >= time(13, 0)      # a morning pull is not that day's close
        if got is None:
            got = _last_spot(session, symbol, None, start)
            rule = "EOD book: NO spot on the book's day - fell back to the last earlier spot"
            same = False
    if got is None:
        return None
    return {"spot": got[0], "spot_ts": got[1].isoformat(timespec="minutes"), "kind": kind, "rule": rule,
            "matches_book": bool(same)}
