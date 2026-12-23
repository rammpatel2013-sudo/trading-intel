"""One place that says which stored gamma row to read for a name, and in which unit (2026-12-23).

Before: pages read ``greeks_snapshots`` source ``convex`` (strikes near the price, the nearest 3 expiries). On 12/22 that
had the opposite sign to the full chain on 138 of 682 names (NVDA +130 against +5,768). The chain bank holds every strike and
every expiry (source ``cvforge_bank``), so stocks and ETFs read the bank; a name the bank does not have keeps Convex.
Cash indexes (SPX, NDX ...) are not in the bank and keep Convex; the SPX / SPY / QQQ flip to quote is ``sd_levels``.
A series never mixes the two sources: the bank starts 2026-11-20, so a stock's series starts there.

Unit: ``greeks_snapshots.gex_total`` / ``compass_daily.gex`` / ``gex_rolling`` / ``gex_term`` are STORED as net gamma x open
interest. Everything SHOWN is dollars per 1% move = stored x spot^2 (the x100 shares and the x0.01 of a 1% move cancel).
``gex_usd`` below is the only converter; ``desk_gamma_daily`` is stored in dollars already. Descriptor only (rule 4).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE
from trading_intel.greeks.roots import INDEX_SYMBOLS
from trading_intel.memory.models import GreeksSnapshot

CONVEX = "convex"
STALE = timedelta(days=6)      # a bank that stopped this long before Convex is not the current source
UNIT = "$ per 1% move"


def gex_usd(gex: Any, spot: Any) -> float | None:  # noqa: ANN401
    """Stored net gamma x OI -> dollars dealers trade per 1% move. None when either number is missing."""
    try:
        v = float(gex) * float(spot) ** 2
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and float(spot) > 0 else None


def money(v: float | None) -> str:
    """+$105M, -$1.2B: the short text for a dollar gamma number."""
    if v is None:
        return "n/a"
    a = abs(v)
    s = f"{a / 1e9:.1f}B" if a >= 1e9 else f"{a / 1e6:.0f}M" if a >= 1e7 else f"{a / 1e6:.1f}M" if a >= 1e5 else f"{a / 1e3:.0f}K"
    return ("-" if v < 0 else "+") + "$" + s


def _naive(ts: datetime | None) -> datetime | None:
    return ts.replace(tzinfo=None) if ts is not None else None


def gamma_source(session: Session, symbol: str) -> str:
    """The ``greeks_snapshots`` source to read for ``symbol``: the full-chain bank, else Convex."""
    sym = symbol.strip().upper()
    if sym in INDEX_SYMBOLS or sym == "SPXW":
        return CONVEX

    def newest(src: str) -> datetime | None:
        return _naive(session.execute(select(func.max(GreeksSnapshot.ts)).where(
            GreeksSnapshot.symbol == sym, GreeksSnapshot.source == src)).scalar())

    bank = newest(BANK_SOURCE)
    if bank is None:
        return CONVEX
    cvx = newest(CONVEX)
    return BANK_SOURCE if cvx is None or bank >= cvx - STALE else CONVEX


def latest_row(session: Session, symbol: str) -> GreeksSnapshot | None:
    """The newest row of the right source, or None."""
    sym = symbol.strip().upper()
    return session.execute(
        select(GreeksSnapshot).where(GreeksSnapshot.symbol == sym, GreeksSnapshot.source == gamma_source(session, sym))
        .order_by(GreeksSnapshot.ts.desc()).limit(1)
    ).scalar_one_or_none()
