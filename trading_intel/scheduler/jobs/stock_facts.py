"""Weekly facts for EVERY NYSE + Nasdaq common stock (2026-12-22) - the filters the charts page's scans need.

Runs at the end of equity_weekly (DSM Saturday 07:15, no new task). First run by hand, about an hour:
    run_job.sh stock_facts                 everything
    python -m trading_intel.scheduler.jobs.stock_facts --only short --limit 20
Four parts, each on its own (one failing leaves the others):
  float    equity_profiles.shares_float / shares_out          FMP shares-float
  growth   equity_profiles.sales_yoy / eps_yoy / growth_q     FMP income-statement, latest quarter vs a year earlier.
           Kept off equity_fundamentals on purpose: that table is the S&P 1500 and the factor model reads all of it.
  history  equity_bars_week_old (weeks before 2023)           once per name; again when a split changed the scale
  short    short_interest_snapshots source finra_si_all       FINRA open data, the newest published settlement date
Idempotent (rule 5). A vendor miss keeps last week's value. Descriptors only (rule 4).
"""

from __future__ import annotations

import argparse
import uuid
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.equity import parse, store
from trading_intel.memory.models import ShortInterestSnapshot
from trading_intel.memory.models_equity import EquityBar, EquityBarWeekOld, EquityProfile
from trading_intel.scans.fields import yoy
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

BARS_START = date(2023, 1, 1)                 # equity_bars holds everything from here on
OLD_PARTS = (("2004-01-01", "2023-01-20"), ("1985-01-01", "2003-12-31"))
BATCH = 100
RATE = 5.0      # calls a second: leaves most of the shared data key to the live jobs
PARTS = ("float", "growth", "history", "short")


def names(session: Session) -> list[str]:
    """Common stocks with a price in the last two weeks of stored sessions."""
    last = session.execute(select(func.max(EquityBar.date))).scalar()
    if last is None:
        return []
    live = {s for (s,) in session.execute(
        select(EquityBar.symbol).where(EquityBar.date >= last - timedelta(days=14)).distinct())}
    prof = session.execute(select(EquityProfile.symbol, EquityProfile.is_etf)).all()
    return sorted(s for s, etf in prof if not etf and s in live)


def _num(x: Any) -> float | None:  # noqa: ANN401
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def float_row(sym: str, raw: dict) -> dict | None:
    fl, out = _num(raw.get("floatShares")), _num(raw.get("outstandingShares"))
    if not out or out <= 0:
        return None
    return {"symbol": sym, "shares_float": fl if fl and 0 < fl <= out * 1.02 else None, "shares_out": out}


def growth_row(sym: str, stmts: Sequence[dict]) -> dict | None:
    q = []
    for r in stmts:
        try:
            d = date.fromisoformat(str(r.get("date"))[:10])
        except ValueError:
            continue
        q.append((d, _num(r.get("revenue")), _num(r.get("epsDiluted", r.get("epsdiluted")))))
    if not q:
        return None
    return {"symbol": sym, "sales_yoy": yoy([(d, r) for d, r, _ in q]), "eps_yoy": yoy([(d, e) for d, _, e in q]),
            "growth_q": max(d for d, _, _ in q)}


def weekly(rows: Sequence[dict]) -> list[dict]:
    """Daily rows (any order) -> one bar per Monday-week."""
    out: dict[date, dict] = {}
    for r in sorted(rows, key=lambda x: x["date"]):
        wk = r["date"] - timedelta(days=r["date"].weekday())
        hi, lo = r["high"] or r["close"], r["low"] or r["close"]
        w = out.get(wk)
        if w is None:
            out[wk] = {"week": wk, "open": r["open"] or r["close"], "high": hi, "low": lo, "close": r["close"],
                       "volume": int(r["volume"] or 0)}
        else:
            w.update(high=max(w["high"], hi), low=min(w["low"], lo), close=r["close"],
                     volume=w["volume"] + int(r["volume"] or 0))
    return list(out.values())


def old_rows(sym: str, src: Any) -> tuple[list[dict], dict]:  # noqa: ANN401
    """(weekly bars before 2023, profile marks). The marks tie them to the vendor's price scale on the day pulled."""
    first = parse.bar_rows(sym, src.old_bars(sym, *OLD_PARTS[0]))
    days = [r for r in first if r["close"]]
    ref = min((r for r in days if r["date"] >= BARS_START), key=lambda r: r["date"], default=None)
    old = [r for r in days if r["date"] < BARS_START]
    if old and min(r["date"] for r in old) <= date(2004, 1, 31):
        old += [r for r in parse.bar_rows(sym, src.old_bars(sym, *OLD_PARTS[1])) if r["close"]]
    mark = {"symbol": sym, "hist_ref_date": ref["date"] if ref else BARS_START,
            "hist_ref_close": ref["close"] if ref else None}
    return [{"symbol": sym, **w} for w in weekly(old)], mark


