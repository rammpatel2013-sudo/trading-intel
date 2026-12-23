"""Scheduled job (EOD): the volatility-richness scan.

Ranks each watchlist name's IV richness vs a *forward* RV forecast and writes one
``vol_richness`` row per (symbol, trading-day, horizon). Reads STORED data only —
no Convex / vendor call (so it is rule-1 safe and needs no ``OptionsDataSource``):

- ATM IV and skew @30 / @60 — from THE owner, ``compass_daily`` (jobs/house_vol.py, 2026-12-22). Before that this
  job read the three nearest expiries of the previous day's chain and called them 30 and 60 days.
- forward RV @30 / @60 — HAR-RV (EWMA fallback) off the ``quotes_daily`` close
  series (``prices.forecast_vol``).
- standardization — the name's own trailing ``vol_richness`` history
  (``vrp_pctile`` / ``iv_rank``); cold until enough history accrues.
- regime gate — the latest ``vix_data`` level drives the mandatory VEGA/VIX
  tail-risk overlay (``vol.term_skew``): rich/short-vol reads are gated OFF in
  stress (> 32).

Idempotent: ``INSERT ... ON CONFLICT (symbol, ts, horizon_dte) DO UPDATE`` with
``ts`` the trading day, so a same-day re-run refreshes rather than duplicates
(CLAUDE.md rule 5). Descriptor only — emits no signals (FlashAlpha rule 4); the
promotion to a ``strategies/`` SignalGenerator happens only after the backtest.

Manual run:
    python -m trading_intel.scheduler.jobs.vol_richness
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pandas as pd
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.memory.models import QuoteDaily, Ticker, VixData, VolRichness
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.prices.forecast_vol import forecast_vol
from trading_intel.timeutils import eastern_now
from trading_intel.vol.richness import (
    RichnessInputs,
    build_richness_row,
)
from trading_intel.vol.term_skew import build_regime_gate, gated_label, term_slope
from trading_intel.watchlist import effective_symbols

log = structlog.get_logger(__name__)

#: Locked horizons (calendar days): 30d headline, 60d (~VIX3M) confirmation.
HORIZONS: tuple[int, ...] = (30, 60)
_UQ_COLS = ["symbol", "ts", "horizon_dte"]
_UPDATE_COLS = (
    "iv_atm", "fcst_rv", "vrp_pts", "vrp_pctile", "iv_rank",
    "term_slope", "skew_25d", "regime_zone", "richness_score", "label",
)


# ── Stored-data readers ────────────────────────────────────────────────


def _close_series(session: Session, symbol: str) -> pd.Series:
    """Daily close series for ``symbol`` (oldest first). Empty if none stored."""
    rows = session.execute(
        select(QuoteDaily.close)
        .where(QuoteDaily.symbol == symbol, QuoteDaily.close.is_not(None))
        .order_by(QuoteDaily.date.asc())
    ).all()
    return pd.Series([float(r[0]) for r in rows], dtype=float)


OWNER_COLS = {30: ("iv30", "skew25"), 60: ("iv60", "skew25_60")}


def _owner_today(session: Session, symbols: list[str], day: date) -> dict[str, dict[str, float | None]]:
    """IV and skew of ``day`` from THE owner (compass_daily). A name without a row for the day is simply absent."""
    cd = CompassDaily
    rows = session.execute(select(cd.symbol, cd.iv30, cd.iv60, cd.skew25, cd.skew25_60).where(
        cd.symbol.in_(symbols), cd.date == day)).all()
    return {r[0]: dict(zip(("iv30", "iv60", "skew25", "skew25_60"), r[1:], strict=True)) for r in rows}


def _history(session: Session, symbol: str, horizon: int, *, before: date) -> tuple[list[float], list[float]]:
    """Trailing (iv_atm, vrp_pts) for the name/horizon, prior to ``before``.

    2026-12-22: IV comes from the owner's history, not from this table's own past rows - those held a few-day IV of the
    PRIOR day under a 30 / 60-day name. The realized-vol forecast of each past day is this table's own and is kept.
    """
    col = getattr(CompassDaily, OWNER_COLS[horizon][0])
    iv = dict(session.execute(select(CompassDaily.date, col).where(
        CompassDaily.symbol == symbol, CompassDaily.date < before, CompassDaily.date >= before - timedelta(days=365),
        col.is_not(None))).all())
    rv = session.execute(select(VolRichness.ts, VolRichness.fcst_rv).where(
        VolRichness.symbol == symbol, VolRichness.horizon_dte == horizon, VolRichness.ts < before,
        VolRichness.fcst_rv.is_not(None))).all()
    return [float(iv[d]) for d in sorted(iv)], [float(iv[d]) - float(f) for d, f in sorted(rv) if d in iv]


def _latest_vix(session: Session) -> float | None:
    """Most recent stored VIX level (for the regime gate)."""
    val = session.execute(
        select(VixData.vix)
        .where(VixData.vix.is_not(None))
        .order_by(VixData.date.desc())
        .limit(1)
    ).scalar_one_or_none()
    return float(val) if val is not None else None


# ── Row assembly (pure given the session reads) ────────────────────────


def build_rows(
    session: Session,
    settings: Settings,
    *,
    as_of: date | None = None,
    symbols: list[str] | None = None,
) -> list[dict]:
    """Compute the day's ``vol_richness`` rows from stored data (no upsert)."""
    as_of = as_of or eastern_now().date()
    symbols = symbols or effective_symbols(session, settings)
    gate = build_regime_gate(_latest_vix(session))

    records: list[dict] = []
    owner = _owner_today(session, list(symbols), as_of)
    for symbol in symbols:
        own = owner.get(symbol)
        if own is None:
            continue                                         # no IV stored for this day: no row, never an old chain's
        iv_by_h = {h: own[OWNER_COLS[h][0]] for h in HORIZONS}
        # Single per-name calendar slope (iv_60 - iv_30), shared across rows.
        slope = term_slope(iv_by_h.get(30), iv_by_h.get(60))

        forecasts = forecast_vol(_close_series(session, symbol), horizons=HORIZONS)

        for h in HORIZONS:
            iv_atm = iv_by_h.get(h)
            if iv_atm is None:
                continue
            vf = forecasts.get(h)
            fcst = None
            if vf is not None:
                fcst = vf.har_rv if vf.har_rv is not None else vf.ewma_rv
            if fcst is None:
                continue  # no forward-RV forecast → no VRP to record

            iv_hist, vrp_hist = _history(session, symbol, h, before=as_of)
            row = build_richness_row(
                RichnessInputs(
                    symbol=symbol,
                    horizon_dte=h,
                    iv_atm=iv_atm,
                    forecast_rv=fcst,
                    iv_history=iv_hist,
                    vrp_history=vrp_hist,
                )
            )
            records.append(
                {
                    "symbol": row.symbol,
                    "ts": as_of,
                    "horizon_dte": h,
                    "iv_atm": row.iv_atm,
                    "fcst_rv": row.forecast_rv,
                    "vrp_pts": row.vrp_pts,
                    "vrp_pctile": row.vrp_pctile,
                    "iv_rank": row.iv_rank,
                    "term_slope": slope,
                    "skew_25d": own[OWNER_COLS[h][1]],
                    "regime_zone": gate.zone,
                    "richness_score": row.richness_score,
                    "label": gated_label(row.label, gate)[:64],
                }
            )
    return records


