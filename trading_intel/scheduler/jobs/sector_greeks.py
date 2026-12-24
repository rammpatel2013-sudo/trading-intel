"""Scheduled job (EOD): each sector ETF's IV by strike near the price, from the stored closing chain -> ``sector_snapshots``.

The day-over-day change of this grid is the sector report's fixed-strike "offered or bid" read ("a wall is not a wall").
Skew, IV, gamma, flip and walls are read by ``api/sector.py`` from their owner (compass_daily).

2026-12-24 (one source per number): reads the full closing chain we already store (chain_bank/closing.py). Before, the 11 chains
were pulled a second time at 17:15, and their totals were stored as ``greeks_snapshots`` source ``cvforge``, which nothing reads.
Runs at the end of house_vol (~19:10); the 17:15 DSM line may stay, it writes the same row when the closing pull is already in.
Idempotent on (as_of, symbol, source) (rule 5). Descriptive levels only (rule 4), no vendor call, no Telegram.
"""

from __future__ import annotations

import uuid
from datetime import date

import pandas as pd
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.chain_bank.closing import full_days, full_where
from trading_intel.config import Settings, get_settings
from trading_intel.greeks.skew_walls import strike_iv_grid
from trading_intel.market.sector_correlation import SECTOR_SPDRS
from trading_intel.memory.models import GreeksChain, SectorSnapshot
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

_SOURCE = "cvforge"        # the vendor behind the chain; part of the table's key, kept so the history stays one series


def run(session: Session, day: date | None = None, *, settings: Settings | None = None, symbols: list[str] | None = None) -> int:
    """Write ``day``'s grids. Returns how many ETFs; 0 when that day's closing pull is not stored (yet)."""
    day = day or eastern_now().date()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="sector_greeks", day=day.isoformat())
    stamp = next((t for t in full_days(session, day) if t.date() == day), None)
    if stamp is None:
        bound.info("sector_greeks.no_closing_chain")
        return 0
    g, written, missing = GreeksChain, 0, []
    for symbol in symbols or list(getattr(settings or get_settings(), "sector_roots", None) or SECTOR_SPDRS):
        rows = session.execute(select(g.expiry, g.strike, g.cp, g.iv, g.spot).where(
            *full_where(symbol), g.ts == stamp, g.iv > 0)).all()
        df = pd.DataFrame(rows, columns=["expiration", "strike", "opt_kind", "iv", "spot"])
        spot = float(df["spot"].dropna().median()) if df["spot"].notna().any() else None
        grid = strike_iv_grid(df, spot, ref=day) if spot else None
        if not grid:
            missing.append(symbol)
            continue
        row = session.execute(select(SectorSnapshot).where(SectorSnapshot.as_of == day, SectorSnapshot.symbol == symbol,
                                                           SectorSnapshot.source == _SOURCE)).scalar_one_or_none()
        if row is None:
            row = SectorSnapshot(as_of=day, symbol=symbol, source=_SOURCE)
            session.add(row)
        row.spot, row.strike_iv, row.computed_at = spot, grid, eastern_now().replace(microsecond=0)
        written += 1
    session.commit()
    bound.info("sector_greeks.done", written=written, missing=missing)
    return written


def main() -> None:
    """Manual / scheduled entrypoint: today's grids."""
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    with make_session_factory(settings)() as session:
        run(session, settings=settings)


if __name__ == "__main__":
    main()
