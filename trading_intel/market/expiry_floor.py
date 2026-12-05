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
