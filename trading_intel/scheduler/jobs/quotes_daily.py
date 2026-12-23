"""Scheduled job: daily price history into ``quotes_daily``.

Pulls daily OHLCV for every watchlist symbol from a ``PriceDataSource``
(FMP via CVForge since the 2026-11-14 Yahoo exit), computes annualized realized vol (rv20/rv60), and upserts
one ``quotes_daily`` row per (symbol, date). Idempotent (CLAUDE.md rule 5): ``ON CONFLICT
(symbol, date) DO NOTHING`` for settled bars, so a re-run never duplicates or rewrites them;
the newest ``REFRESH_DAYS`` bars are UPDATEd (vendor bars pulled before the official close).

Used two ways:

* one-time backfill (``scripts/backfill_quotes.py``, ``period`` = ~5y);
* a daily EOD refresh (short ``period``, just enough to append the new session
  and compute its rv).

Data collection only — emits no signals/alerts (FlashAlpha rule 4).

Manual run (daily refresh window):
    python -m trading_intel.scheduler.jobs.quotes_daily
"""
from __future__ import annotations

import uuid

import pandas as pd
import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from trading_intel.clients import PriceDataSource
from trading_intel.clients.symbols import normalize_symbol
from trading_intel.config import Settings, get_settings
from trading_intel.errors import TradingIntelError
from trading_intel.memory.models import Ticker
from trading_intel.memory.models_equity import EquityBar
from trading_intel.prices.realized_vol import add_realized_vol
from trading_intel.timeutils import is_bar_day
from trading_intel.watchlist import effective_symbols

log = structlog.get_logger(__name__)

_UQ_COLS = ["symbol", "date"]
#: newest bars rewritten on every run (vendor bar taken before the official close gets corrected).
REFRESH_DAYS = 3
_PRICE_COLS = ("open", "high", "low", "close")


def _history_to_records(hist: pd.DataFrame, *, symbol: str) -> list[dict]:
    """Map a daily OHLCV history (+rv) frame to ``quotes_daily`` rows."""
    needed = {"date", "close"}
    if hist is None or hist.empty or not needed.issubset(hist.columns):
        return []
    df = add_realized_vol(hist, windows=(20, 60))
    df = df.dropna(subset=["date", "close"])
    records: list[dict] = []
    for _, row in df.iterrows():
        px = {c: pd.to_numeric(row.get(c), errors="coerce") for c in _PRICE_COLS}
        close = px["close"]
        if not pd.notna(close):
            continue
        volume = pd.to_numeric(row.get("volume"), errors="coerce")
        rv20 = pd.to_numeric(row.get("rv20"), errors="coerce")
        rv60 = pd.to_numeric(row.get("rv60"), errors="coerce")
        records.append(
            {
                "symbol": symbol,
                "date": pd.Timestamp(row["date"]).date(),
                "open": _or_close(px["open"], close),
                "high": _or_close(px["high"], close),
                "low": _or_close(px["low"], close),
                "close": float(close),
                "volume": int(volume) if pd.notna(volume) else 0,
                "rv20": float(rv20) if pd.notna(rv20) else None,
                "rv60": float(rv60) if pd.notna(rv60) else None,
            }
        )
    return records


def _or_close(value: object, close: float) -> float:
    """OHLC fallback: use ``value`` when present, else the close (e.g. index bars)."""
    num = pd.to_numeric(value, errors="coerce")
    return float(num) if pd.notna(num) else float(close)


def _ensure_tickers(session: Session, symbols: list[str]) -> None:
    """Idempotently seed parent ``tickers`` rows.

    ``quotes_daily.symbol`` has a FK to ``tickers.symbol``; without the parent
    row Postgres rejects the insert (the greeks tables carry no such FK, which
    is why they collect fine). ``is_active`` is NOT NULL, so it is set here.
    """
    if not symbols:
        return
    stmt = pg_insert(Ticker).values(
        [{"symbol": s, "is_active": True} for s in symbols]
    ).on_conflict_do_nothing(index_elements=["symbol"])
    session.execute(stmt)


def _write_bars(session: Session, eq: list[dict]) -> None:
    """Settled bars are never overwritten; the newest ``REFRESH_DAYS`` are."""
    eq = [r for r in eq if is_bar_day(r["symbol"], r["date"])]      # no weekend / holiday bars (2026-12-23)
    if not eq:
        return
    old_rows, recent = eq[:-REFRESH_DAYS], eq[-REFRESH_DAYS:]
    if old_rows:
        session.execute(
            pg_insert(EquityBar).values(old_rows).on_conflict_do_nothing(index_elements=["symbol", "date"])
        )
    ins = pg_insert(EquityBar).values(recent)
    session.execute(
        ins.on_conflict_do_update(
            index_elements=["symbol", "date"],
            set_={**{c: ins.excluded[c] for c in ("open", "high", "low", "close", "volume")},
                  "close_src": None},                      # the official bar replaces the 16:05 provisional one (0122)
        )
    )


