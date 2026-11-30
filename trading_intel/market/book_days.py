"""Days that have a stored option book (2026-11-30, audit item D1).

``oi_chain_eod`` holds more than one book per day for the index names: SPX at 00:00 = the 08:35 AM book
(``convex_am`` / ``convex_am_set``) AND the whole-chain copy (``cvx_full`` / ``cvx_full_set``), and at 16:00 the
closing book (``convex_eod`` / ``convex_eod_set``). "N books back" by distinct ``ts`` therefore went back only N/2
days, and a read with no source filter at 00:00 counted the AM book twice. Look back by DAY and keep to the
``convex%`` sources (``cvx_full`` is for the position ledger only).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.memory.models import OiChainEod


def book_days(session: Session, symbol: str, n: int) -> list[date]:
    """The newest ``n`` calendar days with a ``convex%`` book for ``symbol``, newest first."""
    day = func.date(OiChainEod.ts)
    rows = session.execute(
        select(day).where(OiChainEod.symbol == symbol, OiChainEod.source.like("convex%"))
        .group_by(day).order_by(day.desc()).limit(n)
    ).scalars().all()
    out = []
    for d in rows:
        if isinstance(d, datetime):
            d = d.date()
        elif isinstance(d, str):
            d = date.fromisoformat(d[:10])
        out.append(d)
    return out
