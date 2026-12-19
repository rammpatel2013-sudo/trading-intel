"""First expiry a stored option book can price (2026-12-05, second guard behind the settled-greeks fix).

The SPX closing book (``oi_chain_eod`` source ``convex_eod*``, stamped 16:00) was copied from the after-close full
pull, which carried the SAME-DAY expiry with settled, junk greeks (12/04 7300P IV 19.07 vs 0.171 in the 08:35 book;
98% of same-day rows had IV > 2). oi_chain_eod now drops dte 0 from that book and alembic 0094 cleaned history; this
floor keeps every reader safe even if such a row ever comes back:
    book stamped before 16:00 (the 08:35 AM book, ts 00:00)  -> today's expiry is live, keep it
    book stamped 16:00 or later (the closing book)           -> today's expiry has settled, start tomorrow
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

CLOSE_HOUR = 16


def first_live_expiry(ts: datetime | date) -> date:
    """The earliest expiry still alive in a book stamped ``ts``."""
    if not isinstance(ts, datetime):
        return ts
    return ts.date() + timedelta(days=1) if ts.hour >= CLOSE_HOUR else ts.date()


def am_dead_through(ts: datetime | date) -> date:
    """Last expiry whose AM-settled contracts (SPX monthly / SPXO, source ``*_set``) are gone
    for the session a book stamped ``ts`` serves (2026-12-18 fix).

    AM-settled options stop trading the day before and settle at the 09:30 open, so they never
    carry a hedge in the session that starts that morning:
        closing book (16:00 or later) -> serves the NEXT trading day; that day's AM expiry is dead
        morning book (before 16:00)   -> serves its own day; that day's AM expiry is dead
    Bug it fixes: on 12/17 (close) the Dec quarterly AM monthly settling 12/18 was counted as a
    full-day expiry - tenor "1 day" bucket -23 $bn per 1% (short gamma) and the hedge-response
    front leg buying $15B on +1%, while the PM 0DTE book was long gamma above 7,154.
    """
    if not isinstance(ts, datetime):
        return ts
    if ts.hour >= CLOSE_HOUR:
        from trading_intel.tape_sessions import next_trading_day  # local: keep this module light

        return next_trading_day(ts.date())
    return ts.date()


def is_dead_am(source: str | None, expiry: date, ts: datetime | date) -> bool:
    """True for an AM-settled row (source ends with ``_set``) gone for the book's session."""
    return str(source or "").endswith("_set") and expiry <= am_dead_through(ts)
