"""Time helpers — consistent Eastern-Time stamping across collectors.

Collectors must stamp rows in US/Eastern (the market's trading timezone)
*regardless* of the host machine's clock. Previously they used ``datetime.now()``
(naive local time), so a collector running on a UTC box stamped UTC — which made
intraday charts start at the wrong hour and broke the market-hours guard. Using
``eastern_now()`` everywhere fixes both: stored timestamps are always wall-clock
Eastern, and the dashboard (which treats stored naive times as Eastern) renders
them correctly with no per-chart conversion.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from datetime import time as dtime
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")


def eastern_now() -> datetime:
    """Current wall-clock time in US/Eastern, as a naive ``datetime``.

    Naive (no tzinfo) so it drops straight into the existing naive ``DateTime``
    columns and the ``is_market_hours`` / floor-to-slot logic, but its value is
    always Eastern no matter what timezone the host runs in.
    """
    return datetime.now(EASTERN).replace(tzinfo=None)


def eastern_today() -> date:
    """Today's date in US/Eastern (the session date), whatever the host's timezone.

    Use this instead of ``date.today()``: NAS containers run UTC, so after 19:00 ET
    (20:00 in summer) ``date.today()`` there is already tomorrow (2026-11-19 audit).
    """
    return eastern_now().date()


#: 2026-10-22: every Convex chain pull starts at the FRONT expiry (clients.convex).
#: Series built from chains (single-name GEX/DEX, walls, the AM index book's straddle,
#: OI totals) step on this day because more contracts are counted, not because the
#: market moved. Day-over-day readers compare only days on the same side of it.
FRONT_EXPIRY_SINCE = date(2026, 10, 22)


def _as_day(x: object) -> date:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return date.fromisoformat(str(x)[:10])


def same_front_basis(a: object, b: object) -> bool:
    """True when two days are on the same side of ``FRONT_EXPIRY_SINCE`` (comparable)."""
    return (_as_day(a) >= FRONT_EXPIRY_SINCE) == (_as_day(b) >= FRONT_EXPIRY_SINCE)


_RTH_OPEN = dtime(9, 30)
_RTH_CLOSE = dtime(16, 0)
_SAME_DAY_GONE = dtime(16, 15)  # PM-settled same-day options have expired by now (normal day)
_YEAR_S = 365.0 * 24 * 3600

#: 2026-12-12 (single-definition stage 0, rebuilt from the 12/11 audit fix): THE early-close list.
#: 13:00 ET cash close; PM options stop trading then. Source: Cboe U.S. Options hours (read 2026-11-08).
#: scripts/cvxmap/market_cal.py keeps its own copy for the cockpit container (no trading_intel there);
#: tests/test_calendar_one_list.py keeps the two equal. Extend each year with the holiday list below.
EARLY_CLOSE: dict[date, tuple[int, int]] = {
    date(2026, 11, 27): (13, 0),
    date(2026, 12, 24): (13, 0),
    date(2027, 11, 26): (13, 0),
}


def session_close(d: date) -> dtime:
    """Cash close of session ``d``: 16:00 ET, 13:00 on an early-close day."""
    h, m = EARLY_CLOSE.get(_as_day(d), (16, 0))
    return dtime(h, m)


def session_close_min(d: date) -> int:
    """``session_close`` as minutes after midnight ET (960 normally, 780 on a half day)."""
    t = session_close(d)
    return t.hour * 60 + t.minute


def _gone(d: date) -> dtime:
    """15 minutes after the session close: same-day PM options have settled by then."""
    m = session_close_min(d) + 15
    return dtime(m // 60, m % 60)


def minutes_to_close(now: datetime | None = None) -> int:
    """Minutes from ``now`` (Eastern, naive) to that day's session close, floored at 1."""
    now = now or eastern_now()
    return max(session_close_min(now.date()) - (now.hour * 60 + now.minute), 1)


def same_day_expired(book_day: date, now: datetime | None = None) -> bool:
    """True once a chain snapshot taken on ``book_day`` holds an EXPIRED same-day expiry.

    The 08:35 index chain carries today's expiry (dte 0). From 16:15 ET that day those
    contracts are settled, so reads of TODAY's snapshot must start at dte 1. Older
    snapshots are as-of books and keep their dte-0 rows.
    """
    now = now or eastern_now()
    return book_day == now.date() and now.time() >= _gone(book_day)


