"""price_marks - created 2026-12-23. The prices that were stored nowhere, once per stock per day -> compass_daily px_*.

Mithil 12/22 "one close, one live, one open, one ATH, one low" and 12/23 "yes, build to fill the real gap". Three steps:
  splits    a stock whose open jumped is compared with the vendor's split-adjusted history; when that history is cleaner
            and agrees on the newest day, equity_bars is rewritten from it (12/23: SNDK still showed 977.69 the day before
            it opened at 110.92; quotes_daily never touches a settled bar). The replaced rows are kept in
            reports/archive/equity_bars, ``--restore-splits FILE`` puts them back.
  records   all-time high / low and highest / lowest close with their day, from equity_bars + equity_bars_week_old.
            A name whose price scale is still broken stays blank.
  ext       pre-market (04:00-09:30) and after-hours (close-20:00) high / low from CVForge /mas minute bars, one call per
            name for the missing days of the last 5 sessions, so a night the vendor is down is filled the next one.

Owner of px_post_*, px_ath* / px_atl*, px_hist_from, px_ext_src. px_pre_*: the price owner's first value at the bell is
replaced by the vendor's (px_ext_src set). Started by scripts/cvxmap/price_feed.py at 20:10, 23:30 and 01:30, no DSM task:
    python -m trading_intel.scheduler.jobs.price_marks [--days 5] [--steps splits,records,ext] [--check-splits-since 2023-01-01]
No signal (rule 4). About 15-25 minutes for 5,900 names."""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from trading_intel.clients.symbols import asset_type_of, vendor_symbol
from trading_intel.market import price_marks as M
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar, EquityBarWeekOld, EquityProfile
from trading_intel.scheduler.jobs.chain_bank import Pacer
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
SRC = "cvforge_mas"
KEEP = Path("reports/archive/equity_bars")
PACE, WORKERS, BATCH = 300, 4, 200
GIVE_UP = 25            # failures in a row = the vendor is down (12/23 04:00: every call 502)
SPAN_DAYS = 4           # calendar days per call: 24 h of minutes x 4 stays near the vendor's 5,000 rows
PROBE = "SPY"
COLS = ("open", "high", "low", "close", "volume")


def finished_evenings(now: datetime, n: int) -> list[date]:
    """The newest ``n`` sessions whose after-hours trading (to 20:00) is over, oldest first."""
    d = now.date() if now.time() >= time(20, 0) else now.date() - timedelta(days=1)
    out: list[date] = []
    while len(out) < n:
        if is_trading_session(d):
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def _batches(xs: Sequence[Any], n: int = BATCH) -> Iterable[Sequence[Any]]:
    return (xs[i:i + n] for i in range(0, len(xs), n))


def pull(fetch: Callable[[Any], Any], items: Sequence[Any], pacer: Any) -> Iterable[tuple[Any, Any]]:  # noqa: ANN401
    """(item, answer) as they come; a failed item is left out. Stops after GIVE_UP failures in a row."""
    def one(x: Any) -> tuple[Any, Any, str | None]:  # noqa: ANN401
        pacer.wait()
        try:
            return x, fetch(x), None
        except Exception as exc:  # noqa: BLE001 - one name must not cost the others
            return x, None, f"{type(exc).__name__}: {str(exc)[:120]}"

    row = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for part in _batches(items, WORKERS * 5):
            for x, ans, err in ex.map(one, part):
                row = row + 1 if err else 0
                if err:
                    log.warning("price_marks.fetch_failed", item=str(x)[:60], error=err)
                else:
                    yield x, ans
            if row >= GIVE_UP:
                raise ConnectionError(f"the vendor failed {row} times in a row: {err}")


