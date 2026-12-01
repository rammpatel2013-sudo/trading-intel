"""Nightly all-stock technical study -> ``compass_daily`` tc_* columns (batch5, 2026-12-01).

Every stock with daily bars in ``equity_bars`` (the ~5,300 NYSE + Nasdaq names exchange_breadth now stores, plus
the S&P 1500 / ETFs already there): Ripster 5/12 + 34/50 clouds (daily + weekly), 20 / 50 / 200 slopes, Fibonacci
position in the 6-month swing, 20-session breakouts, ATR, relative volume and a setup label. Maths:
``market/tech_study.py``. Rule 8: per-name daily numbers live in compass_daily; this job writes ONLY the tc_*
columns (an upsert touching nothing else), so names outside the Compass get rows with grp NULL - the Compass
readers already skip those. DB only - no vendor call. Names read in chunks (low RAM on the 3.8 GB NAS).

DSM: chain on the 18:xx "breadth" task AFTER exchange_breadth (it needs tonight's bars):
    ... ; bash .../run_job.sh tech_study
Manual:  python -m trading_intel.scheduler.jobs.tech_study [--day YYYY-MM-DD] [--days N] [--limit N]
Descriptive only (rule 4).
"""

from __future__ import annotations

import argparse
import uuid
from datetime import date, datetime, timedelta

import pandas as pd
import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.market import tech_study as T
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
LOOKBACK_DAYS = 420          # calendar days of bars per name (200-day average + the 126-session swing)
CHUNK = 400


def _session_days(day: date, n: int) -> list[date]:
    out, d = [], day
    while len(out) < n:
        if is_trading_session(d):
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def run(session: Session, *, day: date | None = None, days: int = 1, limit: int | None = None,
        symbols: list[str] | None = None) -> dict:
    from trading_intel.equity import store
    from trading_intel.memory.models_compass import TECH_COLS, CompassDaily
    from trading_intel.memory.models_equity import EquityBar

    bound = log.bind(correlation_id=uuid.uuid4().hex, job="tech_study")
    day = day or eastern_today()
    if not is_trading_session(day):
        bound.info("tech_study.skip_non_session", day=str(day))
        return {"skipped": True}
    want = _session_days(day, days)
    start = want[0] - timedelta(days=LOOKBACK_DAYS)
    if symbols is None:
        symbols = sorted(s for (s,) in session.execute(
            select(EquityBar.symbol).where(EquityBar.date == day).distinct()).all())
    if limit:
        symbols = symbols[:limit]
    written, skipped, setups = 0, 0, {}
    for i in range(0, len(symbols), CHUNK):
        part = symbols[i:i + CHUNK]
        rows = session.execute(
            select(EquityBar.symbol, EquityBar.date, EquityBar.high, EquityBar.low, EquityBar.close,
                   EquityBar.volume)
            .where(EquityBar.symbol.in_(part), EquityBar.date >= start, EquityBar.date <= day)
            .order_by(EquityBar.symbol, EquityBar.date)).all()
        if not rows:
            continue
        df = pd.DataFrame(rows, columns=["symbol", "date", "high", "low", "close", "volume"])
        out = []
        for sym, g in df.groupby("symbol", sort=False):
            for d in want:
                sub = g[g["date"] <= d]
                if sub.empty or sub["date"].iloc[-1] != d:
                    continue
                r = T.study(sub)
                if r is None:
                    skipped += 1
                    continue
                setups[r["setup"]] = setups.get(r["setup"], 0) + 1
                out.append({"symbol": sym, "date": d, **{TECH_COLS[k]: r.get(k) for k in TECH_COLS}})
        if out:
            written += store.upsert(session, CompassDaily, out, ["symbol", "date"], commit=False, chunk=1000)
            session.commit()
    res = {"day": day.isoformat(), "names": len(symbols), "written": written, "skipped_short": skipped,
           "setups": {str(k): v for k, v in sorted(setups.items(), key=lambda kv: str(kv[0]))}}
    bound.info("tech_study.done", **res)
    return res


def latest_day(session: Session) -> date | None:
    from trading_intel.memory.models_compass import CompassDaily

    return session.execute(select(func.max(CompassDaily.date)).where(CompassDaily.tc_c3450_d.is_not(None))).scalar()


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="tech_study")
    ap.add_argument("--day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date())
    ap.add_argument("--days", type=int, default=1, help="sessions to (re)write ending at --day")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        print(run(s, day=a.day, days=a.days, limit=a.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