def need_history(session: Session, syms: Sequence[str]) -> list[str]:
    """Never pulled, or equity_bars now shows another price for the marked day (a split re-scaled it)."""
    marks = {s: (d, c) for s, d, c in session.execute(select(
        EquityProfile.symbol, EquityProfile.hist_ref_date, EquityProfile.hist_ref_close))}
    want = {(s, marks[s][0]) for s in syms if marks.get(s) and marks[s][0] and marks[s][1]}
    px = {}
    for d in {d for _, d in want}:
        px.update({(s, d): c for s, c in session.execute(
            select(EquityBar.symbol, EquityBar.close).where(EquityBar.date == d))})
    out = []
    for s in syms:
        d, c = marks.get(s) or (None, None)
        now = px.get((s, d))
        if d is None or (c and now and abs(now / c - 1) > 0.02):
            out.append(s)
    return out


def _each(session: Session, src: Any, syms: Sequence[str], fetch: Callable, make: Callable, label: str) -> int:  # noqa: ANN401
    n, now = 0, eastern_now().replace(tzinfo=None, microsecond=0)
    for i in range(0, len(syms), BATCH):
        got = src.fetch_many(syms[i:i + BATCH], fetch, label=label)
        rows = [r for s, v in got.items() if v and (r := make(s, v))]
        n += store.upsert(session, EquityProfile, [{**r, "facts_at": now} for r in rows], ["symbol"])
    return n


def fill_history(session: Session, src: Any, syms: Sequence[str]) -> int:  # noqa: ANN401
    n, now = 0, eastern_now().replace(tzinfo=None, microsecond=0)
    for i in range(0, len(syms), 25):
        for _, (bars, mark) in src.fetch_many(syms[i:i + 25], lambda s: old_rows(s, src), label="old_bars").items():
            n += store.upsert(session, EquityBarWeekOld, [{**b, "ingested_at": now} for b in bars],
                              ["symbol", "week"], commit=False)
            store.upsert(session, EquityProfile, [mark], ["symbol"], commit=False)
        session.commit()
    return n


def fill_short(session: Session, syms: Sequence[str], day: date, fetch: Callable[[date], list[dict]]) -> dict:
    from trading_intel.clients.finra import settlement_dates

    ours = {s.replace("-", "").replace(".", ""): s for s in syms}     # FINRA writes BRK.B as BRKB
    ours.update({s: s for s in syms})
    for settle in settlement_dates(day):
        have = session.execute(select(func.count()).select_from(ShortInterestSnapshot).where(
            ShortInterestSnapshot.source == "finra_si_all", ShortInterestSnapshot.ts == settle)).scalar()
        if have:
            return {"settle": str(settle), "rows": 0, "have": have}
        rows = {}
        for r in fetch(settle):
            sym, si = ours.get(str(r.get("symbolCode") or "").upper().replace("/", "").replace(".", "")), \
                _num(r.get("currentShortPositionQuantity"))
            if sym and si is not None:
                rows[sym] = {"symbol": sym, "ts": settle, "source": "finra_si_all", "short_interest": si,
                             "avg_daily_volume": _num(r.get("averageDailyVolumeQuantity")),
                             "days_to_cover": _num(r.get("daysToCoverQuantity")), "settlement_date": settle}
        if len(rows) >= max(1, len(syms) // 2):
            return {"settle": str(settle), "rows": store.upsert(session, ShortInterestSnapshot, list(rows.values()),
                                                                 ["symbol", "ts", "source"])}
    return {"error": "no_settlement_file"}


def run(session: Session, settings: Any = None, *, src: Any = None, day: date | None = None,  # noqa: ANN401
        only: Sequence[str] = PARTS, limit: int | None = None, short: Callable | None = None) -> dict:
    day = day or eastern_now().date()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="stock_facts")
    if src is None:
        from trading_intel.clients.cvforge import CVForgeClient
        from trading_intel.clients.equity_data import EquityDataSource

        src = EquityDataSource(CVForgeClient(settings, timeout=60.0), per_sec=RATE)
    if short is None:
        from trading_intel.clients.finra import short_interest_all as short
    syms = names(session)[:limit]
    steps: dict[str, Callable[[], Any]] = {
        "short": lambda: fill_short(session, syms, day, short),
        "float": lambda: _each(session, src, syms, src.shares_float, float_row, "float"),
        "growth": lambda: _each(session, src, syms, src.income, growth_row, "growth"),
        "history": lambda: fill_history(session, src, need_history(session, syms)),
    }
    out: dict[str, Any] = {"names": len(syms)}
    for k, fn in steps.items():
        if k not in only:
            continue
        try:
            out[k] = fn()
        except Exception as exc:  # noqa: BLE001 - one part failing leaves the others
            session.rollback()
            out[k] = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
            bound.warning("stock_facts.part_failed", part=k, error=str(exc)[:200])
        bound.info("stock_facts.part", part=k, result=out[k])
    return out


def main() -> None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--only", default=",".join(PARTS))
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    st = get_settings()
    with make_session_factory(st)() as session:
        print(run(session, st, only=a.only.split(","), limit=a.limit))


if __name__ == "__main__":
    main()
