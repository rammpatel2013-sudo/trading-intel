"""Scheduled job: snapshot aggregate Greeks for the watchlist.

Pulls GEX/DEX/VEX/CHEX + flip point for every watchlist symbol from the
configured ``OptionsDataSource`` and writes one ``greeks_snapshots`` row per
ticker. Idempotent: ``INSERT ... ON CONFLICT (symbol, ts, source) DO NOTHING``
(CLAUDE.md rule 5), with ``ts`` floored to the minute so re-running the same
scheduled slot does not duplicate rows.

This is data collection only — it emits no signals/alerts (FlashAlpha rule 4).

Manual run:
    python -m trading_intel.scheduler.jobs.greeks_snapshot
"""
from __future__ import annotations

import sys
import uuid

import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.clients import OptionsDataSource
from trading_intel.config import Settings, get_settings
from trading_intel.errors import TradingIntelError
from trading_intel.memory.models import GreeksSnapshot
from trading_intel.timeutils import eastern_now
from trading_intel.watchlist import effective_symbols

log = structlog.get_logger(__name__)

_SOURCE = "convex"


def run(
    session: Session,
    source: OptionsDataSource,
    *,
    settings: Settings | None = None,
    symbols: list[str] | None = None,
    source_tag: str | None = None,
) -> None:
    """Snapshot watchlist Greeks into ``greeks_snapshots``.

    Args:
        session: an open SQLAlchemy session (committed here).
        source: any ``OptionsDataSource`` implementation.
        settings: optional override; defaults to the process settings.
    """
    settings = settings or get_settings()
    correlation_id = uuid.uuid4().hex
    bound = log.bind(correlation_id=correlation_id, job="greeks_snapshot")

    ts = eastern_now().replace(second=0, microsecond=0)
    _src = source_tag or _SOURCE
    # Explicit symbols (e.g. the CVForge-fed sector SPDR job) run exactly as
    # given: no index-root union, tagged with the caller's source. The default
    # watchlist run (symbols=None) still unions the index roots (SPX/SPY/QQQ) so
    # the aggregate GEX/flip line the daily brief reads never gaps when a letter
    # stops surfacing an index (they're dropped from WATCHLIST — which is why
    # SPX went stale Jun→Jul).
    if symbols is None:
        symbols = effective_symbols(session, settings)
        for root in getattr(settings, "index_roots", []):
            if root not in symbols:
                symbols = [*symbols, root]
    bound.info(
        "greeks_snapshot.start", ts=ts.isoformat(), symbol_count=len(symbols), source=_src
    )
    from trading_intel.clients.shared_chain import prefetch as _prefetch_spots

    _prefetch_spots(source, symbols)   # 2026-12-02: one price call per 50 names

    written = 0
    failed = 0
    for symbol in symbols:
        try:
            exposures = source.exposures(symbol)
        except TradingIntelError as exc:
            failed += 1
            bound.warning("greeks_snapshot.symbol_failed", symbol=symbol, error=str(exc))
            continue

        if not exposures:
            bound.warning("greeks_snapshot.empty", symbol=symbol)
            continue

        stmt = (
            pg_insert(GreeksSnapshot)
            .values(
                symbol=symbol,
                ts=ts,
                spot=exposures.get("spot"),
                gex_total=exposures.get("gex_total"),
                dex_total=exposures.get("dex_total"),
                vex_total=exposures.get("vex_total"),
                chex_total=exposures.get("chex_total"),
                gex_flip=exposures.get("gex_flip"),
                gex_rvol_ratio=None,  # needs 20d realized vol — populated later
                atm_iv=exposures.get("atm_iv"),
                dex_flip=exposures.get("dex_flip"),
                call_volume=exposures.get("call_volume"),
                put_volume=exposures.get("put_volume"),
                call_notional=exposures.get("call_notional"),
                put_notional=exposures.get("put_notional"),
                source=_src,
            )
            .on_conflict_do_nothing(index_elements=["symbol", "ts", "source"])
        )
        session.execute(stmt)
        written += 1
        bound.debug(
            "greeks_snapshot.row",
            symbol=symbol,
            spot=exposures.get("spot"),
            gex_total=exposures.get("gex_total"),
            gex_flip=exposures.get("gex_flip"),
        )

    session.commit()
    bound.info("greeks_snapshot.done", written=written, failed=failed)


def main() -> None:
    """Manual entrypoint: wire Settings -> session -> ConvexClient, run once."""
    from trading_intel.clients.convex import ConvexClient
    from trading_intel.memory.db import make_session_factory
    from trading_intel.timeutils import eastern_now as _now
    from trading_intel.timeutils import is_trading_session as _is_session

    if "--force" not in sys.argv and not _is_session(_now().date()):
        print("greeks_snapshot: not a trading session - skipped (2026-12-02; it ran 3 h on Thanksgiving)")
        return
    settings = get_settings()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )

    # batch5 fix 3 (2026-12-01): after the close, one Convex pull per name shared by the four evening jobs
    from trading_intel.clients.shared_chain import SharedChainSource

    source = SharedChainSource(ConvexClient(settings))
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        run(session, source, settings=settings)
    structlog.get_logger("shared_chain").info("shared_chain.stats", job="greeks_snapshot", **source.stats)


if __name__ == "__main__":
    main()
