"""Nightly day-trade paper track + optionsdata minute-series save (batch5, 2026-12-01).

1. series  every option contract today's wall read used (wall_reads: call / put wall + ATM call / put iids) ->
           od_minute: minute IV / mid / delta (option_analytics series) + bid / ask (quote series), 09:30-16:00.
           optionsdata.ai keeps history but does not promise how long - Mithil 12/01: "eitherway we should collect".
2. score   today's dt_events -> ret_30 / ret_60 / ret_close / mfe / mae (%, in the event's direction; side 0 = long
           read) from 1-minute bars (bars_1m when the chain bank has the name, else one FMP 1-min call via CVForge).
DSM: chain on "TI focus card" 16:30 -> ``... ; bash .../run_job.sh daytrade_score`` (no new task).
Manual: python -m trading_intel.scheduler.jobs.daytrade_score [--day YYYY-MM-DD] [--steps series,score]
Descriptors only (rule 4).
"""

from __future__ import annotations

import argparse
import uuid
from datetime import date, datetime, time, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.timeutils import eastern_now, eastern_today, is_trading_session

log = structlog.get_logger(__name__)
STEPS = ("series", "score")


def save_series(session: Session, od, day: date) -> dict:  # noqa: ANN001
    from trading_intel.clients.optionsdata import ns_to_et
    from trading_intel.equity import store
    from trading_intel.memory.models_daytrade import OdMinute, WallRead

    want: dict[int, str] = {}
    for r in session.execute(select(WallRead).where(WallRead.day == day)).scalars():
        for iid in (r.cw_iid, r.pw_iid, r.atm_iid_c, r.atm_iid_p):
            if iid:
                want.setdefault(int(iid), r.symbol)
    t0, t1 = datetime.combine(day, time(9, 30)), datetime.combine(day, time(16, 1))
    n, bad = 0, 0
    for iid, sym in sorted(want.items()):
        try:
            a = od.series(iid, sym, t0, t1, "option_analytics")
            q = od.series(iid, sym, t0, t1, "quote")
        except Exception as exc:  # noqa: BLE001
            bad += 1
            log.warning("daytrade_score.series_failed", iid=iid, symbol=sym, error=str(exc)[:120])
            continue
        rows: dict[datetime, dict] = {}

        def f(x):  # noqa: ANN001, ANN202
            try:
                v = float(x)
            except (TypeError, ValueError):
                return None
            return v if v == v else None

        for r in a:
            if r.get("bucket_end"):
                t = ns_to_et(r["bucket_end"])
                rows.setdefault(t, {"iid": iid, "ts": t, "symbol": sym}).update(
                    iv=f(r.get("iv")), mid=f(r.get("mid")), delta=f(r.get("delta")))
        for r in q:
            if r.get("bucket_end"):
                t = ns_to_et(r["bucket_end"])
                rows.setdefault(t, {"iid": iid, "ts": t, "symbol": sym}).update(bid=f(r.get("bid")), ask=f(r.get("ask")))
        stamp = eastern_now().replace(tzinfo=None)
        recs = [{"iid": iid, "ts": t, "symbol": sym, "iv": v.get("iv"), "mid": v.get("mid"), "delta": v.get("delta"),
                 "bid": v.get("bid"), "ask": v.get("ask"), "ingested_at": stamp} for t, v in sorted(rows.items())]
        if recs:
            n += store.upsert(session, OdMinute, recs, ["iid", "ts"], commit=False, chunk=2000)
            session.commit()
    return {"contracts": len(want), "rows": n, "failed": bad}


