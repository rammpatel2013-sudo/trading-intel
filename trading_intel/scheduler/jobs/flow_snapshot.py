"""Scheduled job: snapshot aggregate options flow for the watchlist.

For each watchlist symbol it pulls the per-strike flow chain (premium notional)
and the name's own prints from ``tas_prints``, then stores one ``flow_snapshots`` row with the
call/put notional, put/call tilt, net premium, the largest prints
(``top_prints``) and notable multi-leg packages (``packages``). The vendor
pull is best-effort — a symbol that errors or is pre-open is skipped, not
fatal. (Until 2026-12-21 packages came from the vendor tape, which ignores the
symbol: other names' trades were stored under every ticker.
``--clean-packages`` takes those out and keeps a copy.) Idempotent: ``ON CONFLICT (symbol, ts, source) DO NOTHING`` with ``ts``
floored to the minute (CLAUDE.md rule 5).

Data collection only — emits no signals/alerts (FlashAlpha rule 4). The flow
math lives in ``strategies/options_flow.py`` (descriptive aggregator).

Manual run (ignores the market-hours guard):
    python -m trading_intel.scheduler.jobs.flow_snapshot
    python -m trading_intel.scheduler.jobs.flow_snapshot --clean-packages
"""
from __future__ import annotations

import argparse
import gzip
import json
import uuid
from datetime import datetime
from pathlib import Path

import pandas as pd
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.clients import OptionsDataSource
from trading_intel.config import Settings, get_settings
from trading_intel.errors import TradingIntelError
from trading_intel.flow.roots import root_family
from trading_intel.flow.symbol_tape import load_symbol_tape
from trading_intel.greeks.intraday_flow import is_market_hours
from trading_intel.memory.models import FlowSnapshot
from trading_intel.strategies.options_flow import (
    FlowSummary,
    Structure,
    aggregate_flow,
    detect_structures,
)
from trading_intel.timeutils import eastern_now
from trading_intel.watchlist import effective_symbols

log = structlog.get_logger(__name__)

_SOURCE = "convex"
_UQ_COLS = ["symbol", "ts", "source"]
_TAPE_LIMIT = 2000  # biggest prints of the day read per name when looking for packages


def _str_date(value: object) -> str | None:
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return str(value) if value is not None else None
    return ts.strftime("%Y-%m-%d") if pd.notna(ts) else None


def _f(value: object) -> float | None:
    num = pd.to_numeric(value, errors="coerce")
    return float(num) if pd.notna(num) else None


def _json_prints(summary: FlowSummary) -> list[dict]:
    """JSON-safe largest-print records."""
    out: list[dict] = []
    for pr in summary.top_prints:
        out.append(
            {
                "expiration": _str_date(pr.get("expiration")),
                "strike": _f(pr.get("strike")),
                "opt_kind": str(pr.get("opt_kind")) if pr.get("opt_kind") is not None else None,
                "premium": _f(pr.get("premium")),
                "iv": _f(pr.get("iv")),
            }
        )
    return out


def _json_packages(structures: list[Structure], *, top_n: int) -> list[dict]:
    """JSON-safe notable multi-leg packages (n_legs > 1), largest first."""
    out: list[dict] = []
    for st in structures:
        if st.n_legs <= 1:
            continue
        out.append(
            {
                "time": _str_time(st.time),
                "root": st.root,
                "kind": st.kind,
                "n_legs": int(st.n_legs),
                "total_premium": _f(st.total_premium),
                "net_premium": _f(st.net_premium),
                "expirations": list(st.expirations),
                "legs": [
                    {
                        "expiration": _str_date(leg.get("expiration")),
                        "strike": _f(leg.get("strike")),
                        "opt_kind": str(leg.get("opt_kind"))
                        if leg.get("opt_kind") is not None
                        else None,
                        "premium": _f(leg.get("premium")),
                    }
                    for leg in st.legs
                ],
            }
        )
        if len(out) >= top_n:
            break
    return out


def _str_time(value: object) -> str | None:
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return str(value) if value is not None else None
    return ts.isoformat() if pd.notna(ts) else None


