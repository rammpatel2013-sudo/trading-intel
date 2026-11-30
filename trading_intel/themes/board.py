"""Theme basket board (created 2026-11-28, build-queue 0n). Pure math + one DB read; nothing stored.

Per basket, equal weight over members that have bars:
* ret1 / ret5 / ret20 (%) and the same minus SPY ("vs SPY")
* above20 / above50: % of members closing above their 20- / 50-day average
* rotation: RS = basket / SPY over 20 sessions, and its 5-session change -> leading / weakening / lagging /
  improving (RRG quadrants)
* option tape (tas_daily_flow, roots = member tickers): net $ delta today and over 5 sessions, call share of
  premium today
* IV30 / skew25 change over 5 sessions (compass_daily, members that have it)
* best / worst member today

Descriptor only (rule 4).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from trading_intel.themes import BASKETS, BENCH

WIN = 70  # sessions of bars read (50-day average + 20-day returns + margin)


def _ret(c: list[float], n: int) -> float | None:
    if len(c) <= n or not c[-1 - n]:
        return None
    return (c[-1] / c[-1 - n] - 1) * 100


def _ma(c: list[float], n: int) -> float | None:
    return sum(c[-n:]) / n if len(c) >= n else None


def _mean(xs) -> float | None:  # noqa: ANN001
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def quadrant(rs_level: float | None, rs_mom: float | None) -> str | None:
    """RRG-style: level = 20-session basket-vs-SPY return; momentum = its 5-session change."""
    if rs_level is None or rs_mom is None:
        return None
    if rs_level >= 0:
        return "leading" if rs_mom >= 0 else "weakening"
    return "improving" if rs_mom >= 0 else "lagging"


def basket_row(name: str, members: tuple[str, ...], closes: dict[str, list[float]], flow: dict[str, dict],
               vol: dict[str, dict]) -> dict:
    """closes: {symbol: closes oldest->newest on shared dates}; flow: {symbol: {net1, net5, call1, prem1}};
    vol: {symbol: {div30, dskew}}."""
    have = [s for s in members if len(closes.get(s, [])) > 21]
    bench = closes.get(BENCH, [])
    r = {"basket": name, "members": list(members), "n": len(have),
         "no_bars": [s for s in members if s not in have]}
    if not have:
        return r
    for n in (1, 5, 20):
        b = _mean(_ret(closes[s], n) for s in have)
        r[f"ret{n}"] = None if b is None else round(b, 2)
        sb = _ret(bench, n)
        r[f"vs{n}"] = None if b is None or sb is None else round(b - sb, 2)
    a20 = [closes[s][-1] > m for s in have if (m := _ma(closes[s], 20)) is not None]
    a50 = [closes[s][-1] > m for s in have if (m := _ma(closes[s], 50)) is not None]
    r["above20"] = round(100 * sum(a20) / len(a20)) if a20 else None
    r["above50"] = round(100 * sum(a50) / len(a50)) if a50 else None
    # RS 5 sessions ago: 20-session return ending 5 sessions back
    past = _mean(_ret(closes[s][:-5], 20) for s in have)
    sb_past = _ret(bench[:-5], 20) if len(bench) > 26 else None
    rs_then = None if past is None or sb_past is None else past - sb_past
    r["rs_mom"] = None if r["vs20"] is None or rs_then is None else round(r["vs20"] - rs_then, 2)
    r["quadrant"] = quadrant(r["vs20"], r["rs_mom"])
    day = [(s, _ret(closes[s], 1)) for s in have]
    day = [x for x in day if x[1] is not None]
    if day:
        best, worst = max(day, key=lambda x: x[1]), min(day, key=lambda x: x[1])
        r["best"] = {"symbol": best[0], "ret1": round(best[1], 2)}
        r["worst"] = {"symbol": worst[0], "ret1": round(worst[1], 2)}
    f = [flow[s] for s in members if s in flow]
    r["net_delta_1d"] = round(sum(x.get("net1") or 0 for x in f)) if f else None
    r["net_delta_5d"] = round(sum(x.get("net5") or 0 for x in f)) if f else None
    prem = sum(x.get("prem1") or 0 for x in f)
    r["call_share"] = round(100 * sum(x.get("call1") or 0 for x in f) / prem) if prem else None
    v = [vol[s] for s in members if s in vol]
    r["d_iv30"] = None if not v else _round(_mean(x.get("div30") for x in v), 2)
    r["d_skew"] = None if not v else _round(_mean(x.get("dskew") for x in v), 2)
    return r


def _d(x) -> date:  # noqa: ANN001 - SQLite text() returns ISO strings
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def _round(x: float | None, n: int) -> float | None:
    return None if x is None else round(x, n)


BARS_SQL = text("""
SELECT symbol, date, close FROM equity_bars
 WHERE symbol IN :syms AND date <= :d AND date > :d0 ORDER BY date""").bindparams(bindparam("syms", expanding=True))

FLOW_SQL = text("""
SELECT trade_date, root, net_dollar_delta, call_notional, total_notional FROM tas_daily_flow
 WHERE root IN :syms AND trade_date <= :d AND trade_date > :d0""").bindparams(bindparam("syms", expanding=True))

VOL_SQL = text("""
SELECT symbol, date, iv30, skew25 FROM compass_daily
 WHERE symbol IN :syms AND date <= :d AND date > :d0 AND iv30 IS NOT NULL""").bindparams(
    bindparam("syms", expanding=True))


def board(session: Session, day: date | None = None) -> dict:
    from datetime import timedelta

    syms = sorted({s for v in BASKETS.values() for s in v} | {BENCH})
    if day is None:
        d = session.execute(text("SELECT max(date) FROM equity_bars WHERE symbol = :s"), {"s": BENCH}).scalar()
        day = d if isinstance(d, date) else date.fromisoformat(str(d)) if d else None
        if day is None:
            return {"day": None, "baskets": [], "note": "no SPY bars"}
    d0 = day - timedelta(days=int(WIN * 1.6))
    by: dict[str, dict[date, float]] = defaultdict(dict)
    for s, d, c in session.execute(BARS_SQL, {"syms": syms, "d": day, "d0": d0}):
        if c:
            by[s][_d(d)] = float(c)
    dates = sorted(by.get(BENCH, {}))
    closes = {s: [v[d] for d in dates if d in v] for s, v in by.items()}
    # a member that stopped printing (or missed days) is aligned on SPY's calendar; drop it when it lags today
    closes = {s: c for s, c in closes.items() if dates and dates[-1] in by[s]}

    flow: dict[str, dict] = {}
    frows = [(_d(r[0]),) + tuple(r[1:]) for r in
             session.execute(FLOW_SQL, {"syms": syms, "d": day, "d0": day - timedelta(days=10)})]
    fd = sorted({r[0] for r in frows})
    last5 = set(fd[-5:])
    for td, root, net, call, tot in frows:
        x = flow.setdefault(root, {"net1": 0.0, "net5": 0.0, "call1": 0.0, "prem1": 0.0})
        if td in last5:
            x["net5"] += float(net or 0)
        if fd and td == fd[-1]:
            x["net1"] += float(net or 0)
            x["call1"] += float(call or 0)
            x["prem1"] += float(tot or 0)

    vol: dict[str, dict] = {}
    rows = defaultdict(list)
    try:
        for s, d, iv, sk in session.execute(VOL_SQL, {"syms": syms, "d": day, "d0": day - timedelta(days=12)}):
            rows[s].append((_d(d), iv, sk))
    except Exception:          # compass_daily missing (tests / fresh DB)
        session.rollback()
    for s, xs in rows.items():
        xs.sort()
        if len(xs) >= 2:
            a, b = xs[max(0, len(xs) - 6)], xs[-1]
            vol[s] = {"div30": (b[1] - a[1]) * 100 if b[1] is not None and a[1] is not None else None,
                      "dskew": (b[2] - a[2]) * 100 if b[2] is not None and a[2] is not None else None}

    out = [basket_row(n, m, closes, flow, vol) for n, m in BASKETS.items()]
    out.sort(key=lambda r: -(r.get("vs20") if r.get("vs20") is not None else -1e9))
    return {"day": day.isoformat(), "bench": BENCH, "baskets": out,
            "flow_day": fd[-1].isoformat() if fd else None}