# ── splits ───────────────────────────────────────────────────────────────────────────────────────────────
def _bars(session: Session, syms: Sequence[str], since: date | None = None) -> dict[str, dict[date, M.Bar]]:
    q = select(EquityBar.symbol, EquityBar.date, EquityBar.open, EquityBar.high, EquityBar.low, EquityBar.close).where(
        EquityBar.symbol.in_(syms), EquityBar.close.is_not(None)).order_by(EquityBar.symbol, EquityBar.date)
    out: dict[str, dict[date, M.Bar]] = {s: {} for s in syms}
    for s, *b in session.execute(q if since is None else q.where(EquityBar.date >= since)):
        out[s][b[0]] = tuple(b)
    return out


def jumped(session: Session, syms: Sequence[str], since: date) -> list[str]:
    """Names with an overnight step on or after ``since``."""
    out = []
    for part in _batches(syms):
        for s, b in _bars(session, part, since - timedelta(days=7)).items():
            if any(d >= since for d in M.steps(list(b.values()))):
                out.append(s)
    return out


def _keep(rows: list[dict], keep_dir: Path) -> Path:
    keep_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{eastern_now():%Y%m%d_%H%M%S}"
    path = next(p for i in range(99) if not (p := keep_dir / f"splits_{stamp}_{i}.jsonl.gz").exists())
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.writelines(json.dumps(r, default=str) + "\n" for r in rows)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        if sum(1 for _ in fh) != len(rows):
            raise RuntimeError(f"copy {path} is incomplete, nothing rewritten")
    return path


def fix_splits(session: Session, history: Callable[[str, date], Any], since: date, *, pacer: Any,  # noqa: ANN401
               keep_dir: Path = KEEP) -> dict:
    """``history(symbol, first day needed)`` -> the vendor's split-adjusted daily frame (date, open, high, low, close, volume)."""
    syms = list(session.execute(select(EquityBar.symbol).where(EquityBar.date >= since).distinct()).scalars())
    want = [s for s in jumped(session, sorted(syms), since) if asset_type_of(s) != "index"]
    fixed, left, copies = {}, {}, []
    first = {s: d for part in _batches(want) for s, d in session.execute(
        select(EquityBar.symbol, func.min(EquityBar.date)).where(EquityBar.symbol.in_(part)).group_by(EquityBar.symbol))}
    for sym, df in pull(lambda s: history(s, first[s]), want, pacer):
        vend, vol = {}, {}
        for r in df.to_dict("records") if df is not None and len(df) else []:
            d = r["date"].date() if hasattr(r["date"], "date") else r["date"]
            vend[d] = (d, *(float(r[c]) if r[c] == r[c] and r[c] is not None else None for c in COLS[:4]))
            vol[d] = int(r["volume"] or 0)
        have = _bars(session, [sym])[sym]
        days, why = M.restate(have, vend)
        if not days:
            left[sym] = why
            continue
        old = [dict(zip(("symbol", "date", *COLS), r, strict=True)) for r in session.execute(select(
            EquityBar.symbol, EquityBar.date, *[getattr(EquityBar, c) for c in COLS]).where(
            EquityBar.symbol == sym, EquityBar.date.in_(days)))]
        copies.append(str(_keep(old, keep_dir)))
        session.execute(update(EquityBar), [
            {"symbol": sym, "date": d, "volume": vol[d], **dict(zip(COLS[:4], vend[d][1:], strict=True))} for d in days])
        session.commit()
        fixed[sym] = len(days)
        log.info("price_marks.split_fixed", symbol=sym, days=len(days), first=str(days[0]), last=str(days[-1]), copy=copies[-1])
    return {"checked": len(want), "fixed": fixed, "real_moves": sum(w == "same" for w in left.values()),
            "not_fixed": {s: w for s, w in left.items() if w != "same"}}


def restore_splits(session: Session, path: Path) -> int:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh]
    session.execute(update(EquityBar), [{**r, "date": date.fromisoformat(r["date"])} for r in rows])
    session.commit()
    return len(rows)