def _path(session: Session, cv, sym: str, day: date) -> list[tuple[datetime, float, float, float]]:  # noqa: ANN001
    """[(ts, high, low, close)] 1-minute bars for the day: bars_1m first, else one FMP call."""
    from trading_intel.memory.models_flow import Bars1m

    t0, t1 = datetime.combine(day, time(9, 30)), datetime.combine(day, time(16, 0))
    rows = session.execute(select(Bars1m.ts, Bars1m.high, Bars1m.low, Bars1m.close).where(
        Bars1m.symbol == sym, Bars1m.ts >= t0, Bars1m.ts <= t1).order_by(Bars1m.ts)).all()
    if len(rows) >= 300 or cv is None:
        return [(r[0], float(r[1] or r[3]), float(r[2] or r[3]), float(r[3])) for r in rows if r[3]]
    from trading_intel.clients.symbols import vendor_symbol
    from trading_intel.flow import bank

    try:
        raw = cv.fmp("historical-chart/1min", {"symbol": vendor_symbol(sym, "fmp") or sym,
                                               "from": day.isoformat(), "to": day.isoformat()})
    except Exception:  # noqa: BLE001
        return []
    out = [(r["ts"], float(r.get("high") or r["close"]), float(r.get("low") or r["close"]), float(r["close"]))
           for r in bank.parse_fmp_1m(sym, raw) if r["ts"].date() == day and t0 <= r["ts"] <= t1 and r.get("close")]
    return sorted(out)


def outcome(path: list[tuple], ts: datetime, price: float, side: int) -> dict:
    """% moves after ``ts`` in the event's direction (side 0 read as long)."""
    sgn = -1.0 if side == -1 else 1.0
    after = [p for p in path if p[0] > ts]
    if not after or not price:
        return {}

    def at(minutes: int):  # noqa: ANN202
        tgt = ts + timedelta(minutes=minutes)
        got = [p for p in after if p[0] <= tgt]
        return round(sgn * (got[-1][3] / price - 1) * 100, 3) if got and got[-1][0] >= tgt - timedelta(minutes=2) else None

    hi = max(p[1] for p in after)
    lo = min(p[2] for p in after)
    fav, adv = (hi, lo) if sgn > 0 else (lo, hi)
    return {"ret_30": at(30), "ret_60": at(60), "ret_close": round(sgn * (after[-1][3] / price - 1) * 100, 3),
            "mfe": round(sgn * (fav / price - 1) * 100, 3), "mae": round(sgn * (adv / price - 1) * 100, 3)}


def score(session: Session, cv, day: date) -> dict:  # noqa: ANN001
    from trading_intel.memory.models_daytrade import DtEvent

    evs = session.execute(select(DtEvent).where(DtEvent.day == day)).scalars().all()
    paths: dict[str, list] = {}
    n = 0
    now = eastern_now().replace(tzinfo=None)
    for e in evs:
        if e.symbol not in paths:
            paths[e.symbol] = _path(session, cv, e.symbol, day)
        o = outcome(paths[e.symbol], e.ts, e.price or 0.0, e.side or 0)
        if o:
            for k, v in o.items():
                setattr(e, k, v)
            e.scored_at = now
            n += 1
    session.commit()
    return {"events": len(evs), "scored": n, "names": len(paths)}


def run(session: Session, settings=None, *, day: date | None = None, steps=STEPS, od=None, cv=None) -> dict:  # noqa: ANN001
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="daytrade_score")
    day = day or eastern_today()
    if not is_trading_session(day):
        return {"skipped": True}
    out: dict = {"day": day.isoformat(), "errors": []}
    if "series" in steps:
        try:
            if od is None:
                from trading_intel.clients.optionsdata import OptionsDataClient

                od = OptionsDataClient(settings)
            out["series"] = save_series(session, od, day)
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            out["errors"].append(f"series: {type(exc).__name__}: {str(exc)[:160]}")
    if "score" in steps:
        try:
            if cv is None and settings is not None:
                from trading_intel.clients.cvforge import CVForgeClient

                cv = CVForgeClient(settings, timeout=60.0)
            out["score"] = score(session, cv, day)
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            out["errors"].append(f"score: {type(exc).__name__}: {str(exc)[:160]}")
    (bound.info if not out["errors"] else bound.error)("daytrade_score.done", **out)
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="daytrade_score")
    ap.add_argument("--day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date())
    ap.add_argument("--steps", default=",".join(STEPS))
    a = ap.parse_args(argv)
    st = get_settings()
    with make_session_factory(st)() as s:
        res = run(s, st, day=a.day, steps=tuple(x for x in a.steps.split(",") if x))
    print(res)
    return 1 if res.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
