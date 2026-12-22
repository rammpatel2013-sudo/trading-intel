"""One name's option prints from our own tape table (2026-12-21).

Convex's time-and-sales endpoint IGNORES its symbol field and answers with the whole market (first seen
11/19, confirmed 12/21: asking for QNT, NVDA or nothing returned the same SPX rows). So a read for one name
comes from ``tas_prints``, which the capture job fills from the market-wide tape. The frame has the same columns as
``ConvexClient.time_and_sales``. Read only; descriptive, never a signal (rule 4).
"""

from __future__ import annotations

from datetime import date

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.flow.roots import root_family
from trading_intel.memory.models import TasPrint

COLUMNS = ("time", "root", "opt_kind", "strike", "expiration", "price", "size", "premium",
           "aggressor_side", "iv", "delta", "spot", "spread_leg", "quote_loc")
_KIND = {"C": "call", "P": "put"}


def session_of(session: Session, symbol: str, day: int = 0) -> date | None:
    """The name's newest session with prints on file (``day=0``), the one before it (``day=1``), ..."""
    roots = root_family(symbol)
    got: date | None = None
    for _ in range(max(0, int(day)) + 1):
        q = select(func.max(TasPrint.trade_date)).where(TasPrint.root.in_(roots))
        if got is not None:
            q = q.where(TasPrint.trade_date < got)
        got = session.execute(q).scalar()
        if got is None:
            return None
    return got


def load_symbol_tape(session: Session, symbol: str, trade_date: date, *, limit: int = 200) -> pd.DataFrame:
    """The name's biggest prints of one session, biggest premium first (SPX includes SPXW / SPXO)."""
    p = TasPrint
    rows = session.execute(
        select(p.ts, p.root, p.cp, p.strike, p.expiry, p.price, p.size, p.notional, p.side, p.iv, p.delta,
               p.spot, p.spread_leg, p.quote_loc)
        .where(p.root.in_(root_family(symbol)), p.trade_date == trade_date)
        .order_by(p.notional.desc().nulls_last(), p.ts)
        .limit(int(limit))
    ).all()
    df = pd.DataFrame([tuple(r) for r in rows], columns=list(COLUMNS))
    if df.empty:
        return df
    df["opt_kind"] = df["opt_kind"].map(_KIND)
    df["time"] = pd.to_datetime(df["time"])
    df["expiration"] = pd.to_datetime(df["expiration"])
    # the vendor's own word for "no side"; detect_structures counts any other word as a sell
    df["aggressor_side"] = df["aggressor_side"].where(df["aggressor_side"].isin(["buy", "sell"]), "undefined")
    return df