def _build_record(
    session: Session, symbol: str, ts: datetime, *, settings: Settings, source: OptionsDataSource
) -> dict | None:
    """Pull flow + the day's own prints for one symbol and build a flow_snapshots row (or None)."""
    try:
        summary = aggregate_flow(source.flow_chain(symbol), top_n=settings.FLOW_TOP_N)
    except TradingIntelError:
        return None

    packages: list[dict] = []
    try:
        structures = detect_structures(
            load_symbol_tape(session, symbol, ts.date(), limit=_TAPE_LIMIT),
            min_premium=settings.FLOW_MIN_PACKAGE_PREMIUM,
        )
        packages = _json_packages(structures, top_n=settings.FLOW_TOP_N)
    except TradingIntelError:
        packages = []

    return {
        "symbol": symbol,
        "ts": ts,
        "source": _SOURCE,
        "call_notional": _f(summary.call_notional),
        "put_notional": _f(summary.put_notional),
        "net_premium": _f(summary.net_premium),
        "put_call_ratio": _f(summary.put_call_ratio),
        "tilt": summary.tilt,
        "n_prints": int(summary.n_prints),
        "top_prints": _json_prints(summary),
        "packages": packages,
    }


def run(
    session: Session,
    source: OptionsDataSource,
    *,
    settings: Settings | None = None,
    force: bool = False,
) -> None:
    """Snapshot watchlist options flow into ``flow_snapshots``."""
    settings = settings or get_settings()
    correlation_id = uuid.uuid4().hex
    bound = log.bind(correlation_id=correlation_id, job="flow_snapshot")

    now = eastern_now()
    if not force and not is_market_hours(now):
        bound.info("flow_snapshot.skipped_off_hours", now=now.isoformat())
        return

    ts = now.replace(second=0, microsecond=0)
    symbols = effective_symbols(session, settings)
    bound.info("flow_snapshot.start", ts=ts.isoformat(), symbol_count=len(symbols))

    written = 0
    skipped = 0
    for symbol in symbols:
        record = _build_record(session, symbol, ts, settings=settings, source=source)
        if record is None:
            skipped += 1
            bound.warning("flow_snapshot.empty", symbol=symbol)
            continue
        stmt = pg_insert(FlowSnapshot).values(record).on_conflict_do_nothing(
            index_elements=_UQ_COLS
        )
        session.execute(stmt)
        written += 1
        bound.debug("flow_snapshot.symbol", symbol=symbol, n_prints=record["n_prints"])

    session.commit()
    bound.info("flow_snapshot.done", written=written, skipped=skipped)


def clean_packages(session: Session, undo_dir: Path = Path("reports/archive/flow_packages")) -> int:
    """Take packages that belong to ANOTHER name out of the stored rows (safe to run again).

    Only entries whose own root is not the row's symbol go; every other column stays. The removed entries are written to
    a dated file first, and nothing changes if that fails. Returns the number of rows changed.
    """
    changed: list[tuple[FlowSnapshot, list[dict]]] = []
    removed: list[dict] = []
    for row in session.execute(select(FlowSnapshot).where(FlowSnapshot.source == _SOURCE)).scalars():
        roots = root_family(row.symbol)
        good = [p for p in row.packages or [] if str(p.get("root") or "").upper() in roots]
        if len(good) != len(row.packages or []):
            removed.append({"id": row.id, "symbol": row.symbol, "ts": row.ts.isoformat(), "packages": row.packages})
            changed.append((row, good))
    if changed:
        undo_dir.mkdir(parents=True, exist_ok=True)
        path = undo_dir / f"flow_packages_before_{eastern_now():%Y%m%d_%H%M%S}.jsonl.gz"
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in removed)
        for row, good in changed:
            row.packages = good
        session.commit()
        log.info("flow_snapshot.clean_packages", rows=len(changed), undo=str(path))
    return len(changed)


def main() -> None:
    """Manual entrypoint: wire Settings -> session -> ConvexClient, run once."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean-packages", action="store_true", help="only take other names' packages out of stored rows")
    args = ap.parse_args()

    from trading_intel.clients.convex import ConvexClient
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
    if args.clean_packages:
        with session_factory() as session:
            print(f"flow_snapshots rows cleaned: {clean_packages(session)}")
        return
    source = ConvexClient(settings)
    with session_factory() as session:
        run(session, source, settings=settings, force=True)


if __name__ == "__main__":
    main()
