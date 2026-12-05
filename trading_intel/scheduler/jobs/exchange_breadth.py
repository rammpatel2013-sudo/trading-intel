"""Scheduled job: NYSE + Nasdaq common-stock breadth -> ``breadth_snapshots`` (2026-11-22, monday1 #6).

Sources ``nyse`` / ``nasdaq`` / ``nyse_nasdaq`` (one row per session each, upsert on (ts, source), rule 5):
advancers / decliners / A-D line, up / down volume, 4% movers, 52-week new highs / lows, % above the
50 / 200-day average. Feeds the bottom checklist's spike / super-spike / new-lows items and the
up-volume share (synthesis/brief_tape.py). Math: ``market/exchange_breadth.py``.

Data: CVForge FMP passthrough (rule 1, existing vendor) - ``company-screener`` for the universe
(NYSE + NASDAQ, actively trading, no ETFs / funds) and ``historical-price-eod/full`` per name
(~5,300 calls at ~10 in flight; CVForge allows ~830/min).

2026-12-01 batch5 fix 4: the per-stock daily bars ARE now stored, in ``equity_bars`` (the house daily-bar table;
it already holds non-S&P names - ETFs, theme baskets). A name with a year of stored bars only pulls its last
few days (from its last stored bar minus OVERLAP_DAYS, so a missed night is filled; insert-only - an existing
bar is never overwritten, the table's rule for every writer but its owners); a new name pulls
the full ~420 days once. The 52-week windows are then read back from the table in chunks of CHUNK names (low
RAM on the 3.8 GB NAS). Same calls, ~1/40th of the data. The stored bars also feed the all-stock technical
study (batch5). ``--refetch`` pulls the full window for everyone (the old behaviour).

DSM: chained on the 18:xx "breadth" task -> ``run_job.sh breadth exchange_breadth`` (no new task).
Manual:  python -m trading_intel.scheduler.jobs.exchange_breadth [--days 5] [--backfill 260]
         bars only, one-time history (2026-12-02, stage scan): ... exchange_breadth --since 2023-01-01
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


OVERLAP_DAYS = 7      # re-pull the last week of a stored name (vendor corrections, a missed night)
CHUNK = 300           # names per pull -> store -> read -> fold round
MIN_STORED = 200      # stored sessions before a name switches to tail-only pulls


def _bar_dicts(rows) -> list[dict]:  # noqa: ANN001
    return [{"date": r.date, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume} for r in rows]


def fetch_store_fold(session: Session, client, uni: dict[str, str], start: date, end: date,  # noqa: ANN001
                     want: list[date], *, refetch: bool = False) -> tuple[dict, int, dict]:
    """batch5: pull only what equity_bars lacks, store it, then fold every name from the table."""
    from sqlalchemy import func

    from trading_intel.equity import parse, store
    from trading_intel.memory.models_equity import EquityBar

    pace = _Pace(MAX_PER_MIN)
    acc = xb.new_acc()
    got = 0
    st = {"full": 0, "tail": 0, "pulled_rows": 0, "failed": 0}
    names = sorted(uni)
    for i in range(0, len(names), CHUNK):
        part = names[i:i + CHUNK]
        have = dict(session.execute(
            select(EquityBar.symbol, func.count()).where(EquityBar.symbol.in_(part), EquityBar.date >= start,
                                                         EquityBar.date <= end).group_by(EquityBar.symbol)).all())
        last = dict(session.execute(
            select(EquityBar.symbol, func.max(EquityBar.date)).where(EquityBar.symbol.in_(part))
            .group_by(EquityBar.symbol)).all())
        plan = {}
        for sym in part:
            if refetch or have.get(sym, 0) < MIN_STORED or last.get(sym) is None:
                plan[sym] = start
                st["full"] += 1
            else:
                plan[sym] = max(start, last[sym] - timedelta(days=OVERLAP_DAYS))
                st["tail"] += 1

        def one(sym: str, plan=plan) -> list[dict]:  # noqa: ANN001
            for attempt in range(3):
                pace.wait()
                try:
                    raw = client.fmp("historical-price-eod/full",
                                     {"symbol": sym, "from": plan[sym].isoformat(), "to": end.isoformat()})
                    raw = raw.get("historical", raw) if isinstance(raw, dict) else raw
                    return parse.bar_rows(sym, [r for r in raw or [] if isinstance(r, dict)])
                except Exception as exc:  # noqa: BLE001
                    if attempt == 2:
                        log.warning("exchange_breadth.fetch_failed", symbol=sym, error=str(exc)[:120])
                    sleep(1.0 + attempt)
            return []

        with ThreadPoolExecutor(WORKERS) as ex:
            pulled = list(ex.map(one, part))
        rows = [{k: r[k] for k in ("symbol", "date", "open", "high", "low", "close", "volume")}
                for b in pulled for r in b]
        st["failed"] += sum(1 for b in pulled if not b)
        if rows:      # equity_bars rule: other writers never overwrite an existing bar (insert-only here)
            ins = store._ins(session)  # noqa: SLF001
            for j in range(0, len(rows), 2000):
                session.execute(ins(EquityBar).values(rows[j:j + 2000])
                                .on_conflict_do_nothing(index_elements=["symbol", "date"]))
            st["pulled_rows"] += len(rows)
            session.commit()
        by_sym: dict[str, list] = {}
        for r in session.execute(select(EquityBar.symbol, EquityBar.date, EquityBar.high, EquityBar.low,
                                        EquityBar.close, EquityBar.volume)
                                 .where(EquityBar.symbol.in_(part), EquityBar.date >= start, EquityBar.date <= end)
                                 .order_by(EquityBar.symbol, EquityBar.date)).all():
            by_sym.setdefault(r.symbol, []).append(r)
        for sym, rs in by_sym.items():
            bars = _bar_dicts(rs)
            xb.fold(acc, xb.per_symbol(bars, want), uni[sym])
            got += 1
    return xb.finalize(acc), got, st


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
        client: object | None = None, refetch: bool = False, store_bars: bool = True) -> dict:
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
    pulls: dict = {}
    if store_bars:
        agg, got, pulls = fetch_store_fold(session, client, uni, start, today, sorted(want), refetch=refetch)
    else:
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
    # 2026-12-04: the S&P 600 A-D rail reads the bars just stored here (it used FMP batch-quote, gone since 10/23)
    if store_bars:
        from trading_intel.scheduler.jobs.breadth import bank_small_caps

        try:
            written["fmp_sp600"] = bool(bank_small_caps(session, client, today))
        except Exception as exc:  # noqa: BLE001 - the small-cap rail never fails the exchange breadth run
            session.rollback()
            bound.warning("exchange_breadth.small_caps_failed", error=str(exc)[:160])
    last = {g: agg[g][max(agg[g])] for g in agg if agg[g]}
    bound.info("exchange_breadth.done", universe=len(uni), with_bars=got, written=written, pulls=pulls,
               latest={g: {k: last[g].get(k) for k in ("advancers", "decliners", "new_highs", "new_lows")}
                       for g in last})
    return {"universe": len(uni), "with_bars": got, "written": written, "pulls": pulls}


def backfill_history(session: Session, client, uni: dict[str, str], since: date,  # noqa: ANN001
                     end: date | None = None) -> dict:
    """Bars only (2026-12-02, stage scan): for every name whose first stored bar is later than ``since`` (+7 days),
    pull [since, first stored bar) and insert it (insert-only - an existing bar is never touched). No breadth fold.
    Names listed after ``since`` simply return fewer rows. One CVForge call per name that needs it."""
    from sqlalchemy import func

    from trading_intel.equity import parse, store
    from trading_intel.memory.models_equity import EquityBar

    end = end or eastern_today()
    pace = _Pace(MAX_PER_MIN)
    st = {"names": len(uni), "pulled": 0, "rows": 0, "failed": 0, "had_history": 0}
    names = sorted(uni)
    for i in range(0, len(names), CHUNK):
        part = names[i:i + CHUNK]
        first = dict(session.execute(select(EquityBar.symbol, func.min(EquityBar.date))
                                     .where(EquityBar.symbol.in_(part)).group_by(EquityBar.symbol)).all())
        plan = {}
        for sym in part:
            f = first.get(sym)
            if f is not None and f <= since + timedelta(days=7):
                st["had_history"] += 1
                continue
            plan[sym] = (f - timedelta(days=1)) if f is not None else end

        def one(sym: str, plan=plan) -> list[dict]:  # noqa: ANN001
            for attempt in range(3):
                pace.wait()
                try:
                    raw = client.fmp("historical-price-eod/full",
                                     {"symbol": sym, "from": since.isoformat(), "to": plan[sym].isoformat()})
                    raw = raw.get("historical", raw) if isinstance(raw, dict) else raw
                    return parse.bar_rows(sym, [r for r in raw or [] if isinstance(r, dict)])
                except Exception as exc:  # noqa: BLE001
                    if attempt == 2:
                        log.warning("exchange_breadth.history_failed", symbol=sym, error=str(exc)[:120])
                    sleep(1.0 + attempt)
            return []

        with ThreadPoolExecutor(WORKERS) as ex:
            pulled = list(ex.map(one, sorted(plan)))
        rows = [{k: r[k] for k in ("symbol", "date", "open", "high", "low", "close", "volume")}
                for b in pulled for r in b]
        st["pulled"] += len(plan)
        st["failed"] += sum(1 for b in pulled if not b)
        if rows:
            ins = store._ins(session)  # noqa: SLF001
            for j in range(0, len(rows), 2000):
                session.execute(ins(EquityBar).values(rows[j:j + 2000])
                                .on_conflict_do_nothing(index_elements=["symbol", "date"]))
            session.commit()
            st["rows"] += len(rows)
        log.info("exchange_breadth.history_progress", done=min(i + CHUNK, len(names)), of=len(names), **st)
    return st


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=5, help="sessions to (re)write, default 5")
    ap.add_argument("--backfill", type=int, default=0, help="sessions of history to write (one-off), e.g. 260")
    ap.add_argument("--refetch", action="store_true", help="pull the full ~420 days for every name (old behaviour)")
    ap.add_argument("--no-store", action="store_true", help="do not use / fill equity_bars (pre-batch5 path)")
    ap.add_argument("--since", type=date.fromisoformat,
                    help="bars only: back-fill every name's history to this date (e.g. 2023-01-01), no breadth")
    a = ap.parse_args()
    settings = get_settings()
    with make_session_factory(settings)() as session:
        if a.since:
            from trading_intel.clients.cvforge import CVForgeClient

            client = CVForgeClient(settings, timeout=60.0)
            print(backfill_history(session, client, universe(client), a.since))
            return
        print(run(session, settings, days=a.days, backfill=a.backfill, refetch=a.refetch,
                  store_bars=not a.no_store))


if __name__ == "__main__":
    main()
