"""daily_bars - finished SPX / NDX sessions that quotes_daily does not hold yet (2026-12-21).

quotes_daily gets a session late in the evening or the next morning, so averages read before that stood one day behind
(12/21 22:54: the 20-day average showed Friday's 7,194, Monday's was 7,216). The 15-minute cash bars (bars_15m, banked
16:30) already have the session: this fills the tail from them. Read only, nothing is stored twice.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

from trading_intel.timeutils import session_close

OPEN = time(9, 30)


def finished_sessions(bars: Iterable[Mapping], after: date | None, upto: date) -> list[dict[str, Any]]:
    """Daily OHLC of every session in (after, upto] whose last 15-minute bar is there; half days count."""
    days: dict[date, list[Mapping]] = {}
    for b in bars:
        d = b["ts"].date()
        if (after is None or d > after) and d <= upto and OPEN <= b["ts"].time() < session_close(d):
            days.setdefault(d, []).append(b)
    out = []
    for d in sorted(days):
        x = sorted(days[d], key=lambda b: b["ts"])
        last = x[-1]
        if last["ts"] + timedelta(minutes=15) < datetime.combine(d, session_close(d)) or last.get("close") is None:
            continue
        op = x[0].get("open")
        out.append({"day": d, "open": float(op if op is not None else x[0]["low"]), "high": float(max(b["high"] for b in x)),
                    "low": float(min(b["low"] for b in x)), "close": float(last["close"])})
    return out


def missing_tail(session: Any, symbol: str, after: date | None, upto: date) -> list[dict[str, Any]]:  # noqa: ANN401
    """The sessions after ``after`` (last stored day) up to ``upto`` from bars_15m; [] when there is nothing to add."""
    from trading_intel.auction.context import load_bars

    if after is not None and after >= upto:
        return []
    since = datetime.combine(max(after or date.min, upto - timedelta(days=10)), time(0))
    try:
        return finished_sessions(load_bars(session, symbol, since), after, upto)
    except Exception:  # noqa: BLE001 - no 15-minute bars: the stored days alone
        session.rollback()
        return []
