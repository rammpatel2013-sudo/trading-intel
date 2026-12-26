"""Scheduled job (EOD): the ``swing_features`` row of each watchlist name, from our own database.

One daily row per name for the experimental swing screen: price, IV, realized vol, RSI, price against its 50-day average,
25d skew, net gamma and net delta, each with its place in the name's own last 252 sessions (today left out).

2026-12-24 (one source per number): no vendor call any more. Before, every name's chain was pulled a second time at 17:00 and
did not match the closing chain we store (NVDA 12/23 net delta -101,035 against -371,511), and RSI came from a third place.
    IV, skew, net gamma     compass_daily
    20-day realized vol     quotes_daily.rv20
    close, RSI, 50-day avg  the stored daily closes (market/prices.py), maths = prices/technicals.py
    net delta               the closing chain's totals (greeks_snapshots, same source rule as gamma: market/house_gamma.py)
Runs at the end of house_vol (about 19:10) and again after the evening compass (about 20:00), when all of these are final;
swing_signals follows the final one. The 17:00 DSM
line may stay: without ``--day`` this module only says where the work is done. A number that is not stored is blank.
Descriptive features only -- not signals (FlashAlpha rule 4). Idempotent upsert on (symbol, ts) (rule 5).

Manual run:
    python -m trading_intel.scheduler.jobs.swing_features --day 2026-12-23 [AAPL NVDA]
"""

from __future__ import annotations

import argparse
import uuid
from datetime import date, datetime, time, timedelta

import pandas as pd
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.market.house_gamma import gamma_source
from trading_intel.market.prices import closes, realized_vol_20
from trading_intel.memory.models import GreeksSnapshot, SwingFeature
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.prices import technicals
from trading_intel.timeutils import is_trading_session
from trading_intel.vol.skew import skew_percentile

log = structlog.get_logger(__name__)

# Feature -> the column its trailing-252d percentile is written to.
_PCTILE_COL = {
    "atm_iv": "atm_iv_rank_252d",
    "iv_rv": "iv_rv_pctile_252d",
    "skew_25d": "skew_pctile_252d",
    "gex": "gex_pctile_252d",
    "dex": "dex_pctile_252d",
}
_UPDATE_COLS = (
    "spot",
    "atm_iv",
    "rv20",
    "iv_rv",
    "rsi14",
    "sma50",
    "px_vs_sma50",
    "skew_25d",
    "gex",
    "dex",
    "atm_iv_rank_252d",
    "iv_rv_pctile_252d",
    "skew_pctile_252d",
    "gex_pctile_252d",
    "dex_pctile_252d",
)

OWNED = ("atm_iv", "skew_25d", "gex", "rv20", "iv_rv")      # filled from the owners, never calculated here


def owner_values(session: Session, symbols: list[str], day: date) -> dict[str, dict]:
    """30-day IV, 25-delta skew and net gamma of ``day`` from compass_daily, 20-day realized vol (quotes_daily.rv20), and
    where each sits in the name's last 252 sessions. A number the owner does not have (yet) is None, never a second guess."""
    since = day - timedelta(days=400)
    cd, rv = CompassDaily, realized_vol_20(session, symbols, since, day)
    hist: dict[str, dict[str, list[float]]] = {}
    now: dict[str, dict] = {s: {"rv20": rv.get((s, day))} for s in symbols}
    for s, d, iv, sk, gex in session.execute(select(cd.symbol, cd.date, cd.iv30, cd.skew25, cd.gex).where(
            cd.symbol.in_(symbols), cd.date >= since, cd.date <= day).order_by(cd.symbol, cd.date)):
        r = rv.get((s, d))
        vals = {"atm_iv": iv, "skew_25d": sk, "gex": gex, "iv_rv": iv / r if iv and r else None}
        if d == day:
            now[s].update(vals)
            continue
        for k, v in vals.items():
            if v is not None:
                hist.setdefault(s, {}).setdefault(k, []).append(float(v))
    for s, row in now.items():
        for k in OWNED:
            row.setdefault(k, None)
            if k in _PCTILE_COL:
                row[_PCTILE_COL[k]] = (skew_percentile(hist.get(s, {}).get(k, [])[-252:], row[k])
                                       if row[k] is not None else None)
    return now


