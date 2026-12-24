"""House gamma flip reader (2026-12-16, one-read conflict 1).

The problem it fixes: three pages showed three "gamma flips" for the same close - Safety + market read 7,266
(gex_rolling's old flip_point, the one the 12/13 old-vs-standard test found misses 58 of 162 flips and lands up to
~700 pts off), the auction desk flip 7,021, and the map's 0DTE flip 6,984. The house definition (defs.py D6:
official crossing inside 3 expected moves) is written every minute by sd_live.py to sd_levels. This module is the
ONE reader of it for end-of-day pages: the last cash-session row (before 16:00, while today's 0DTE still counts),
(13:00 on a half day, 2026-12-23), book "all" for the regime, book "0dte" beside it. Falls back to None so a caller can label its own fallback.
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from trading_intel.timeutils import session_close


def house_levels_at_close(session: Any, symbol: str = "SPX", day: date | None = None) -> dict[str, Any] | None:  # noqa: ANN401
    """{"flip", "flip_0dte", "gex_at_spot_bn", "spot", "edge", "ts", "source"} from sd_levels, or None."""
    from sqlalchemy import select

    from trading_intel.memory.models import SdLevel

    q = select(SdLevel.ts).where(SdLevel.symbol == symbol, SdLevel.book == "all", SdLevel.gamma_flip.is_not(None))
    if day is not None:
        q = q.where(SdLevel.ts < datetime.combine(day, session_close(day)))
    ts = None
    for (t,) in session.execute(q.order_by(SdLevel.ts.desc()).limit(400)).all():
        if t.time() < session_close(t.date()):
            ts = t
            break
    if ts is None:
        return None
    rows = {r.book: r for r in session.execute(select(SdLevel).where(SdLevel.symbol == symbol, SdLevel.ts == ts)).scalars()}
    a = rows.get("all")
    if a is None:
        return None
    z = rows.get("0dte")
    return {"flip": a.gamma_flip, "flip_0dte": getattr(z, "gamma_flip", None), "gex_at_spot_bn": a.gex_at_spot_bn,
            "spot": a.spot, "edge": a.flip_edge, "vanna_zero": a.vanna_zero, "ts": ts.isoformat(timespec="minutes"),
            "source": "house flip (defs D6, sd_levels book all, last cash-session minute)"}


def house_levels_at(session: Any, symbol: str, at: datetime) -> dict[str, Any] | None:  # noqa: ANN401
    """2026-12-17 (day plan): the same sd_levels row as above but for the latest minute at or before ``at`` (intraday
    reads - the 09:45 card and the 12:00 / 14:00 plan posts). {"flip", "flip_0dte", "spot", "ts"} or None."""
    from sqlalchemy import select

    from trading_intel.memory.models import SdLevel

    q = select(SdLevel.ts).where(SdLevel.symbol == symbol, SdLevel.book == "all", SdLevel.ts <= at,
                                 SdLevel.ts >= datetime.combine(at.date(), time(9, 30)))
    ts = session.execute(q.order_by(SdLevel.ts.desc()).limit(1)).scalar()
    if ts is None:
        return None
    rows = {r.book: r for r in session.execute(select(SdLevel).where(SdLevel.symbol == symbol, SdLevel.ts == ts)).scalars()}
    a, z = rows.get("all"), rows.get("0dte")
    return {"flip": getattr(a, "gamma_flip", None), "flip_0dte": getattr(z, "gamma_flip", None),
            "spot": getattr(a, "spot", None), "ts": ts.isoformat(timespec="minutes")}
