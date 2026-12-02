"""Scheduled job: Skew tab tilt score + "normal for this minute" file (2026-11-25, rule tilt-v0).

After the close it
  1. rebuilds the per-minute normal (mean / spread of call and put tilt, normal near-money buying) for SPX / SPY / QQQ
     from the last 30 stored sessions of the cockpit minute log (scripts/cvxmap/data/flow_YYYYMMDD.ndjson) and writes
     scripts/cvxmap/data/skew_norm.json for the next session's Skew tab;
  2. scores the day: every tilt-v0 event (calls / puts richer than normal near the day's high / low / middle, a
     quadrant change that holds 5 minutes, a dealer re-price spike from data/reprice_YYYYMMDD.json) with SPX 15 and
     30 minutes later -> table tilt_events (upsert, re-runnable);
  3. puts the running record of every kind (how often SPX was lower 30 minutes later) into skew_norm.json, which the
     Skew tab's badge quotes.
Maths: trading_intel/market/skew_tilt.py. Zero vendor calls. Descriptive only (rule 4).
DSM: appended to "TI range feed" (17:45, already reads the SPX minute log) - no new task.
    python -m trading_intel.scheduler.jobs.skew_tilt [--day 2026-11-24] [--all]
"""
from __future__ import annotations

import argparse
import json
import os
import uuid
from datetime import date
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.market import skew_tilt as T
from trading_intel.memory.models import TiltEvent
from trading_intel.timeutils import eastern_now, eastern_today, is_trading_session

log = structlog.get_logger(__name__)
SYMS = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
DAYS = 30


def data_dir() -> Path:
    env = os.environ.get("CVX_DATA_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"


def _session_day(ymd: str) -> bool:
    try:
        return is_trading_session(date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:])))
    except ValueError:
        return False


def flow_days(dd: Path) -> list[str]:
    """Minute-log days that were trading sessions (2026-12-01: Thanksgiving 11/26 had a frozen collector file that
    went into the normal)."""
    return sorted(d for p in dd.glob("flow_2*.ndjson") if len(p.name) == len("flow_20261124.ndjson")
                  and _session_day(d := p.name[5:13]))


def _close_hhmm(ymd: str) -> str:
    from trading_intel.etf_flows.close_flow import session_close

    c = session_close(date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:])))
    return f"{c.hour:02d}:{c.minute:02d}"


def read_day(dd: Path, ymd: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    p = dd / f"flow_{ymd}.ndjson"
    if not p.exists():
        return out
    close = _close_hhmm(ymd)   # minutes after the close (11/27 13:00 half day) are stale quotes - dropped
    with p.open(encoding="utf-8") as fh:
        for ln in fh:
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            s = j.get("s")
            if s in SYMS and not j.get("_bf") and str(j.get("t", ""))[:5] <= close:
                out.setdefault(s, []).append(j)
    for v in out.values():
        v.sort(key=lambda j: j.get("t", ""))
    return out


def read_spikes(dd: Path, ymd: str) -> list[tuple[int, float]]:
    """Best re-price spike per minute (x >= the file's spike level) from the live re-price feed."""
    p = dd / f"reprice_{ymd}.json"
    if not p.exists():
        return []
    try:
        j = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return []
    lvl = float(j.get("spike_x") or 4.0)
    best: dict[int, float] = {}
    for b in j.get("b") or []:
        x = b.get("x")
        if x is not None and x >= lvl:
            m = T.tmin(b["t"])
            best[m] = max(best.get(m, 0.0), float(x))
    return sorted(best.items())


def norm_payload(base: dict[int, dict]) -> dict:
    ms = sorted(base)
    if not ms:
        return {}
    m0, m1 = ms[0], ms[-1]
    arr = lambda key, i: [round(base[m][key][i], 6) if m in base else None for m in range(m0, m1 + 1)]  # noqa: E731
    one = lambda key: [round(base[m][key], 3) if m in base else None for m in range(m0, m1 + 1)]  # noqa: E731
    return {"m0": m0, "m1": m1, "tc_mu": arr("tc", 0), "tc_sd": arr("tc", 1), "tp_mu": arr("tp", 0),
            "tp_sd": arr("tp", 1), "c10_mu": one("c10"), "p10_mu": one("p10"),
            "atm_mu": arr("atm", 0), "atm_sd": arr("atm", 1)}   # 2026-12-02 Fuel tile (ATM IV vs normal)


def save_events(session: Session, day: date, sym: str, evs: list[dict]) -> int:
    now = eastern_now()
    for e in evs:
        session.merge(TiltEvent(date=day, symbol=sym, minute=e["minute"], kind=e["kind"], z_call=e["z_call"],
                                z_put=e["z_put"], pos_in_range=e["pos_in_range"], spot=e["spot"],
                                chg_15m=e["chg_15m"], chg_30m=e["chg_30m"], chg_close=e.get("chg_close"),
                                strength=e["strength"], rule=T.RULE,
                                ingested_at=now))
    return len(evs)


def run(session: Session, settings: Settings | None = None, *, day: date | None = None, all_days: bool = False,
        dd: Path | None = None) -> dict:
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="skew_tilt")
    dd = dd or data_dir()
    today = day or eastern_today()
    if not all_days and day is None and not is_trading_session(today):
        return {"status": "skipped", "reason": "not a trading session"}
    have = flow_days(dd)
    ymd = today.strftime("%Y%m%d")
    targets = [d for d in have if d <= ymd] if all_days else ([ymd] if ymd in have else [])
    series: dict[str, dict[str, list[dict]]] = {}

    def ser(d: str) -> dict[str, list[dict]]:
        if d not in series:
            raw = read_day(dd, d)
            series[d] = {s: T.day_series(raw.get(s, []), SYMS[s]) for s in SYMS}
        return series[d]

    filed = 0
    for d in targets:
        prior = [x for x in have if x < d][-DAYS:]
        if len(prior) < 5:
            continue
        spikes = read_spikes(dd, d)
        for s in SYMS:
            base = T.baseline([ser(x)[s] for x in prior])
            scored = T.score_day(ser(d)[s], base)
            evs = T.events(scored, spikes if s == "SPX" else None)
            filed += save_events(session, date(int(d[:4]), int(d[4:6]), int(d[6:])), s, evs)
        session.commit()
    # normal for the NEXT session = the last 30 stored sessions up to and including today
    last = [x for x in have if x <= ymd][-DAYS:]
    norm = {s: norm_payload(T.baseline([ser(x)[s] for x in last])) for s in SYMS}
    rows = [{"kind": r.kind, "chg_30m": r.chg_30m, "chg_close": r.chg_close}
            for r in session.execute(select(TiltEvent.kind, TiltEvent.chg_30m, TiltEvent.chg_close)
                                     .where(TiltEvent.symbol == "SPX"))]
    payload = {"asof": today.isoformat(), "rule": T.RULE, "ndays": len(last), "days": last, "sym": norm,
               "score": T.tally(rows), "built": eastern_now().isoformat(timespec="seconds")}
    tmp = dd / "skew_norm.json.tmp"
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, dd / "skew_norm.json")
    out = {"status": "done", "days_scored": len(targets), "events": filed, "norm_days": len(last)}
    bound.info("skew_tilt.done", **out)
    return out


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--day", default=None)
    ap.add_argument("--all", action="store_true", help="score every stored day (one-off back-fill)")
    a = ap.parse_args()
    settings = get_settings()
    with make_session_factory(settings)() as session:
        print(run(session, settings, day=date.fromisoformat(a.day) if a.day else None, all_days=a.all))


if __name__ == "__main__":
    main()