def price_values(session: Session, symbol: str, day: date) -> dict | None:
    """Close, 14-day RSI and 50-day average of ``day`` from the stored daily closes; None when that close is not stored."""
    rows = closes(session, symbol, 300, day)["rows"]
    if not rows:
        return None
    c = pd.Series([v for _, v in rows], dtype=float)
    rsi, sma = technicals.rsi(c, 14).iloc[-1], technicals.sma(c, 50).iloc[-1]
    spot = float(c.iloc[-1])
    sma50 = float(sma) if pd.notna(sma) else None
    return {"spot": spot, "rsi14": float(rsi) if pd.notna(rsi) else None, "sma50": sma50,
            "px_vs_sma50": spot / sma50 - 1.0 if sma50 else None}


def delta_values(session: Session, symbol: str, day: date) -> dict:
    """Net dealer delta of the day's last stored chain and its place in the name's last 252 sessions (one source all along)."""
    g = GreeksSnapshot
    by_day = {ts.date(): float(v) for ts, v in session.execute(select(g.ts, g.dex_total).where(
        g.symbol == symbol, g.source == gamma_source(session, symbol), g.dex_total.is_not(None),
        g.ts >= datetime.combine(day - timedelta(days=400), time.min), g.ts < datetime.combine(day + timedelta(days=1), time.min))
        .order_by(g.ts)) if is_trading_session(ts.date())}
    now = by_day.pop(day, None)
    return {"dex": now, "dex_pctile_252d": skew_percentile(list(by_day.values())[-252:], now) if now is not None else None}


def build_rows(session: Session, symbols: list[str], day: date) -> list[dict]:
    """The ``swing_features`` rows of ``day``. A name without that day's close gets no row."""
    own = owner_values(session, symbols, day)
    return [{"symbol": s, "ts": day, **px, **own[s], **delta_values(session, s, day)}
            for s in symbols if (px := price_values(session, s, day)) is not None]


def _upsert(session: Session, records: list[dict]) -> None:
    """Idempotent upsert into ``swing_features`` (refresh on the (symbol, ts) key)."""
    if not records:
        return
    stmt = pg_insert(SwingFeature).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=["symbol", "ts"],
        set_={c: stmt.excluded[c] for c in _UPDATE_COLS},
    )
    session.execute(stmt)


def run(session: Session, day: date, *, settings: Settings | None = None, symbols: list[str] | None = None) -> int:
    """Build ``day``'s rows from the database and upsert them (safe to run again). Returns how many."""
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="swing_features", as_of=day.isoformat())
    if not is_trading_session(day):
        bound.info("swing_features.skip_no_session")            # weekends stored Friday again
        return 0
    rows = build_rows(session, symbols or list((settings or get_settings()).watchlist_symbols), day)
    _upsert(session, rows)
    session.commit()
    bound.info("swing_features.done", rows=len(rows))
    return len(rows)


def main(argv: list[str] | None = None) -> None:
    """Manual / NAS entrypoint."""
    from trading_intel.memory.db import make_session_factory

    parser = argparse.ArgumentParser(description="Daily swing feature rows from the stored numbers.")
    parser.add_argument("symbols", nargs="*", help="tickers (default: WATCHLIST from .env)")
    parser.add_argument("--day", help="the session to build, YYYY-MM-DD")
    args = parser.parse_args(argv)
    if not args.day:
        print("swing_features: built by house_vol at about 19:10 and 20:00, when the day's numbers are final. To build a day by hand: --day YYYY-MM-DD")
        return
    settings = get_settings()
    with make_session_factory(settings)() as session:
        run(session, date.fromisoformat(args.day), settings=settings, symbols=[s.upper() for s in args.symbols] or None)


if __name__ == "__main__":
    main()
