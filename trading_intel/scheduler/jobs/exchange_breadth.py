"""Scheduled job: NYSE + Nasdaq common-stock breadth -> ``breadth_snapshots`` (2026-11-22, monday1 #6).

Sources ``nyse`` / ``nasdaq`` / ``nyse_nasdaq`` (one row per session each, upsert on (ts, source), rule 5):
advancers / decliners / A-D line, up / down volume, 4% movers, 52-week new highs / lows, % above the
50 / 200-day average. Feeds the bottom checklist's spike / super-spike / new-lows items and the
up-volume share (synthesis/brief_tape.py). Math: ``market/exchange_breadth.py``.

Data: CVForge FMP passthrough (rule 1, existing vendor) - ``company-screener`` for the universe
(NYSE + NASDAQ, actively trading, no ETFs / funds) and ``historical-price-eod/full`` per name
(~5,300 calls at ~10 in flight; CVForge allows ~830/min). Each run re-pulls ~420 calendar days per name,
so the 52-week windows never depend on stored bars; per-stock bars are NOT stored (only the aggregates).

DSM: chained on the 18:xx "breadth" task -> ``run_job.sh breadth exchange_breadth`` (no new task).
Manual:  python -m trading_intel.scheduler.jobs.exchange_breadth [--days 5] [--backfill 260]
Descriptive only (rule 4).
"""
from __future__ import annotations

import argparse
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Lock
from time import monotonic, sleep

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.market import exchange_breadth as xb
from trading_intel.memory.models import BreadthSnapshot
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
EXCHANGES = {"NYSE": "nyse", "NASDAQ": "nasdaq"}
MAX_PER_MIN = 700
WORKERS = 10


def universe(client) -> dict[str, str]:
    """{symbol: 'nyse'|'nasdaq'} - actively trading common stocks (no ETFs / funds)."""
    out: dict[str, str] = {}
    for ex, tag in EXCHANGES.items():
        rows = client.fmp("company-screener", {"exchange": ex, "isEtf": "false", "isFund": "false",
                                               "isActivelyTrading": "true", "limit": 10000})
        for r in rows if isinstance(rows, list) else []:
            sym = str(r.get("symbol") or "")
            if sym and "^" not in sym and (r.get("exchangeShortName") or ex).upper() == ex:
                out[sym] = tag
    return out


class _Pace:
    def __init__(self, per_min: int) -> None:
        self.gap = 60.0 / per_min
        self.next = monotonic()
        self.lock = Lock()

    def wait(self) -> None:
        with self.lock:
            now = monotonic()
            t = max(now, self.next)
            self.next = t + self.gap
        if t > now:
            sleep(t - now)


def fetch_and_fold(client, uni: dict[str, str], start: date, end: date, want: list[date]) -> tuple[dict, int]:
    """Pull each name's bars, reduce them to per-day flags right away and fold into the totals."""
    pace = _Pace(MAX_PER_MIN)
    acc = xb.new_acc()
    lock = Lock()
    got = 0

    def one(sym: str) -> None:
        nonlocal got
        for attempt in range(3):
            pace.wait()
            try:
                rows = client.fmp("historical-price-eod/full",
                                  {"symbol": sym, "from": start.isoformat(), "to": end.isoformat()})
                rows = rows.get("historical", rows) if isinstance(rows, dict) else rows
                bars = [{"date": date.fromisoformat(str(r["date"])[:10]), "high": r.get("high"),
                         "low": r.get("low"), "close": r.get("close"), "volume": r.get("volume")}
                        for r in rows or [] if isinstance(r, dict) and r.get("close")]
                by_day = xb.per_symbol(bars, want) if bars else {}
                with lock:
                    xb.fold(acc, by_day, uni[sym])
                    got += bool(bars)
                return
            except Exception as exc:  # noqa: BLE001
                if attempt == 2:
                    log.warning("exchange_breadth.fetch_failed", symbol=sym, error=str(exc)[:120])
                sleep(1.0 + attempt)

    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(one, sorted(uni)))
    return xb.finalize(acc), got


def run(session: Session, settings: Settings, *, days: int = 5, backfill: int = 0,
        client: object | None = None) -> dict:
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="exchange_breadth")
    today = eastern_today()
    if not backfill and not is_trading_session(today):
        bound.info("exchange_breadth.skip_non_session", day=str(today))
        return {"skipped": True}
    if client is None:
        from trading_intel.clients.cvforge import CVForgeClient
        client = CVForgeClient(settings, timeout=60.0)
    uni = universe(client)
    if len(uni) < 1000:
        bound.warning("exchange_breadth.universe_thin", n=len(uni))
        return {"error": "universe_thin", "n": len(uni)}
    span = max(days, backfill)
    start = today - timedelta(days=int(span * 1.5) + 420)
    want, d = [], today
    while len(want) < span:
        if is_trading_session(d):
            want.append(d)
        d -= timedelta(days=1)
    agg, got = fetch_and_fold(client, uni, start, today, sorted(want))
    written = {}
    for group, by_day in agg.items():
        # a day counts only if most of the universe has a bar for it (vendor not caught up yet otherwise)
        by_day = {d: r for d, r in by_day.items() if r["n_constituents"] >= 0.6 * sum(
            1 for v in uni.values() if group == "nyse_nasdaq" or v == group)}
        if not by_day:
            continue
        first = min(by_day)
        prev = session.execute(select(BreadthSnapshot.ad_line).where(
            BreadthSnapshot.source == group, BreadthSnapshot.ts < first)
            .order_by(BreadthSnapshot.ts.desc())).scalars().first()
        for d, r in xb.with_ad_line(by_day, prev).items():
            values = {"ts": d, "source": group, **r}
            stmt = pg_insert(BreadthSnapshot).values(values)
            stmt = stmt.on_conflict_do_update(constraint="uq_breadth_ts_source",
                                              set_={c: stmt.excluded[c] for c in values if c not in ("ts", "source")})
            session.execute(stmt)
        written[group] = len(by_day)
    session.commit()
    last = {g: agg[g][max(agg[g])] for g in agg if agg[g]}
    bound.info("exchange_breadth.done", universe=len(uni), with_bars=got, written=written,
               latest={g: {k: last[g].get(k) for k in ("advancers", "decliners", "new_highs", "new_lows")}
                       for g in last})
    return {"universe": len(uni), "with_bars": got, "written": written}


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=5, help="sessions to (re)write, default 5")
    ap.add_argument("--backfill", type=int, default=0, help="sessions of history to write (one-off), e.g. 260")
    a = ap.parse_args()
    settings = get_settings()
    with make_session_factory(settings)() as session:
        print(run(session, settings, days=a.days, backfill=a.backfill))


if __name__ == "__main__":
    main()
