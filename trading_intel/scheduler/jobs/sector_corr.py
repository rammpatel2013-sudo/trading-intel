"""Scheduled job: snapshot the sector-ETF realized-correlation regime.

Reads daily closes for the 11 SPDR sector ETFs from equity_bars (2026-12-21: no vendor call; FMP bars already
banked nightly), computes 21d/63d average PAIRWISE correlation + cross-sectional
dispersion via ``market.sector_correlation`` (pure math), and writes one
``sector_corr_snapshots`` row. This is the *realized* complement to the
option-implied COR1M/COR3M already banked in the VIX complex. Descriptor only
(FlashAlpha rule 4). Idempotent on ``(as_of, source)``.

Manual run:
    python -m trading_intel.scheduler.jobs.sector_corr [--days 30]
Runs as the first step of ``sector_report`` (DSM "sector_spdr_collect" 17:15) - no DSM change.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pandas as pd
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.market.sector_correlation import SECTOR_SPDRS, latest_snapshot
from trading_intel.memory.models import SectorCorrSnapshot
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
_SOURCE = "fmp"  # the bars come from FMP (via CVForge); kept so old rows and new rows share one key


def _close_frame(session: Session, symbols: tuple[str, ...], *, since: date) -> pd.DataFrame:
    """Wide daily-close frame (index=date, cols=ticker) from equity_bars - the owner table, no vendor call."""
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar

    rows = session.execute(
        select(EquityBar.symbol, EquityBar.date, EquityBar.close)
        .where(EquityBar.symbol.in_(list(symbols)), EquityBar.date >= since, EquityBar.close.isnot(None))
    ).all()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["symbol", "date", "close"]).pivot(index="date", columns="symbol", values="close")
    return df.sort_index()


def run(
    session: Session,
    *,
    settings: Settings | None = None,
    days: int = 30,
    today: date | None = None,
) -> int:
    """Store one sector-correlation snapshot (11 SPDRs) for every recent session that has none. Returns rows written.

    2026-12-21 fix: the job read FMP directly and was in no NAS task after the 11/14 price move, so the table stopped
    at 11/13. It now reads equity_bars (already filled nightly), fills any missing session in the last ``days``
    (re-runs write nothing new) and runs as the first step of ``sector_report`` (DSM "sector_spdr_collect" 17:15).
    """
    settings = settings or get_settings()  # noqa: F841 - kept for signature parity with other jobs
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="sector_corr")
    today = today or eastern_now().date()
    prices = _close_frame(session, SECTOR_SPDRS, since=today - timedelta(days=days * 2 + 400))
    if prices.empty:
        bound.warning("sector_corr.no_prices")
        return 0
    have = {d for (d,) in session.execute(
        select(SectorCorrSnapshot.as_of).where(SectorCorrSnapshot.source == _SOURCE)).all()}
    want = [d for d in prices.index[-days:] if d <= today and d not in have]
    n = 0
    for d in want:
        snap = latest_snapshot(prices.loc[:d])
        if snap["avg_corr"].get("21d") is None and snap["avg_corr"].get("63d") is None:
            continue
        session.add(SectorCorrSnapshot(
            as_of=d, avg_corr_21=snap["avg_corr"].get("21d"), avg_corr_63=snap["avg_corr"].get("63d"),
            dispersion=snap["dispersion"], n_etfs=snap["n_etfs"], matrix=snap["matrix"],
            computed_at=eastern_now().replace(microsecond=0, tzinfo=None), source=_SOURCE))
        n += 1
    session.commit()
    bound.info("sector_corr.done", rows_written=n, newest=str(want[-1]) if want else None)
    return n


def main() -> None:
    """Manual/scheduled entrypoint."""
    from trading_intel.memory.db import make_session_factory

    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    settings = get_settings()
    with make_session_factory(settings)() as session:
        import sys

        days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 30
        print(f"sector_corr rows written: {run(session, settings=settings, days=days)}")


if __name__ == "__main__":
    main()
