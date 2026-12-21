"""Weekly + monthly SPX calls (2026-12-20): the same three questions every time, locked, scored against option prices.

Mithil 12/20 22:13-22:24: one or two years of locked calls are needed to prove anything; run it from the NAS.
Definitions + evidence: project doc claude/weekly-monthly-calls-plan-20261220.md. Pure maths, no DB, no network.

  1 up      closes above the start close?                       2 bigger  moves more than the straddle?
  3 break   the first daily close past the up or the down line: does it reach the target within N sessions?

Each has the options market's odds (worked out first) and ours = market + the measured gap of a rule that passed on
history. Under 5 points apart = a pass. Points = (market - result)^2 - (ours - result)^2, times 100: above zero means
we beat the market. Hints that have not passed are "watching": scored on their own line, never as our call.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import numpy as np

VERSION = "v1-2026-12-20"
START = date(2027, 1, 3)                       # first Sunday that counts
SIGNAL_CALLS, SIGNAL_MARK, SIGNAL_VIEW = "WEEK_CALLS", "WEEK_CALLS_MARK", "WEEK_CALLS_VIEW"
EDGE = 0.05                                    # closer than this to the market = a pass
AFTER = {"week": 3, "month": 5}                # sessions the target has after the break
LOOK = {"week": 5, "month": 21}                # sessions behind the up / down lines
FLOOR, CAP, TARGET = 0.25, 1.00, 0.50          # line between these distances / target this much further (in expected moves)
SKEW = {"up": 0.95, "down": 1.05}              # daily moves shrink after an up break and grow after a down break
QUESTIONS = ("up", "bigger", "break")

# Measured 2026-12-20 on SPX 2011-05 to 2026-12 (814 weeks, 186 months) with THIS file's lines and odds. ``gap`` = how
# much less (-) or more (+) often it happened than chance, already cut down for the number of cases (n / (n + 100)).
# Frozen: a change needs a new VERSION, at most once a quarter.
# The options price of the past is a stand-in (VIX9D / VIX scaled to our own option books of Nov-Dec 2026), because real
# option quotes are stored only since Nov 2026. Study: scripts/research/study_week_calls.py.
# RULES passed |t| >= 2.9 and the same sign in 2011-18 and 2019-26 for every way we sized the options price (3 weekly, 2
# monthly). WATCH = weaker or too few cases. No direction rule and no size rule passed.
RULES: tuple[dict[str, Any], ...] = (
    {"id": "W1", "kind": "week", "q": "break", "side": "down", "when": "above200", "gap": -0.08, "n": 200,
     "say": "Above the 200-day line, weekly breaks lower reach the target less often than chance (200 cases since 2011)"},
    {"id": "M1", "kind": "month", "q": "break", "side": "up", "when": "above200", "gap": -0.065, "n": 100,
     "say": "Above the 200-day line, breaks over the monthly high reach the target less often than chance (100 cases since 2011)"},
)
WATCH: tuple[dict[str, Any], ...] = (
    {"id": "w2", "kind": "week", "q": "break", "side": "up", "when": "above200", "gap": -0.055, "n": 325,
     "say": "Breaks over last week's high may run less than chance"},
    {"id": "w3", "kind": "week", "q": "bigger", "when": "below200", "gap": 0.05, "n": 144,
     "say": "Under the 200-day line, weeks may move more than options price"},
    {"id": "w4", "kind": "week", "q": "bigger", "when": "gamma_high", "gap": -0.04, "n": 195,
     "say": "With a big dealer cushion, weeks may move less than options price"},
    {"id": "m2", "kind": "month", "q": "break", "side": "down", "when": "above200", "gap": -0.03, "n": 39,
     "say": "Breaks under the monthly low may run less than chance"},
    {"id": "m3", "kind": "month", "q": "bigger", "when": "below200", "gap": 0.05, "n": 31,
     "say": "Under the 200-day line, months may move more than options price"},
    {"id": "m4", "kind": "month", "q": "up", "when": "gamma_low", "gap": 0.045, "n": 43,
     "say": "With a thin dealer cushion, months may close higher more often"},
)


# ---------------------------------------------------------------- calendar
def sessions(a: date, b: date, is_open: Callable[[date], bool]) -> list[date]:
    """Trading sessions from ``a`` to ``b``, both included."""
    return [d for i in range((b - a).days + 1) if is_open(d := a + timedelta(days=i))]


def window(sunday: date, kind: str, is_open: Callable[[date], bool]) -> dict[str, Any] | None:
    """start = the last session before that Sunday; days = the sessions to call. None = no window of this kind.
    A month is called on the last Sunday before its first session, and runs to its last session."""
    start = sunday - timedelta(days=1)
    while not is_open(start):
        start -= timedelta(days=1)
    week = sessions(sunday, sunday + timedelta(days=6), is_open)
    if not week:
        return None
    if kind == "week":
        return {"start": start, "days": week, "name": "week"}
    for d in week:
        first = d.replace(day=1)
        if not sessions(first, d - timedelta(days=1), is_open):                 # d is its month's first session
            nxt = (first + timedelta(days=32)).replace(day=1)
            return {"start": start, "days": sessions(week[0], nxt - timedelta(days=1), is_open), "name": f"{d:%B}"}
    return None


# ---------------------------------------------------------------- what options price
def price_curve(rows: list[tuple], spot: float) -> tuple[np.ndarray, np.ndarray, float] | None:
    """rows (strike, 'C' / 'P', bid, ask) -> strikes, call prices (from the out-of-the-money side), forward."""
    q: dict[float, dict[str, float]] = {}
    for k, cp, b, a in rows:
        if b is not None and a is not None and a > 0 and a >= b:
            q.setdefault(float(k), {})[cp] = (b + a) / 2
    near = sorted((k for k, x in q.items() if len(x) == 2), key=lambda k: abs(k - spot))[:9]
    if len(near) < 5 or abs(near[0] - spot) > 0.01 * spot:
        return None
    f = float(np.median([k + q[k]["C"] - q[k]["P"] for k in near]))
    ks, cs = [], []
    for k in sorted(q):
        if k >= f and "C" in q[k]:
            ks.append(k)
            cs.append(q[k]["C"])
        elif k < f and "P" in q[k]:
            ks.append(k)
            cs.append(q[k]["P"] + f - k)
    return np.array(ks), np.array(cs), f


def chance_above(ks: np.ndarray, cs: np.ndarray, k: float, h: float) -> float:
    """Priced chance of finishing above ``k`` = minus the slope of call prices there (local curve fit over +-h)."""
    m = np.abs(ks - k) <= h
    while m.sum() < 5 and h < 0.2 * k:
        h *= 1.4
        m = np.abs(ks - k) <= h
    x = (ks[m] - k) / h
    w = 1 - 0.7 * np.abs(x)
    a = np.vstack([np.ones_like(x), x, x * x]).T * w[:, None]
    return float(np.clip(-np.linalg.lstsq(a, cs[m] * w, rcond=None)[0][1] / h, 0.0, 1.0))


def option_odds(rows: list[tuple], spot: float) -> dict[str, float] | None:
    """Straddle at the start close, one expected move (sigma), priced odds of up / bigger, and the middle-half range."""
    r = price_curve(rows, spot)
    if r is None:
        return None
    ks, cs, f = r
    straddle = 2 * float(np.interp(spot, ks, cs)) - (f - spot)
    if straddle <= 0:
        return None
    sig = straddle / 0.79788
    h = max(0.45 * sig, 15.0)
    at = [(k, chance_above(ks, cs, k, h)) for k in np.linspace(spot - 2 * sig, spot + 2 * sig, 81)]
    p = np.minimum.accumulate([x[1] for x in at])

    def level(q: float) -> float:
        return float(np.interp(-q, -p, [x[0] for x in at]))

    return {"straddle": straddle, "sigma": sig, "up": chance_above(ks, cs, spot, h),
            "bigger": chance_above(ks, cs, spot + straddle, h) + 1 - chance_above(ks, cs, spot - straddle, h),
            "lo50": level(0.75), "hi50": level(0.25)}


# ---------------------------------------------------------------- the break lines
def lines(highs: list[float], lows: list[float], close: float, sigma: float, kind: str) -> dict[str, dict[str, float]]:
    """Last week's (month's) high and low, kept between 0.25 and 1 expected move from the start close."""
    n = LOOK[kind]
    up = min(max(max(highs[-n:]), close + FLOOR * sigma), close + CAP * sigma)
    dn = max(min(min(lows[-n:]), close - FLOOR * sigma), close - CAP * sigma)
    return {"up": {"line": up, "target": up + TARGET * sigma}, "down": {"line": dn, "target": dn - TARGET * sigma}}


def touch_chance(dist: float | np.ndarray, day_sigma: float, n: int) -> Any:  # noqa: ANN401
    """Chance that a plain random walk covers ``dist`` within ``n`` sessions."""
    z = np.maximum(np.asarray(dist, dtype=float), 0) / (day_sigma * math.sqrt(2 * n))
    return np.vectorize(math.erfc)(z)


def break_chance(ln: dict[str, dict[str, float]], close: float, sigma: float, n_days: int, kind: str,
                 paths: int = 40_000) -> dict[str, dict[str, float]]:
    """{'up': {'first': chance this line breaks first, 'then': chance the target follows}, 'down': ...}.
    Same seed every time, so the same inputs always give the same odds."""
    ds = sigma / math.sqrt(n_days)
    p = close + np.cumsum(np.random.default_rng(20261220).normal(0, ds, (paths, n_days)), axis=1)
    over, under = p > ln["up"]["line"], p < ln["down"]["line"]
    first = np.where((over | under).any(axis=1), (over | under).argmax(axis=1), -1)
    out = {}
    for side, hit, s in (("up", over, 1), ("down", under, -1)):
        idx = np.nonzero((first >= 0) & hit[np.arange(paths), first])[0]
        if len(idx) < 50:
            out[side] = {"first": len(idx) / paths, "then": 0.5}
            continue
        d = s * (ln[side]["target"] - p[idx, first[idx]])
        out[side] = {"first": len(idx) / paths, "then": float(touch_chance(d, ds * SKEW[side], AFTER[kind]).mean())}
    return out


# ---------------------------------------------------------------- our side
def state(closes: list[float], gex: list[float | None], kind: str) -> dict[str, bool]:
    """The few yes / no facts the rules look at, on the start close."""
    g = [x for x in gex[-252:] if x is not None]
    now = gex[-1] if gex else None
    ok = len(g) >= 200 and now is not None
    ma = sum(closes[-200:]) / 200 if len(closes) >= 200 else None
    return {"above200": ma is not None and closes[-1] > ma, "below200": ma is not None and closes[-1] <= ma,
            "gamma_low": ok and now <= float(np.quantile(g, 0.25)), "gamma_high": ok and now >= float(np.quantile(g, 0.75))}


def _clip(p: float) -> float:
    return min(max(p, 0.01), 0.99)


def answer(q: str, side: str | None, market: float, st: dict[str, bool], kind: str) -> dict[str, Any]:
    """One question: market odds, ours, call or pass, and the watching hint when there is one."""
    def hit(rs: tuple[dict[str, Any], ...]) -> dict[str, Any] | None:
        return next((r for r in rs if r["kind"] == kind and r["q"] == q and r.get("side") == side and st.get(r["when"])), None)

    r, w = hit(RULES), hit(WATCH)
    ours = _clip(market + r["gap"]) if r else market
    out = {"market": round(market, 3), "ours": round(ours, 3), "status": "call" if abs(ours - market) >= EDGE - 1e-9 else "pass",
           "why": r["say"] if r else None, "rule": r["id"] if r else None}
    if w:
        out["watch"] = {"id": w["id"], "ours": round(_clip(market + w["gap"]), 3), "why": w["say"]}
    return out


def make(kind: str, win: dict[str, Any], hist: list[dict[str, Any]], chain: list[tuple], expiry: date) -> dict[str, Any] | None:
    """The locked call sheet. ``hist`` = daily rows {date, high, low, close, gex}, oldest first, last = the start close."""
    close = float(hist[-1]["close"])
    o = option_odds(chain, close)
    if o is None:
        return None
    n = len(win["days"])
    ln = lines([x["high"] for x in hist], [x["low"] for x in hist], close, o["sigma"], kind)
    br = break_chance(ln, close, o["sigma"], n, kind)
    st = state([x["close"] for x in hist], [x.get("gex") for x in hist], kind)
    return {"version": VERSION, "kind": kind, "name": win["name"], "start": win["start"].isoformat(), "close": round(close, 2),
            "first": win["days"][0].isoformat(), "end": win["days"][-1].isoformat(), "n_days": n, "expiry": expiry.isoformat(),
            "straddle": round(o["straddle"], 1), "sigma": round(o["sigma"], 1), "lo50": round(o["lo50"]), "hi50": round(o["hi50"]),
            "state": st, "after": AFTER[kind], "up": answer("up", None, o["up"], st, kind),
            "bigger": answer("bigger", None, o["bigger"], st, kind),
            "break": {s: {"line": round(ln[s]["line"], 1), "target": round(ln[s]["target"], 1), "first": round(br[s]["first"], 3),
                          **answer("break", s, br[s]["then"], st, kind)} for s in ("up", "down")},
            "trade": "No trade: no tested rule picks one."}


# ---------------------------------------------------------------- results
def outcome(plan: dict[str, Any], bars: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What happened: {up, bigger, break: {side, result}} with True / False / None (not tested) / 'running'.
    ``bars`` = daily rows after the start close, oldest first. None while the window is still open."""
    win = [b for b in bars if plan["first"] <= b["date"] <= plan["end"]]
    if len(win) < plan["n_days"] or win[-1]["date"] != plan["end"]:
        return None
    end = win[-1]["close"]
    out: dict[str, Any] = {"close": end, "move": round(end - plan["close"], 2), "up": end > plan["close"],
                           "bigger": abs(end - plan["close"]) > plan["straddle"], "side": None, "break": None, "at": None}
    later = [b for b in bars if b["date"] >= plan["first"]]
    for i, b in enumerate(later[: plan["n_days"]]):
        side = next((s for s, sg in (("up", 1), ("down", -1)) if sg * (b["close"] - plan["break"][s]["line"]) > 0), None)
        if side is None:
            continue
        sg, tgt = (1 if side == "up" else -1), plan["break"][side]["target"]
        nxt = later[i + 1: i + 1 + plan["after"]]
        hit = sg * (b["close"] - tgt) >= 0 or any(sg * ((x["high"] if sg > 0 else x["low"]) - tgt) >= 0 for x in nxt)
        out.update(side=side, at=b["date"], **{"break": True if hit else "running" if len(nxt) < plan["after"] else False})
        break
    return out