def _indexes_first(symbols: list[str]) -> list[str]:
    """2026-12-22: every page reads the index closes, so they are saved before anything that could go wrong."""
    from trading_intel.scheduler.jobs.index_close import INDEXES

    top = [s for s in symbols if s.upper() in INDEXES or s.upper() == "TSX"]
    return top + [s for s in symbols if s not in top]


def run(
    session: Session,
    prices: PriceDataSource,
    *,
    settings: Settings | None = None,
    period: str | None = None,
    symbols: list[str] | None = None,
) -> None:
    """Pull + upsert daily price history for the watchlist.

    Args:
        session: an open SQLAlchemy session (committed here).
        prices: any ``PriceDataSource`` implementation.
        settings: optional override; defaults to the process settings.
        period: vendor history window; defaults to ``QUOTES_REFRESH_PERIOD``
            (the daily job). The backfill script passes ``QUOTES_BACKFILL_PERIOD``.
        symbols: explicit symbol list (e.g. just-discovered research tickers);
            defaults to the effective watchlist.
    """
    settings = settings or get_settings()
    period = period or settings.QUOTES_REFRESH_PERIOD
    correlation_id = uuid.uuid4().hex
    bound = log.bind(correlation_id=correlation_id, job="quotes_daily")
    if symbols is None:
        symbols = effective_symbols(session, settings)
        # + price-only regime reference symbols (Norseman rails), deduped
        symbols += [x for x in settings.regime_ref_symbols if x not in symbols]
    symbols = _indexes_first(symbols)
    bound.info("quotes_daily.start", period=period, symbol_count=len(symbols))
    _ensure_tickers(session, symbols)

    rows_written = 0
    failed = 0
    for symbol in symbols:
        try:
            hist = prices.daily_history(symbol, period=period)
            records = _history_to_records(hist, symbol=symbol)
        except Exception as exc:  # noqa: BLE001 - 2026-12-22: any one name's bad answer must not cost the others
            failed += 1
            level = bound.warning if isinstance(exc, TradingIntelError) else bound.error
            level("quotes_daily.symbol_failed", symbol=symbol, error=f"{type(exc).__name__}: {exc}"[:200])
            continue

        if not records:
            bound.warning("quotes_daily.empty", symbol=symbol)
            continue

        # 2026-11-19 (DB wave A2 step 7b): equity_bars owns daily bars; quotes_daily is a VIEW over it (alembic
        # 0065: rv20 / rv60 computed in the view). Settled bars are never overwritten.
        # 2026-11-21: EXCEPT the newest REFRESH_DAYS bars - the 16:xx run gets the vendor's bar before the
        # official close (SPX 11/20 filed 6,901.86 vs 6,910.79; 11/19 7,177.14 vs 7,175.89) and
        # do-nothing locked it in. The next run now rewrites those recent bars.
        eq = [
            {k: r[k] for k in ("date", "open", "high", "low", "close", "volume")} | {"symbol": normalize_symbol(symbol)}
            for r in records
            if r.get("close") is not None
        ]
        eq = list({r["date"]: r for r in eq}.values())   # a date served twice breaks the upsert of the whole name
        # 2026-12-22: saved name by name. One bad name used to throw the whole run away (12/21: exit 1, no NDX or VIX
        # close for that day) because everything was committed once, at the end.
        try:
            if eq:
                eq.sort(key=lambda r: r["date"])
                _write_bars(session, eq)
            session.commit()
        except SQLAlchemyError as exc:
            session.rollback()
            failed += 1
            bound.error("quotes_daily.write_failed", symbol=symbol, error=str(exc)[:200])
            continue
        rows_written += len(records)
        bound.debug("quotes_daily.symbol", symbol=symbol, rows=len(records))

    session.commit()
    bound.info("quotes_daily.done", rows=rows_written, failed=failed)


def main() -> None:
    """Manual entrypoint: wire Settings -> session -> FMP (CVForge), daily refresh."""
    from trading_intel.clients.fmp_prices import fmp_price_source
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
    # Yahoo exit (2026-11-13 step 1, 2026-11-14 step 2): FMP via CVForge only.
    prices = fmp_price_source(settings)
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        run(session, prices, settings=settings)


if __name__ == "__main__":
    main()
