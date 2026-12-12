"""Cross-asset vol board - database reads and the compass_daily write (2026-12-10).

Reads owner tables only (rule 8): equity_bars (daily OHLC), compass_daily (IV30 / IV60 / skew history, incl. the
skew_history back-fill rows and option liquidity), greeks_snapshots (chain-bank closing IV when compass has no IV
that day), greeks_chain cvforge_bank (full chains for the term and skew curves), vix_data (Cboe indexes).
Writes ONLY the compass_daily xv_* columns of the board's ~19 names (alembic 0104). Descriptors only (rule 4).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE
from trading_intel.greeks.roots import plain_only

XV_COLS = ("xv_iv30", "xv_rv30", "xv_iv_pct", "xv_iv_z", "xv_spread_pct", "xv_cone", "xv_term", "xv_signal")


def load_bars(session: Session, syms: Sequence[str], since: date, day: date) -> dict[str, pd.DataFrame]:
    from trading_intel.memory.models_equity import EquityBar as B

    rows = session.execute(select(B.symbol, B.date, B.open, B.high, B.low, B.close)
                           .where(B.symbol.in_(list(syms)), B.date >= since, B.date <= day)
                           .order_by(B.symbol, B.date)).all()
    df = pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close"])
    return {s: g.drop(columns="symbol").reset_index(drop=True) for s, g in df.groupby("symbol")}


def load_iv_hist(session: Session, syms: Sequence[str], since: date, day: date) -> dict[str, pd.DataFrame]:
    """IV30 / IV60 / 25-delta skew per session. IV30 = the board's own pair-average ATM (compass_daily.xv_iv30, written
    nightly and back-filled from the stored chains since 2026-11-20), else compass iv30 (the skew_history 'hist' rows
    before that), else the chain bank's last run of the day."""
    from trading_intel.memory.models import GreeksSnapshot as G
    from trading_intel.memory.models_compass import CompassDaily as CD

    cd = pd.DataFrame(session.execute(select(CD.symbol, CD.date, func.coalesce(CD.xv_iv30, CD.iv30), CD.iv60,
                                             CD.skew25)
                                      .where(CD.symbol.in_(list(syms)), CD.date >= since, CD.date <= day)).all(),
                      columns=["symbol", "date", "iv30", "iv60", "skew25"])
    gs = pd.DataFrame(session.execute(select(G.symbol, G.ts, G.iv30, G.iv60, G.skew25_30)
                                      .where(G.source == BANK_SOURCE, G.symbol.in_(list(syms)),
                                             G.ts >= datetime.combine(since, time(0)),
                                             G.ts < datetime.combine(day + timedelta(days=1), time(0)))).all(),
                      columns=["symbol", "ts", "iv30", "iv60", "skew25"])
    if len(gs):
        gs["date"] = [t.replace(tzinfo=None).date() for t in gs["ts"]]
        gs = gs.sort_values("ts").groupby(["symbol", "date"]).last().reset_index().drop(columns="ts")
    m = pd.concat([cd.assign(pri=0), gs.assign(pri=1)], ignore_index=True)
    out = {}
    for s, g in m.groupby("symbol"):
        g = g.sort_values(["date", "pri"])
        merged = g.groupby("date")[["iv30", "iv60", "skew25"]].first().reset_index()   # first non-null per column
        out[s] = merged.dropna(subset=["iv30"], how="all").reset_index(drop=True)
    return out


def load_liquidity(session: Session, syms: Sequence[str], day: date) -> dict[str, float]:
    """20-session average options traded a day (compass_daily.opt_vol20), latest value on or before ``day``."""
    from trading_intel.memory.models_compass import CompassDaily as CD

    rows = session.execute(select(CD.symbol, CD.date, CD.opt_vol20)
                           .where(CD.symbol.in_(list(syms)), CD.date <= day, CD.date >= day - timedelta(days=10),
                                  CD.opt_vol20.is_not(None))).all()
    out: dict[str, tuple[date, float]] = {}
    for s, d, v in rows:
        if s not in out or d > out[s][0]:
            out[s] = (d, float(v))
    return {s: v for s, (_, v) in out.items()}