# ── records ──────────────────────────────────────────────────────────────────────────────────────────────
def save_records(session: Session, day: date) -> dict:
    """The records of every compass name with a bar on ``day``, as of that day."""
    syms = sorted(session.execute(select(CompassDaily.symbol).join(EquityBar, (EquityBar.symbol == CompassDaily.symbol) & (
        EquityBar.date == CompassDaily.date)).where(CompassDaily.date == day)).scalars())
    n, broken = 0, []
    for part in _batches(syms):
        bars = _bars(session, part)
        old: dict[str, list[M.Bar]] = {}
        W = EquityBarWeekOld  # noqa: N806
        for s, *b in session.execute(select(W.symbol, W.week, W.open, W.high, W.low, W.close).where(
                W.symbol.in_(part)).order_by(W.symbol, W.week)):
            old.setdefault(s, []).append(tuple(b))
        marks = {s: (d, c) for s, d, c in session.execute(select(
            EquityProfile.symbol, EquityProfile.hist_ref_date, EquityProfile.hist_ref_close).where(EquityProfile.symbol.in_(part)))}
        rows = []
        for s in part:
            daily = [b for d, b in bars[s].items() if d <= day]
            ref, k = marks.get(s) or (None, None), 1.0
            now = bars[s].get(ref[0]) if ref[0] else None
            if now and ref[1] and abs(now[4] / ref[1] - 1) > M.SAME:      # split since the weekly bars were pulled
                k = now[4] / ref[1]
            weekly = [(w[0], *(v * k if v is not None else None for v in w[1:])) for w in old.get(s, [])
                      if daily and w[0] < daily[0][0]]
            r = M.records([*weekly, *daily])
            if r is None:
                broken.append(s)
                r = dict.fromkeys(("px_ath", "px_ath_close", "px_atl", "px_atl_close", "px_ath_on", "px_ath_close_on",
                                   "px_atl_on", "px_atl_close_on", "px_hist_from"))
            rows.append({"symbol": s, "date": day, **r})
        if rows:
            session.execute(update(CompassDaily), rows)
            session.commit()
        n += len(rows)
        session.expunge_all()
    return {"day": day.isoformat(), "names": n, "blank_price_scale_broken": broken}


# ── pre-market and after-hours ───────────────────────────────────────────────────────────────────────────
def save_ext(session: Session, minutes: Callable[[str, date, date], list[dict]], days: Sequence[date], *, pacer: Any) -> dict:  # noqa: ANN401
    """``minutes(symbol, first, last)`` -> the vendor's minute bars. Only days it already serves to the evening's end."""
    probe = [b for d in days for b in minutes(PROBE, d, d)]
    served = [d for d in days if (t := M.last_minute(probe, d)) and t >= M.evening_end(d) - timedelta(minutes=30)]
    if not served:
        return {"served": [], "note": "the vendor does not serve these evenings yet"}
    need: dict[str, list[date]] = {}
    for s, d in session.execute(select(CompassDaily.symbol, CompassDaily.date).where(
            CompassDaily.date.in_(served), CompassDaily.px_ext_src.is_(None)).order_by(CompassDaily.symbol, CompassDaily.date)):
        if asset_type_of(s) != "index":
            need.setdefault(s, []).append(d)
    calls = []
    for s, ds in need.items():
        part = [ds[0]]
        for d in ds[1:]:
            if (d - part[0]).days >= SPAN_DAYS:
                calls.append((s, part))
                part = []
            part.append(d)
        calls.append((s, part))
    n = traded = 0
    rows: list[dict] = []

    def flush() -> None:
        if rows:
            session.execute(update(CompassDaily), rows)
            session.commit()
            rows.clear()

    try:
        for (s, ds), bars in pull(lambda c: minutes(c[0], c[1][0], c[1][-1]), calls, pacer):
            for d, m in M.ext_marks(bars, ds).items():
                rows.append({"symbol": s, "date": d, "px_ext_src": SRC, **m})
                n += 1
                traded += any(v is not None for v in m.values())
            if len(rows) >= BATCH:
                flush()
    finally:
        flush()
    return {"served": [str(d) for d in served], "name_days": n, "with_trades": traded, "wanted": sum(map(len, need.values()))}