def same_day_settled(book_day: date, now: datetime | None = None) -> bool:
    """True once the session of ``book_day`` has closed (16:15 ET that day, or any later time).

    Unlike ``same_day_expired`` this does NOT keep an older book as-of: a Friday book
    read on Sunday holds a Friday expiry that settled at Friday's close. Readers of the
    LATEST book use this. 2026-10-29 fix: the Friday 10/23 SPX book kept its expired
    10/23 contracts all weekend (a fake 7650 "magnet", a 44-point straddle at 26.6% IV,
    and −21.7 of the −73.7 $B/1% gamma at spot).
    """
    now = now or eastern_now()
    return now >= datetime.combine(book_day, _gone(book_day))


def live_expiry_floor(book_day: date, now: datetime | None = None) -> date:
    """Earliest expiry still alive in a chain book stamped ``book_day``.

    ``book_day`` while that session is still open (the 08:35 morning book), else
    ``book_day + 1`` — the book's own same-day expiry has settled.
    """
    return book_day + timedelta(days=1) if same_day_settled(book_day, now) else book_day


def same_day_years(book_day: date, now: datetime | None = None) -> float:
    """Years left for an option expiring at the session close of ``book_day`` (the dte-0 leg).

    The close is 16:00 ET, 13:00 on an early-close day (``session_close``; 2026-12-12 fix - it
    was 16:00 every day, so on 12/24 the 0DTE leg kept 3 phantom hours).

    Live (``book_day`` is today, before the close): the real time from now, or from the
    09:30 open if earlier, to 16:00. The morning OI book's 0DTE gamma therefore sharpens
    through the day the way the vendor's live map does. As-of reads of an older book
    use a full 6.5-hour session. Never below one hour.
    """
    now = now or eastern_now()
    close = session_close(book_day)
    if book_day == now.date() and now.time() < close:
        start = max(now, datetime.combine(book_day, _RTH_OPEN))
        secs = (datetime.combine(book_day, close) - start).total_seconds()
    else:
        secs = (datetime.combine(book_day, close) - datetime.combine(book_day, _RTH_OPEN)).total_seconds()
    return max(secs, 3600.0) / _YEAR_S


_US_MARKET_HOLIDAYS_2026 = frozenset({
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
})
# NYSE full-day closures. Extend each year (the Norseman clock/week-close logic
# and every per-session collector gate read this). 2025 kept for replays.
_US_MARKET_HOLIDAYS = frozenset({
    "2025-01-01", "2025-01-09", "2025-01-20", "2025-02-17", "2025-04-18", "2025-05-26",
    "2025-06-19", "2025-07-04", "2025-09-01", "2025-11-27", "2025-12-25",
    *_US_MARKET_HOLIDAYS_2026,
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
})


def is_trading_session(d=None) -> bool:
    """True when ``d`` (default: today, Eastern) is a US equity trading session.

    Collectors that write one row per session MUST gate on this. Without it a
    weekend run re-reads the vendor's stale Friday values and banks them as a
    new session, which for a CUMULATIVE series is not a duplicate row but a
    permanent corruption: the 2026 breadth A-D line was walked down ~190 points
    every Saturday and Sunday before this gate existed.
    """
    d = d or eastern_now().date()
    if d.weekday() >= 5:
        return False
    return d.isoformat() not in _US_MARKET_HOLIDAYS


def is_bar_day(symbol: str, d: date) -> bool:
    """May ``symbol`` have a daily bar dated ``d``? Never on a weekend; on a US holiday only for Toronto names (TSX, *.TO).

    2026-12-23: FMP sent a Sunday 12/06 bar for 31 stocks, weekend bars for a money fund (AGPXX) and a crypto coin
    (USDE). One stray day blanked every 50-day average for 50 rows and froze ``equity_stages`` at 11/27.
    """
    if d.weekday() >= 5:
        return False
    s = symbol.upper()
    return is_trading_session(d) or s == "TSX" or s.endswith(".TO")
