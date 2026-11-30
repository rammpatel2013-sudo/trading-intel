"""Scheduled job: Cboe daily put/call ratios -> ``flow_snapshots`` (2026-11-22, monday1 #6).

Cboe posts one JSON per session (cdn.cboe.com/data/us/options/market_statistics/daily/<date>_daily_options).
We bank four ratios as ``flow_snapshots`` rows (source ``cboe_pc``, ts = session 16:15, upsert on
symbol+ts+source, rule 5):  CBOE_TOTAL, CBOE_EQUITY, CBOE_INDEX, CBOE_SPX.

Why: the bottom checklist's AAII item was manual; the equity put/call ratio is the automated crowd-fear
read that replaces it (and the washout's "retail capitulation" item). Read in synthesis/brief_tape.py.

DSM: chained on the 18:xx "breadth" task (no new task). Manual / back-fill:
    python -m trading_intel.scheduler.jobs.cboe_putcall [--days 7] [--backfill 400]
Descriptive only (rule 4).
"""
from __future__ import annotations

import argparse
import json
import urllib.request
import uuid
from datetime import date, datetime, timedelta

import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.memory.models import FlowSnapshot
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
URL = "https://cdn.cboe.com/data/us/options/market_statistics/daily/{d}_daily_options"
SOURCE = "cboe_pc"
NAMES = {"TOTAL PUT/CALL RATIO": "CBOE_TOTAL", "EQUITY PUT/CALL RATIO": "CBOE_EQUITY",
         "INDEX PUT/CALL RATIO": "CBOE_INDEX", "SPX + SPXW + SPXO PUT/CALL RATIO": "CBOE_SPX"}


def fetch(d: date) -> dict[str, float]:
    req = urllib.request.Request(URL.format(d=d.isoformat()), headers={"User-Agent": "Mozilla/5.0 (trading-intel)"})
    data = json.loads(urllib.request.urlopen(req, timeout=30).read())
    out = {}
    for r in data.get("ratios") or []:
        sym = NAMES.get(str(r.get("name", "")).strip().upper())
        try:
            v = float(r.get("value"))
        except (TypeError, ValueError):
            continue
        if sym and v > 0:
            out[sym] = v
    return out


def run(session: Session, settings: Settings | None = None, *, days: int = 7, backfill: int = 0) -> dict:
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="cboe_putcall")
    span, d, done, missing = max(days, backfill), eastern_today(), 0, []
    seen = 0
    while seen < span:
        if is_trading_session(d):
            seen += 1
            try:
                vals = fetch(d)
            except Exception as exc:  # noqa: BLE001 - a missing day must not stop the rest
                missing.append(d.isoformat())
                bound.debug("cboe_putcall.missing", day=str(d), error=str(exc)[:80])
                vals = {}
            ts = datetime.combine(d, datetime.min.time()).replace(hour=16, minute=15)
            for sym, v in vals.items():
                values = {"symbol": sym, "ts": ts, "source": SOURCE, "put_call_ratio": v}
                stmt = pg_insert(FlowSnapshot).values(values)
                stmt = stmt.on_conflict_do_update(constraint="uq_flow_snapshots",
                                                  set_={"put_call_ratio": stmt.excluded.put_call_ratio})
                session.execute(stmt)
                done += 1
        d -= timedelta(days=1)
    session.commit()
    bound.info("cboe_putcall.done", rows=done, missing=len(missing), first_missing=missing[:3])
    return {"rows": done, "missing": missing}


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--backfill", type=int, default=0, help="sessions of history (one-off), e.g. 400")
    a = ap.parse_args()
    settings = get_settings()
    with make_session_factory(settings)() as session:
        print(run(session, settings, days=a.days, backfill=a.backfill))


if __name__ == "__main__":
    main()
