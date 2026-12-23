"""Repair rows that were stored wrong before the 2026-12-23 database fixes. By hand / once by the ship, never scheduled.

    python -m trading_intel.scheduler.jobs.foundation_heal --bars          weekend bars out of equity_bars (copy kept)
    python -m trading_intel.scheduler.jobs.foundation_heal --restore-bars FILE    put them back
    python -m trading_intel.scheduler.jobs.foundation_heal --gamma 35      closing gamma of the last 35 days without the
                                                                           contracts that expired that day
    python -m trading_intel.scheduler.jobs.foundation_heal --gate 20       market gate of the last 20 sessions
    python -m trading_intel.scheduler.jobs.foundation_heal --stream 14     SPY / QQQ / IWM / DIA stream minutes saved one
                                                                           field off, and those days' auction numbers

Bars: only Saturday / Sunday rows go (no US or Toronto stock trades then). Each is written to a dated file first; nothing
is deleted if that fails. The 31 stock bars of Sunday 12/06 were copies of Monday 12/07. Gamma: raw contracts
(``greeks_chain``) are only read; the totals in ``greeks_snapshots`` and the ``gex`` / ``gex_flip`` columns of
``compass_daily`` are re-made with the same functions the nightly job uses. Every step can be run again.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE, surviving
from trading_intel.desk.gamma import closing_ts
from trading_intel.greeks.exposures import compute_exposures, positioning_extras
from trading_intel.greeks.flip_point import gex_flip
from trading_intel.greeks.roots import plain_only
from trading_intel.memory.models import GreeksChain, GreeksSnapshot
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar
from trading_intel.timeutils import eastern_now, eastern_today, is_trading_session

log = structlog.get_logger(__name__)
KEEP = Path("reports/archive/equity_bars")
COLS = ("symbol", "date", "open", "high", "low", "close", "volume", "market_cap", "close_src")
CHAIN = ("symbol", "root", "expiry", "strike", "cp", "iv", "delta", "gamma", "vanna", "charm", "oi", "volume", "gxoi", "dxoi",
         "spot")


def clean_bars(session: Session, keep_dir: Path = KEEP) -> dict:
    """Weekend rows out of ``equity_bars``, after a copy is on disk."""
    days = [d for (d,) in session.execute(select(EquityBar.date).distinct()) if d.weekday() >= 5]
    if not days:
        return {"removed": 0}
    rows = [dict(zip(COLS, r, strict=True)) for r in session.execute(
        select(*[getattr(EquityBar, c) for c in COLS]).where(EquityBar.date.in_(days))).all()]
    keep_dir.mkdir(parents=True, exist_ok=True)
    path = keep_dir / f"weekend_bars_{eastern_today():%Y%m%d}.jsonl.gz"
    n = 1
    while path.exists():          # never write over an earlier copy
        n += 1
        path = keep_dir / f"weekend_bars_{eastern_today():%Y%m%d}_{n}.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.writelines(json.dumps(r, default=str) + "\n" for r in rows)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        if sum(1 for _ in fh) != len(rows):
            raise RuntimeError(f"copy {path} is incomplete, nothing deleted")
    session.execute(delete(EquityBar).where(EquityBar.date.in_(days)))
    session.commit()
    return {"removed": len(rows), "days": len(days), "names": len({r["symbol"] for r in rows}), "copy": str(path)}


def restore_bars(session: Session, path: Path) -> int:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh]
    for r in rows:
        r["date"] = date.fromisoformat(r["date"])
        if session.get(EquityBar, (r["symbol"], r["date"])) is None:
            session.add(EquityBar(**r))
    session.commit()
    return len(rows)


def totals(g: pd.DataFrame, sym: str, ts) -> dict | None:  # noqa: ANN001
    """The bank's totals for one stored chain, without what expired that day. None = nothing live left."""
    g = plain_only(g, sym)
    spot = g["spot"].dropna().median()
    if not spot or not spot > 0:
        return None
    ch = g.rename(columns={"cp": "opt_kind", "expiry": "expiration"}).copy()
    ch["opt_kind"] = ch["opt_kind"].map({"C": "call", "P": "put"})
    ch["underlying_price"] = spot
    ch = surviving(ch[(ch["iv"] > 0) & (ch["iv"] < 5)], ts)
    if ch.empty:
        return None
    ex = compute_exposures(ch, float(spot)) or {}
    out = {k: ex.get(k) for k in ("gex_total", "dex_total", "vex_total", "chex_total", "atm_iv")}
    try:
        out["gex_flip"] = gex_flip(ch, float(spot))
    except Exception:  # noqa: BLE001 - a flip that cannot be found stays empty, as in the nightly job
        out["gex_flip"] = None
    out["dex_flip"] = positioning_extras(ch, float(spot)).get("dex_flip")
    return {k: (float(v) if v is not None and pd.notna(v) else None) for k, v in out.items()}


