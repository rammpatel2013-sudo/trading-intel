"""Factor desk feed (2026-12-14): Leadership ratios + Macro sensitivities -> the cockpit "Leadership & macro" page.

Reads equity_bars only (end-of-day closes we already store; no vendor call except a one-time history top-up for funds
that hold under ~9 months of bars, e.g. XLG / SPHB / SPLV / SPMO / SPHQ / SPYV added in Dec 2026). Maths in
trading_intel/equity/factor_desk.py. Writes into the cockpit data folder:
    desk/leadership.json              12 ratios, rotation-map trails
    desk/factors.json                 8 style factors vs SPY (same shape as leadership)
    desk/crowding.json                crowding score per fund (run, stretch, calls rich)
    desk/fundamentals.json            sector medians: revenue / EPS growth, margins, P/E
    desk/macro/<SYM>.json             12 driver sensitivities for one name
    desk/index.json                   the names that have a macro file (for the search box) + as-of
    desk.html                         the page (copied from scripts/cvxmap/factor_desk.html)
Runs nightly at the end of the divergence scan (DSM "breadth" chain, after the day's bars) - no new task.
Manual:  bash scripts/nas/run_job.sh factor_desk
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import date, timedelta
from pathlib import Path

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.citrini import FOREIGN
from trading_intel.equity import factor_desk as FD

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "factor_desk.html"
DAYS = 420                 # calendar days of closes loaded (~290 sessions: 63 warm-up + 126 range + 6M shown)
MIN_DVOL = 100_000_000     # macro files for stocks / funds trading $100M+ a day (20-day average) ...
ALWAYS = ("SPY", "QQQ", "RSP", "IWM", "DIA", "MDY", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB",
          "XLRE", "XLC", "SMH", "KRE", "IBIT", "GLD", "TLT", "HYG", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META",
          "TSLA")      # ... plus these, always
TOPUP_FROM = "2025-01-01"


def _write(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def load_closes(session: Session, syms: list[str], since: date, day: date) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for k in range(0, len(syms), 400):
        for s, d, c in session.execute(text(
                "select symbol, date, close from equity_bars where symbol = any(:s) and date >= :f and date <= :d"),
                {"s": syms[k:k + 400], "f": since, "d": day}).all():
            if c is not None:
                out.setdefault(s, {})[d.isoformat()] = float(c)
    return out


def load_skew(session: Session, syms: list[str], since: date, day: date) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for s, d, v in session.execute(text(
            "select symbol, date, skew25 from compass_daily where symbol = any(:s) and date >= :f and date <= :d "
            "and skew25 is not null"), {"s": syms, "f": since, "d": day}).all():
        out.setdefault(s, {})[d.isoformat()] = float(v)
    return out


FUND_DVOL = 20_000_000
_KEEP_AS_IS = ("symbol", "period_end")


def _num_row(r) -> dict:
    """One equity_fundamentals row with its numbers as floats; symbol and period_end kept as they are.

    12/18/2026 fix: the old line turned every column but period_end into a float, so the symbol 'A' (Agilent)
    stopped the job with "could not convert string to float: 'A'".
    """
    return {k: (float(v) if v is not None and k not in _KEEP_AS_IS else v) for k, v in r.items()}


def fundamentals_step(session: Session, day: date) -> dict:
    """Sector medians from equity_fundamentals (quarters public by ``day``) + equity_profiles sector + last close."""
    names = session.execute(text("""
        select b.symbol, p.sector, (array_agg(b.close order by b.date desc))[1] px
        from equity_bars b join equity_profiles p on p.symbol = b.symbol
        where b.date > :f and b.date <= :d and p.sector is not null and coalesce(p.is_etf, false) = false
        group by b.symbol, p.sector having avg(b.volume * b.close) >= :m"""),
        {"f": day - timedelta(days=30), "d": day, "m": FUND_DVOL}).all()
    sector_of = {s: sec for s, sec, _ in names}
    price = {s: float(px) for s, _, px in names if px is not None}
    q: dict[str, list[dict]] = {}
    syms = list(sector_of)
    for k in range(0, len(syms), 500):
        for r in session.execute(text("""
            select symbol, period_end, revenue, operating_income, eps_diluted from equity_fundamentals
            where symbol = any(:s) and coalesce(available_date, period_end + 45) <= :d and period_end >= :f
            order by symbol, period_end"""), {"s": syms[k:k + 500], "d": day, "f": day - timedelta(days=1000)}).mappings():
            q.setdefault(r["symbol"], []).append(_num_row(r))
    comp = {s: FD.company_fund(v[-9:], price.get(s)) for s, v in q.items()}
    out = FD.fundamentals({s: c for s, c in comp.items() if c}, sector_of)
    out["asof"] = day.isoformat()
    out["names"] = sum(1 for c in comp.values() if c)
    return out


def universe(session: Session, day: date) -> list[str]:
    rows = session.execute(text("""
        select symbol from (select symbol, avg(volume*close) dv from equity_bars
          where date > :f and date <= :d group by symbol) x where dv >= :m"""),
        {"f": day - timedelta(days=30), "d": day, "m": MIN_DVOL}).scalars().all()
    return sorted((set(rows) - FOREIGN) | set(ALWAYS))


def top_up(session: Session, syms: list[str], day: date) -> list[str]:
    """One-time history for funds with too few bars (FMP daily bars via the equity source). Idempotent."""
    short = [s for s, n in session.execute(text(
        "select symbol, count(*) from equity_bars where symbol = any(:s) and date >= :f group by symbol"),
        {"s": syms, "f": day - timedelta(days=DAYS)}).all() if n < 180]
    short += [s for s in syms if s not in {r[0] for r in session.execute(text(
        "select distinct symbol from equity_bars where symbol = any(:s)"), {"s": syms}).all()}]
    if not short:
        return []
    try:
        from trading_intel.clients.equity_data import default_source
        from trading_intel.equity import parse, store
        from trading_intel.memory.models_equity import EquityBar

        src = default_source()
        got = src.fetch_many(short, lambda s: src.bars(s, TOPUP_FROM), label="bars")
        for s, raw in got.items():
            store.upsert(session, EquityBar, parse.bar_rows(s, raw), ["symbol", "date"], commit=False, chunk=2000)
        session.commit()
        return sorted(got)
    except Exception as exc:  # noqa: BLE001 - the boards still draw with the history we have
        session.rollback()
        log.warning("factor_desk.top_up_failed", error=str(exc)[:200], syms=short)
        return []


def run(session: Session, day: date | None = None, data_dir: Path | None = None) -> dict:
    from trading_intel.timeutils import eastern_today

    day = day or eastern_today()
    folder = (data_dir or DATA)
    funds = sorted(set(FD.PAIR_FUNDS) | set(FD.DRIVER_FUNDS) | set(FD.FACTOR_FUNDS) | {s for s, _ in FD.CROWD_FUNDS})
    topped = top_up(session, funds, day)
    since = day - timedelta(days=DAYS)
    fc = load_closes(session, funds, since, day)
    lead = FD.leadership(fc)
    lead["topped_up"] = topped
    _write(folder / "desk" / "leadership.json", lead)
    _write(folder / "desk" / "factors.json", FD.factors(fc))
    _write(folder / "desk" / "crowding.json", FD.crowding(fc, load_skew(session, [s for s, _ in FD.CROWD_FUNDS], since, day)))
    _write(folder / "desk" / "fundamentals.json", fundamentals_step(session, day))
    days, D = FD.driver_returns(fc)
    names = universe(session, day)
    nc = load_closes(session, names, since, day)
    done = []
    for s in names:
        obj = FD.macro_one(nc.get(s) or {}, days, D)
        if obj:
            obj["sym"] = s
            _write(folder / "desk" / "macro" / f"{s}.json", obj)
            done.append(s)
    keep = set(f"{s}.json" for s in done)
    for old in (folder / "desk" / "macro").glob("*.json"):
        if old.name not in keep:
            old.unlink()
    _write(folder / "desk" / "index.json", {"asof": days[-1] if days else None, "names": done,
                                            "drivers": [{"k": k, "title": t, "about": a} for k, t, a, _ in FD.DRIVERS]})
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "desk.html")
    return {"asof": days[-1] if days else None, "pairs": sum(p["found"] for p in lead["pairs"]), "macro_names": len(done),
            "topped_up": topped}


def main() -> None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as session:
        print(run(session))


if __name__ == "__main__":
    main()