def _upsert(session: Session, records: list[dict]) -> None:
    """Idempotent upsert into ``vol_richness`` (refresh on the natural key)."""
    if not records:
        return
    session.execute(pg_insert(Ticker).values([{"symbol": s, "is_active": True} for s in sorted({r["symbol"] for r in records})])
                    .on_conflict_do_nothing(index_elements=["symbol"]))      # a new watchlist name never stops the rest
    stmt = pg_insert(VolRichness).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=_UQ_COLS,
        set_={c: stmt.excluded[c] for c in _UPDATE_COLS},
    )
    session.execute(stmt)


def run(
    session: Session,
    *,
    settings: Settings | None = None,
    symbols: list[str] | None = None,
    as_of: date | None = None,
) -> None:
    """Build today's vol-richness rows and upsert them into ``vol_richness``."""
    settings = settings or get_settings()
    correlation_id = uuid.uuid4().hex
    bound = log.bind(correlation_id=correlation_id, job="vol_richness")

    as_of = as_of or eastern_now().date()
    records = build_rows(session, settings, as_of=as_of, symbols=symbols)
    _upsert(session, records)
    session.commit()

    n_symbols = len({r["symbol"] for r in records})
    bound.info(
        "vol_richness.done", as_of=as_of.isoformat(), rows=len(records), symbols=n_symbols
    )


def main() -> None:
    """Manual entrypoint: wire Settings -> session, run once (no vendor client)."""
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        run(session, settings=settings)


if __name__ == "__main__":
    main()
