"""Yahoo's closing quote for Cboe indexes (2026-12-24): the same-day BACKUP behind FMP, nothing else.

Mithil 12/24 01:17 yes, after 12/23 ended with no VIX. Cboe refuses the live quote and posts its file overnight, so on the
evening itself FMP was the only source. Tested 12/24 against Cboe's official closes, 2 years: VVIX, VIX9D, VIX3M, VIX6M and
VIX1D equal on every day. VIX's DAILY BARS were off on 5 days (they mix in the overnight session), so only the
time-stamped quote is used: it must be from ``day``, between the close and 30 minutes after it. Next run,
``vix_snapshot.settle_history`` replaces it with Cboe's official close anyway.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import structlog

from trading_intel.timeutils import EASTERN, session_close

log = structlog.get_logger(__name__)
URL = "https://query1.finance.yahoo.com/v8/finance/chart/%5E{name}?range=5d&interval=1d"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) trading-intel"}
AFTER = timedelta(minutes=30)


def closing_quote(payload: Any, day: date) -> float | None:  # noqa: ANN401
    """The quote in Yahoo's answer when it is ``day``'s closing one, else None."""
    try:
        m = payload["chart"]["result"][0]["meta"]
        at = datetime.fromtimestamp(float(m["regularMarketTime"]), EASTERN).replace(tzinfo=None)
        price = float(m["regularMarketPrice"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    shut = datetime.combine(day, session_close(day))
    return price if price > 0 and shut <= at <= shut + AFTER else None


def close(name: str, day: date, *, client: Any = None) -> float | None:  # noqa: ANN401
    """Close of index ``name`` ("VIX", "VVIX", ...) for ``day``; None on any failure or a quote from another time."""
    try:
        if client is None:
            import httpx as client
        r = client.get(URL.format(name=name), headers=HEADERS, timeout=15.0, follow_redirects=True)
        r.raise_for_status()
        return closing_quote(r.json(), day)
    except Exception as exc:  # noqa: BLE001 - a backup never kills the caller
        log.warning("yahoo_index.failed", name=name, error=str(exc)[:120])
        return None


def behind(first: Callable[[str, date], float | None] | None,
           backup: Callable[[str, date], float | None] = close) -> Callable[[str, date], float | None]:
    """``first`` (FMP), and Yahoo only when it fails or has nothing."""
    def both(name: str, day: date) -> float | None:
        v = None
        if first is not None:
            try:
                v = first(name, day)
            except Exception as exc:  # noqa: BLE001
                log.warning("vix_snapshot.fmp_failed", name=name, error=str(exc)[:120])
        if v is None:
            v = backup(name, day)
            log.warning("vix_snapshot.asked_yahoo", name=name, date=day.isoformat(), value=v)
        return v
    return both