def heal_gamma(session: Session, days: int) -> dict:
    """Only names that had contracts expiring that day; the rest were right."""
    c, sn, out = GreeksChain, GreeksSnapshot, {}
    end = eastern_today()
    for k in range(days, -1, -1):
        day = end - timedelta(days=k)
        ts = closing_ts(session, day) if is_trading_session(day) else None
        if ts is None:
            continue
        names = sorted(session.execute(select(sn.symbol).where(sn.source == BANK_SOURCE, sn.ts == ts)).scalars())
        n = 0
        for i in range(0, len(names), 40):
            part = names[i : i + 40]
            hit = sorted(session.execute(select(c.symbol).where(c.symbol.in_(part), c.ts == ts, c.source == BANK_SOURCE,
                                                                c.expiry <= day).distinct()).scalars())
            if not hit:
                continue
            df = pd.DataFrame(session.execute(select(*[getattr(c, x) for x in CHAIN]).where(
                c.symbol.in_(hit), c.ts == ts, c.source == BANK_SOURCE)).all(), columns=list(CHAIN))
            num = [x for x in CHAIN if x not in ("symbol", "root", "expiry", "cp")]
            df[num] = df[num].apply(pd.to_numeric, errors="coerce")
            df["expiry"] = pd.to_datetime(df["expiry"])
            for sym, one in df.groupby("symbol"):
                v = totals(one, str(sym), ts)
                if v is None:
                    continue
                session.execute(update(sn).where(sn.symbol == sym, sn.ts == ts, sn.source == BANK_SOURCE).values(**v))
                session.execute(update(CompassDaily).where(CompassDaily.symbol == sym, CompassDaily.date == day,
                                                           CompassDaily.gex.is_not(None))
                                .values(gex=v["gex_total"], gex_flip=v["gex_flip"]))
                n += 1
            session.commit()
        out[day.isoformat()] = n
        print("foundation_heal.gamma", day, n, flush=True)
    return out


def heal_gate(session: Session, sessions: int) -> dict:
    """Gate rows of the last ``sessions`` days + tonight's candidate list, from the clean price table."""
    from trading_intel.equity import pipeline as pl

    r = pl.compute(session, eastern_today(), write_days=sessions, gate_days=sessions)
    g = r.get("gate") or {}
    return {"day": str(r.get("day")), "color": g.get("color"), "above_50": g.get("pct_above_50"),
            "above_200": g.get("pct_above_200"), "candidates": len(r.get("candidates") or [])}


def shifted(ts: datetime, o: float | None, c: float | None, v: float | None) -> bool:
    """A Schwab stock bar saved one field off: open = minutes since 07:00, volume = the close."""
    return bool(o is not None and c and v and o == (ts.hour - 7) * 60 + ts.minute and 0.9 < v / c < 1.1)


def heal_stream(session: Session, days: int) -> dict:
    """bars_1m rows of the stream's index ETFs saved one field off (until 2026-12-23) back in place; their volume was
    never saved and is left blank, so the reader takes the next source's."""
    from trading_intel.memory.models_flow import Bars1m as B
    from trading_intel.scheduler.jobs.compass import run_auction

    now = eastern_now().replace(tzinfo=None)
    since, names = now - timedelta(days=days), ["SPY", "QQQ", "IWM", "DIA"]
    rows = session.execute(select(B).where(B.source == "schwab", B.symbol.in_(names), B.ts >= since)).scalars()
    seen: dict[str, int] = {}
    for b in rows:
        if shifted(b.ts, b.open, b.close, b.volume):
            b.open, b.high, b.low, b.close, b.volume = b.high, b.low, b.close, b.volume, None
            seen[b.symbol] = seen.get(b.symbol, 0) + 1
    session.commit()
    done = [d for i in range(days, -1, -1) if is_trading_session(d := now.date() - timedelta(days=i))
            and (d < now.date() or now.hour >= 17)]
    for d in done:                      # the evening's auction numbers were made from those rows
        run_auction(session, d, names)
    return {"rows": seen, "auction_days": len(done)}


def check(session: Session) -> dict:
    """What the ship prints as proof."""
    from trading_intel.memory.models_equity import EquityGateDaily, EquityStage

    gate = session.execute(select(EquityGateDaily.date, EquityGateDaily.pct_above_50, EquityGateDaily.pct_above_200)
                           .order_by(EquityGateDaily.date.desc()).limit(1)).first()
    weekend = sum(1 for (d,) in session.execute(select(EquityBar.date).distinct()) if d.weekday() >= 5)
    return {"weekend_days_left": weekend, "stages_newest": str(session.execute(select(func.max(EquityStage.date))).scalar()),
            "gate": [str(x) for x in gate] if gate else None}


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="foundation_heal")
    ap.add_argument("--bars", action="store_true")
    ap.add_argument("--restore-bars", type=Path)
    ap.add_argument("--gamma", type=int, metavar="DAYS")
    ap.add_argument("--gate", type=int, metavar="SESSIONS")
    ap.add_argument("--stream", type=int, metavar="DAYS")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as session:
        if a.bars:
            print("foundation_heal.bars", clean_bars(session))
        if a.restore_bars:
            print("foundation_heal.restored", restore_bars(session, a.restore_bars))
        if a.gamma:
            print("foundation_heal.gamma_done", heal_gamma(session, a.gamma))
        if a.gate:
            print("foundation_heal.gate", heal_gate(session, a.gate))
        if a.stream:
            print("foundation_heal.stream", heal_stream(session, a.stream))
        if a.check:
            print("foundation_heal.check", check(session))
    return 0


if __name__ == "__main__":
    sys.exit(main())