def chain_ts(session: Session, sym: str, on_or_before: date) -> datetime | None:
    """Latest chain-bank run for ``sym`` on or before the day (the closing run when it exists)."""
    from trading_intel.memory.models import GreeksChain as C

    return session.execute(select(func.max(C.ts)).where(
        C.source == BANK_SOURCE, C.symbol == sym,
        C.ts < datetime.combine(on_or_before + timedelta(days=1), time(0)))).scalar()


def closing_runs(session: Session, sym: str, start: date, end: date) -> list[datetime]:
    """The last chain-bank run of each day for ``sym`` (the 16:05 closing run when it exists)."""
    from trading_intel.memory.models import GreeksChain as C

    ts = session.execute(select(C.ts).where(C.source == BANK_SOURCE, C.symbol == sym,
                                            C.ts >= datetime.combine(start, time(0)),
                                            C.ts < datetime.combine(end + timedelta(days=1), time(0)))
                         .distinct()).scalars().all()
    last: dict[date, datetime] = {}
    for t in ts:
        d = t.replace(tzinfo=None).date()
        if d not in last or t > last[d]:
            last[d] = t
    return [last[d] for d in sorted(last)]


def write_own_iv(session: Session, rows: list[dict], stamp: datetime) -> int:
    """Back-fill: xv_iv30 + xv_term only, on rows (symbol, date) - never touches any other compass_daily column."""
    from trading_intel.memory.models_compass import CompassDaily as CD

    vals = [{"symbol": r["symbol"], "date": r["date"], "computed_at": stamp, "xv_iv30": r["xv_iv30"],
             "xv_term": r["xv_term"]} for r in rows if r.get("xv_iv30") is not None]
    if not vals:
        return 0
    t = CD.__table__
    for i in range(0, len(vals), 500):
        stmt = pg_insert(t).values(vals[i:i + 500])
        stmt = stmt.on_conflict_do_update(index_elements=["symbol", "date"],
                                          set_={"xv_iv30": stmt.excluded.xv_iv30, "xv_term": stmt.excluded.xv_term})
        session.execute(stmt)
    session.commit()
    return len(vals)


def load_chain(session: Session, sym: str, ts: datetime | None) -> tuple[pd.DataFrame, float | None]:
    from trading_intel.memory.models import GreeksChain as C

    if ts is None:
        return pd.DataFrame(), None
    rows = session.execute(select(C.expiry, C.strike, C.cp, C.iv, C.delta, C.oi, C.volume, C.spot, C.root)
                           .where(C.source == BANK_SOURCE, C.symbol == sym, C.ts == ts)).all()
    # 2026-12-10: plain root only (GLD also lists B1GLD, BOIL lists BOIL1 / BOIL2 - other deliverables)
    df = plain_only(pd.DataFrame(rows, columns=["expiry", "strike", "cp", "iv", "delta", "oi", "volume", "spot", "root"]),
                    sym).drop(columns="root")
    spot = float(df["spot"].dropna().median()) if len(df) and df["spot"].notna().any() else None
    return df, spot


def load_vix(session: Session, since: date, day: date) -> pd.DataFrame:
    from trading_intel.memory.models import VixData as V

    cols = ["date", "vix", "vvix", "move", "vix3m", "vix6m", "vxn", "rvx"]
    rows = session.execute(select(*(getattr(V, c) for c in cols)).where(V.date >= since, V.date <= day)
                           .order_by(V.date)).all()
    return pd.DataFrame(rows, columns=cols)


def write_compass(session: Session, day: date, cols_by_sym: dict[str, dict], stamp: datetime) -> int:
    """Upsert the xv_* columns on today's compass_daily row of each name (inserts the row if the Compass has none)."""
    from trading_intel.memory.models_compass import CompassDaily as CD

    vals = [{"symbol": s, "date": day, "computed_at": stamp, **{c: v.get(c) for c in XV_COLS}}
            for s, v in sorted(cols_by_sym.items())]
    if not vals:
        return 0
    t = CD.__table__
    stmt = pg_insert(t).values(vals)
    stmt = stmt.on_conflict_do_update(index_elements=["symbol", "date"],
                                      set_={c: stmt.excluded[c] for c in XV_COLS})
    session.execute(stmt)
    session.commit()
    return len(vals)