# ── run ──────────────────────────────────────────────────────────────────────────────────────────────────
def run(session: Session, client: Any, *, now: datetime | None = None, n_days: int = 5,  # noqa: ANN401
        steps: Sequence[str] = ("splits", "records", "ext"), since: date | None = None, pacer: Any = None) -> dict:  # noqa: ANN401
    from trading_intel.clients.fmp_prices import FmpPriceSource

    now = (now or eastern_now()).replace(tzinfo=None)
    pacer = pacer or Pacer(PACE)
    days = finished_evenings(now, n_days)
    prices = FmpPriceSource(client)

    def minutes(sym: str, first: date, last: date) -> list[dict]:
        df = client.aggs(vendor_symbol(sym, "cvforge"), frm=first.isoformat(), to=last.isoformat(), multiplier=1,
                         timespan="minute", limit=5000)
        return df.to_dict("records")

    def history(sym: str, first: date) -> Any:  # noqa: ANN401
        return prices.daily_history(sym, period="5y" if (now.date() - first).days < 1800 else "max")

    todo = {"splits": lambda: fix_splits(session, history, since or days[max(0, len(days) - 3)], pacer=pacer),
            "records": lambda: save_records(session, days[-1]),
            "ext": lambda: save_ext(session, minutes, days, pacer=pacer)}
    out: dict[str, Any] = {"errors": []}
    for name in steps:
        try:
            out[name] = todo[name]()
        except Exception as exc:  # noqa: BLE001 - the records do not wait for a vendor that is down
            session.rollback()
            log.error("price_marks.step_failed", step=name, error=f"{type(exc).__name__}: {str(exc)[:200]}")
            out["errors"].append(f"{name}: {type(exc).__name__}: {str(exc)[:200]}")
        print("price_marks", name, json.dumps(out.get(name), default=str)[:1500], flush=True)
    return out


def check(session: Session) -> dict:
    """What the ship prints as proof."""
    day = session.execute(select(func.max(CompassDaily.date)).where(CompassDaily.px_hist_from.is_not(None))).scalar()
    ext = session.execute(select(func.max(CompassDaily.date)).where(CompassDaily.px_ext_src.is_not(None))).scalar()

    def count(col: Any, d: date | None) -> int:  # noqa: ANN401
        return session.execute(select(func.count()).select_from(CompassDaily).where(CompassDaily.date == d, col.is_not(None))).scalar() or 0

    from trading_intel.market.prices import day_card

    c = day_card(session, "NVDA", day) if day else {}
    return {"records_day": str(day), "records": count(CompassDaily.px_ath, day), "ext_day": str(ext),
            "ext": count(CompassDaily.px_ext_src, ext), "NVDA": {k: (v.get("value"), str(v.get("on") or "")) for k, v in c.items()
                                                              if isinstance(v, dict)}}


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="price_marks")
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--steps", default="splits,records,ext")
    ap.add_argument("--check-splits-since", type=date.fromisoformat, metavar="DAY")
    ap.add_argument("--restore-splits", type=Path, metavar="FILE")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    st = get_settings()
    with make_session_factory(st)() as session:
        if a.check:
            print("price_marks.check", json.dumps(check(session), default=str))
            return 0
        if a.restore_splits:
            print("price_marks.restored", restore_splits(session, a.restore_splits))
            return 0
        out = run(session, CVForgeClient(st, timeout=45.0), n_days=a.days, steps=a.steps.split(","), since=a.check_splits_since)
    from trading_intel.scheduler import track

    track.report(rows_attempted=(out.get("ext") or {}).get("wanted"), rows_written=(out.get("ext") or {}).get("name_days"))
    return 1 if out["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