def points(market: float, ours: float, happened: bool) -> float:
    r = 1.0 if happened else 0.0
    return round(100 * ((market - r) ** 2 - (ours - r) ** 2), 2)


def score(plan: dict[str, Any], res: dict[str, Any], view: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """One row per question: ours (or an outside ``view``: up / bigger / up_then / down_then as 0-1 odds) vs the market."""
    rows = []
    for q in QUESTIONS:
        a = plan["break"][res["side"]] if q == "break" and res["side"] else None if q == "break" else plan[q]
        got = res[q]
        row: dict[str, Any] = {"q": q, "result": "not tested" if got is None else got, "points": None}
        if a is not None and view is None:
            row |= {"market": a["market"], "ours": a["ours"], "status": a["status"], "watch": a.get("watch")}
        elif a is not None:
            v = view.get(f"{res['side']}_then" if q == "break" else q)
            row |= {"market": a["market"], "ours": v, "status": "call" if v is not None and abs(v - a["market"]) >= EDGE - 1e-9 else "pass"}
        if isinstance(got, bool) and a is not None:
            if row["status"] == "call":
                row["points"] = points(row["market"], row["ours"], got)
            if row.get("watch"):
                row["watch_points"] = points(row["market"], row["watch"]["ours"], got)
        rows.append(row)
    return rows


def board(marks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Running record per caller and horizon. ``marks`` = [{who, kind, start, rows}]. Calls from one window count as one
    group in the error range, because they win and lose together."""
    acc: dict[tuple[str, str], dict[str, list[float]]] = {}
    for m in marks:
        for r in m["rows"]:
            for who, pts in ((m["who"], r.get("points")), (m["who"] + " watching", r.get("watch_points"))):
                if pts is not None:
                    acc.setdefault((who, m["kind"]), {}).setdefault(m["start"], []).append(pts)
    out = []
    for (who, kind), g in sorted(acc.items()):
        allp = [p for v in g.values() for p in v]
        sums = np.array([sum(v) for v in g.values()])
        se = float(np.sqrt(((sums - sums.mean()) ** 2).sum()) / len(allp)) if len(sums) > 1 else None
        out.append({"who": who, "kind": kind, "calls": len(allp), "windows": len(g), "won": sum(p > 0 for p in allp),
                    "avg": round(sum(allp) / len(allp), 2), "se": round(se, 2) if se is not None else None})
    return out
