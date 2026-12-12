"""macro_series - created 2026-12-10. Bank the FRED recession series -> macro_series (alembic 0103).

Mithil 12/10: update our own data, cross-check it, and use a tested prediction to say when swing trades are safe
("risk of recession is high now"). These series feed the Swing Go/No-Go card (trading_intel/market/swing_gate.py):

    T10Y3M        10-year minus 3-month Treasury (curve check)         daily
    DGS10, DTB3   10-year yield, 3-month bill (second curve number)    daily
    SAHMREALTIME  Sahm rule, real-time (jobs check)                    monthly
    UNRATE        unemployment rate (our own Sahm, cross-check)        monthly
    ICSA, IC4WSA  initial jobless claims, FRED 4-week average          weekly
    NFCI          Chicago Fed financial conditions                     weekly
    STLFSI4       St. Louis Fed financial stress (cross-check)         weekly
    BAA10Y        Moody's Baa minus 10-year (credit check)             daily
    DGS1MO, DGS6MO, DGS1   1-month / 6-month / 1-year Treasury - with DTB3 the rate curve for the greeks
                  (house definition D2, trading_intel/greeks/defs.py load_rate_curve; added 2026-12-12)   daily

Upsert on series_id + date (rule 5): re-runs are safe, FRED revisions overwrite the value and move available_date.
Nightly pulls the last ``--days`` (default 800, enough for every 52-week / 24-month window); ``--full`` = from 1985.

    bash scripts/nas/run_job.sh macro_series            # chained on "TI compass late" 18:50, before safety_page
    python -m trading_intel.scheduler.jobs.macro_series --full
Descriptor data only (rule 4); no AI (rule 7).
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy.orm import Session

from trading_intel.errors import DataSourceError
from trading_intel.timeutils import eastern_now, eastern_today

log = structlog.get_logger(__name__)

SERIES: tuple[str, ...] = ("T10Y3M", "DGS10", "DTB3", "SAHMREALTIME", "UNRATE", "ICSA", "IC4WSA", "NFCI",
                           "STLFSI4", "BAA10Y", "DGS1MO", "DGS6MO", "DGS1")
FULL_START = "1985-01-01"


def rows_for(series_id: str, obs: list[dict], stamp: Any) -> list[dict]:  # noqa: ANN401
    """FredClient.observations rows -> macro_series rows (one per date)."""
    out = {o["date"]: {"series_id": series_id, "date": o["date"], "value": float(o["value"]),
                       "available_date": o.get("available_date"), "source": "fred", "ingested_at": stamp}
           for o in obs if o.get("date") is not None and o.get("value") is not None}
    return list(out.values())


def bank(session: Session, fred: Any, start: str, series: tuple[str, ...] = SERIES) -> dict[str, int]:  # noqa: ANN401
    """Pull every series from ``start`` and upsert. A failed series is logged and skipped; the rest still land."""
    from trading_intel.equity.store import upsert
    from trading_intel.memory.models import MacroSeries

    stamp = eastern_now()
    got: dict[str, int] = {}
    for sid in series:
        try:
            obs = fred.observations(sid, start)
        except DataSourceError as exc:
            log.warning("macro_series.fetch_failed", series=sid, error=str(exc)[:160])
            got[sid] = 0
            continue
        rows = rows_for(sid, obs, stamp)
        got[sid] = upsert(session, MacroSeries, rows, ["series_id", "date"], chunk=2000) if rows else 0
    session.commit()
    log.info("macro_series.banked", **got)
    return got


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.fred import FredClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="macro_series")
    ap.add_argument("--days", type=int, default=800)
    ap.add_argument("--full", action="store_true", help=f"everything from {FULL_START}")
    a = ap.parse_args(argv)
    st = get_settings()
    start = FULL_START if a.full else (eastern_today() - timedelta(days=a.days)).isoformat()
    with make_session_factory(st)() as s:
        got = bank(s, FredClient(st), start)
    for k, v in got.items():
        print(f"{k}: {v} rows")
    print("macro_series.done", "ok" if all(got.values()) else "some series empty")
    from trading_intel.scheduler.track import report

    report(rows_attempted=len(SERIES), rows_written=sum(got.values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
