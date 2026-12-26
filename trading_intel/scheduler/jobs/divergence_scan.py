"""Weekly RSI + MACD divergence scan -> data/divergence.json (+ divergence.html copy) for the cockpit Divergence tab
(2026-12-03). Pure read of equity_bars + equity_profiles (the stage scan's bars); no vendor call, no new table.

Universe: last close $5-50, 20-session average volume >= 1M shares and >= $20M a day, a bar on the latest session.
Run nightly after the stage scan (DSM "breadth": `... ; run_job.sh divergence_scan`). Logic: trading_intel/equity/divergence.py.
"""

from __future__ import annotations

import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.citrini import FOREIGN
from trading_intel.equity import divergence as dv
from trading_intel.timeutils import eastern_today

ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "divergence.html"
HISTORY_DAYS = 800  # ~110 weeks: MACD warm-up + 45-week search
CHUNK = 300

UNIVERSE_SQL = text("""
with r as (
  select symbol, date, close, volume,
         row_number() over (partition by symbol order by date desc) rn
  from equity_bars where date >= :since and date <= :day)
select r.symbol,
       max(case when rn = 1 then close end) as last,
       max(case when rn = 1 then date end) as d,
       avg(volume) filter (where rn <= 20) as avgvol,
       avg(volume * close) filter (where rn <= 20) as dvol
from r group by r.symbol""")


def load_universe(session: Session, day: date) -> tuple[date | None, list[dict]]:
    rows = session.execute(UNIVERSE_SQL, {"since": day - timedelta(days=40), "day": day}).all()
    if not rows:
        return None, []
    latest = max(r.d for r in rows if r.d is not None)
    prof = {r.symbol: r for r in session.execute(text(
        "select symbol, name, sector, industry, is_etf from equity_profiles")).all()}
    out = []
    for r in rows:
        if r.symbol in FOREIGN or r.d != latest or r.last is None or r.avgvol is None or r.dvol is None:
            continue
        if not (dv.PRICE_MIN <= r.last <= dv.PRICE_MAX and r.avgvol >= dv.VOL_MIN and r.dvol >= dv.DVOL_MIN):
            continue
        p = prof.get(r.symbol)
        if p is not None and p.is_etf:
            continue
        out.append({"sym": r.symbol, "last": float(r.last), "avgvol": float(r.avgvol), "dvol": float(r.dvol),
                    "name": p.name if p else None, "sector": p.sector if p else None,
                    "industry": p.industry if p else None})
    return latest, out


def load_bars(session: Session, syms: list[str], since: date, day: date) -> dict:
    acc: dict[str, list] = {}
    for k in range(0, len(syms), CHUNK):
        part = syms[k:k + CHUNK]
        res = session.execute(text(
            "select symbol, date, high, low, close from equity_bars "
            "where symbol = any(:s) and date >= :since and date <= :day order by symbol, date"),
            {"s": part, "since": since, "day": day}).all()
        for s, d, h, lo, c in res:
            acc.setdefault(s, []).append((d, h, lo, c))
    out = {}
    for s, rows in acc.items():
        nan = float("nan")
        out[s] = ([r[0] for r in rows],
                  np.array([nan if r[1] is None else r[1] for r in rows], float),
                  np.array([nan if r[2] is None else r[2] for r in rows], float),
                  np.array([nan if r[3] is None else r[3] for r in rows], float))
    return out


def run(session: Session, out_dir: Path | None = None, day: date | None = None) -> dict:
    day = day or eastern_today()
    latest, uni = load_universe(session, day)
    if latest is None:
        return {"error": "no bars"}
    bars = load_bars(session, [u["sym"] for u in uni], latest - timedelta(days=HISTORY_DAYS), latest)
    obj = dv.scan(uni, bars, latest)
    folder = out_dir or COCKPIT_DATA
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "divergence.tmp"
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(folder / "divergence.json")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "divergence.html")
    bt = backtest_step(session, [u["sym"] for u in uni], latest, folder)
    desk = desk_step(session, latest, folder)
    return {"asof": obj["asof"], "universe": obj["universe"], "hits": obj["hits"], **obj["count"], "backtest": bt,
            "desk": desk}


def desk_step(session: Session, latest: date, folder: Path) -> dict:
    """2026-12-14: Leadership & macro boards (jobs/factor_desk.py) from the same day's bars. Never fails the scan."""
    from trading_intel.scheduler.jobs import factor_desk

    try:
        return factor_desk.run(session, latest, folder)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return {"error": str(exc)[:200]}


BT_DAYS = 1600  # ~4.4 years of daily bars for the walk-forward backtest (70-week warm-up first)


def backtest_step(session: Session, syms: list[str], latest: date, folder: Path) -> dict:
    """2026-12-14: walk-forward backtest of the same rule -> divergence_bt.json (universe + Mag7). Never fails the scan."""
    from trading_intel.equity import divergence_bt as bt

    try:
        names = sorted(set(syms) | set(bt.MAG7))
        bars = load_bars(session, names, latest - timedelta(days=BT_DAYS), latest)
        obj = {"asof": latest.isoformat(), "horizons_weeks": list(bt.HORIZONS),
               "universe": bt.backtest(bars, syms), "mag7": bt.backtest(bars, list(bt.MAG7)),
               "caveats": ["universe = today's liquid $5-50 list: names that died are missing (survivorship)",
                           "weekly closes, no fills or costs; bear setups scored as a short",
                           "many names signal in the same selloff, so the counts overlap"]}
        tmp = folder / "divergence_bt.tmp"
        tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
        tmp.replace(folder / "divergence_bt.json")
        return {"names": obj["universe"]["names"], "mag7": obj["mag7"]["names"]}
    except Exception as exc:  # noqa: BLE001 - the scan's own file is already written
        return {"error": str(exc)[:200]}


def main() -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as session:
        print(run(session))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
