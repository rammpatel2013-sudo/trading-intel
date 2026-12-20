"""grind_spread - created 2026-12-19 (Mithil 21:21 "Yes"). Nightly real-price paper score of the 0DTE grind alert.

Replays the day: 0DTE SPXW tape (tas_prints) -> 3-min RR read -> grind events 10:00-14:00 -> SELL / WAIT call ->
the farthest 15-wide spread paying >= $0.75 on the REAL minute quotes (greeks_chain source convex_min, sell at bid /
buy at ask) -> out when the loss reaches 3x the credit, else held to the close. WAIT calls are traded too (shadow) so
the score shows whether the filter helps; 10-wide is a shadow width. Rule: trading_intel/strategies/grind_spread.py.

One signals row GRIND_SPREAD_PAPER per trade (re-runs replace the day). Silent: no Telegram / Discord until SELL
15-wide passes grind_spread.PASS_RULE and Mithil says yes.
    python -m trading_intel.scheduler.jobs.grind_spread [--date 2026-12-18] [--backfill-from 2026-12-01] [--dry]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta
from typing import Any

from trading_intel.strategies import grind_spread as gs
from trading_intel.timeutils import eastern_now


def _sql(session: Any, q: str, **kw: Any) -> list:  # noqa: ANN401
    from sqlalchemy import text

    return list(session.execute(text(q), kw).all())


def minute_bars(session: Any, day: date) -> list[tuple[int, float, float, float]]:  # noqa: ANN401
    rows = _sql(session, "select ts, high, low, close from bars_1m where symbol = 'SPX' and source = 'fmp' "
                         "and ts >= :a and ts < :b order by ts",
                a=datetime.combine(day, time(9, 30)), b=datetime.combine(day, time(16)))
    return [(t.hour * 60 + t.minute, float(h), float(lo), float(c)) for t, h, lo, c in rows if c is not None]


def tape_vol(session: Any, day: date) -> dict[int, tuple]:  # noqa: ANN401
    """Per 3-min bar: median trade IV of 25d puts / 25d calls / ATM 0DTE SPXW prints, with counts."""
    rows = _sql(session, """
        with p as (select date_bin('3 minutes', ts, timestamp '2000-01-01 09:30') b, cp, delta, iv
                   from tas_prints where root = 'SPXW' and trade_date = :d and expiry = :d
                   and ts::time >= '09:30' and ts::time < '16:00' and iv > 0.02 and iv < 2 and delta is not null)
        select b,
          percentile_cont(0.5) within group (order by iv) filter (where cp = 'P' and abs(delta) between 0.18 and 0.32),
          count(*) filter (where cp = 'P' and abs(delta) between 0.18 and 0.32),
          percentile_cont(0.5) within group (order by iv) filter (where cp = 'C' and abs(delta) between 0.18 and 0.32),
          count(*) filter (where cp = 'C' and abs(delta) between 0.18 and 0.32),
          percentile_cont(0.5) within group (order by iv) filter (where abs(delta) between 0.42 and 0.58),
          count(*) filter (where abs(delta) between 0.42 and 0.58)
        from p group by 1""", d=day)
    return {b.hour * 60 + b.minute: tuple(r) for b, *r in rows}


def minute_quotes(session: Any, day: date, side_cp: set[str], lo: float, hi: float) -> dict[int, dict]:  # noqa: ANN401
    """{minute: {(strike, cp): (bid, ask)}} for the 0DTE expiry, 10:00-16:00, strikes lo..hi."""
    # convex_min ts carry the Eastern clock time labelled UTC -> read them "at time zone 'UTC'" so the
    # session time zone can never shift the minute
    rows = _sql(session, "select ts at time zone 'UTC', strike, cp, bid, ask from greeks_chain "
                         "where symbol = 'SPX' and source = 'convex_min' and expiry = :d "
                         "and ts >= (:d)::timestamp at time zone 'UTC' "
                         "and ts < ((:d)::timestamp + interval '1 day') at time zone 'UTC' "
                         "and cp = any(:cps) and strike between :lo and :hi "
                         "and (ts at time zone 'UTC')::time between '09:59' and '16:01'",
                d=day, cps=sorted(side_cp), lo=lo, hi=hi)
    out: dict[int, dict] = {}
    for t, k, cp, bid, ask in rows:
        out.setdefault(t.hour * 60 + t.minute, {})[(float(k), cp)] = (bid, ask)
    return out


def paper_day(session: Any, day: date) -> tuple[list[dict], list[dict]]:  # noqa: ANN401
    """(events, trades) for one session."""
    mb = minute_bars(session, day)
    if len(mb) < 300:
        return [], []
    bars = gs.bars_3m(mb)
    gs.attach_vol(bars, tape_vol(session, day))
    evs = gs.events(bars)
    if not evs:
        return [], []
    close = bars[-1]["c"]
    spots = [e["spot"] for e in evs]
    q = minute_quotes(session, day, {"P" if e["side"] == "dn" else "C" for e in evs},
                      min(spots) - gs.MAX_OUT - 20, max(spots) + gs.MAX_OUT + 20)
    week = (day - timedelta(days=day.weekday())).isoformat()
    trades = []
    for e in evs:
        qm = q.get(e["entry_min"])
        if not qm:
            continue
        for w in (gs.WIDTH, gs.SHADOW_WIDTH):
            pk = gs.pick_strike(qm, e["spot"], e["side"], w)
            if not pk:
                continue
            k, cr = pk
            path = [{"m": m, **q[m]} for m in sorted(q) if m > e["entry_min"]]
            r = gs.walk(path, k, e["side"], w, cr, close)
            trades.append({"day": day.isoformat(), "week": week, "at": gs.hhmm(e["entry_min"]),
                           "side": e["side"], "group": e["group"], "rr_conf": e["rr_conf"], "spot": e["spot"],
                           "spread": "put" if e["side"] == "dn" else "call", "short": k, "width": w,
                           "out_pts": round(abs(k - e["spot"]), 1), "credit": round(cr * 100, 2),
                           "exit": r["exit"], "exit_at": gs.hhmm(r["exit_min"]), "usd": r["usd"],
                           "version": gs.VERSION})
    return evs, trades


def save(session: Any, trades: list[dict], day: date) -> None:  # noqa: ANN401
    from sqlalchemy import text

    from trading_intel.memory.models import Signal

    session.execute(text("delete from signals where signal_type = :t and ts::date = :d"),
                    {"t": gs.SIGNAL, "d": day})
    for t in trades:
        session.add(Signal(ts=datetime.combine(day, time(16)), symbol="SPX", signal_type=gs.SIGNAL,
                           payload=json.loads(json.dumps(t, default=str)), confidence=None))
    session.commit()


def all_trades(session: Any) -> list[dict]:  # noqa: ANN401
    rows = _sql(session, "select payload from signals where signal_type = :t order by ts", t=gs.SIGNAL)
    return [p if isinstance(p, dict) else json.loads(p) for (p,) in rows]


def score_text(rows: list[dict]) -> str:
    name = {"SELL": "SELL alerts", "WAIT": "WAIT alerts sold anyway"}
    lines = ["Grind spread paper score (real 0DTE quotes, after costs):"]
    for r in rows:
        lines.append(f"  {name.get(r['group'], r['group'])}, {r['width']:.0f} wide: {r['n']} trades, "
                     f"{r['win']}% won, avg ${r['avg']:+,}, total ${r['total']:+,}"
                     + ("  PASSES" if r["passes"] else ""))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.timeutils import is_trading_session

    ap = argparse.ArgumentParser(prog="grind_spread")
    ap.add_argument("--date")
    ap.add_argument("--backfill-from")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    day = date.fromisoformat(a.date) if a.date else eastern_now().date()
    if not a.date and eastern_now().time() < time(16, 5):
        print("before the close - nothing to score yet")
        return 0
    start = date.fromisoformat(a.backfill_from) if a.backfill_from else day
    n_rows = 0
    with make_session_factory(get_settings())() as s:
        d = start
        while d <= day:
            if is_trading_session(d):
                _evs, trades = paper_day(s, d)
                for t in trades:
                    print(d, t["at"], t["group"], t["spread"], f"{t['short']:.0f}", f"{t['width']:.0f}w",
                          f"credit ${t['credit']:.0f}", t["exit"], t["exit_at"], f"${t['usd']:+.0f}")
                if not a.dry:
                    save(s, trades, d)
                    n_rows += len(trades)
            d += timedelta(days=1)
        hist = all_trades(s)
    print(score_text(gs.score(hist)))
    try:
        from trading_intel.scheduler.track import report

        report(rows_written=n_rows)
    except Exception as exc:  # noqa: BLE001 - bookkeeping only
        print("[grind_spread] row count not reported:", exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
