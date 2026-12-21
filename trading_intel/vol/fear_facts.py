"""Weekly correlation + fear cards: the numbers (2026-12-20, Mithil "similar cards for all of what Gamma Girl did
along with what you did ... weekly"). Pure maths, no I/O: Cboe closes in, one JSON-ready dict out.

Stress score, 0 to 5 (ours): 9-day VIX above 3-month VIX | VIX above 3-month VIX | 1-month correlation above 3-month |
1-month correlation 25+ | VIX at 55%+ of the average stock's vol. All history odds are recomputed from the full Cboe
files on every run. Card list, tests and sources: project doc claude/fear-cards-weekly-plan-20261220.md.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from trading_intel.timeutils import EARLY_CLOSE, is_trading_session

NEED = ("SPX", "VIX", "VIX9D", "VIX3M", "COR1M", "COR3M", "VIXEQ", "DSPX", "COR10D", "COR90D", "VVIX")
EXTRA = ("VIX6M", "VIX1Y")                      # only the curve card uses these
START = "2014-06-19"                            # first day every NEED series exists
CORR_TRIP, SHARE_TRIP = 25.0, 0.55
ALERT_AT, ALERT_QUIET = 4, 10                   # score 4+ after 10 quiet closes (about 3.6 times a year since 2014)
LONG_STREAK = 8
WINDOW, MONTH = 504, 20                         # two years / one month of sessions
CURVE = (("VIX9D", "9 days"), ("VIX", "30 days"), ("VIX3M", "3 months"), ("VIX6M", "6 months"), ("VIX1Y", "1 year"))
# A long holiday inside the next 9 days pulls VIX9D / VIX3M down (Cboe counts closed days). Median gap to the usual
# level for that VIX / VIX3M and weekday, 2014-2026: Christmas 0.06 (75 days), Thanksgiving 0.08 (96 days).
HOLIDAY_DRAG = {"Christmas": 0.06, "Thanksgiving": 0.08}


def panel(hist: dict[str, list[tuple[date, float]]]) -> pd.DataFrame:
    """One row per session where every NEED series has a close, with the ratios, the score and the next-month result."""
    cols = {}
    for k in (*NEED, *EXTRA):
        rows = hist.get(k) or []
        s = pd.Series([v for _, v in rows], index=pd.to_datetime([d for d, _ in rows]), dtype=float)
        cols[k] = s[~s.index.duplicated(keep="last")]
    f = pd.DataFrame(cols).sort_index()
    f = f[(f.index >= START)].dropna(subset=list(NEED))
    f = f[(f[list(NEED)] > 0).all(axis=1)]
    f["r9"], f["r30"] = f.VIX9D / f.VIX3M, f.VIX / f.VIX3M
    f["gap"], f["share"], f["wing"] = f.COR1M - f.COR3M, f.VIX / f.VIXEQ, f.COR90D - f.COR10D
    f["wing"] = f.wing.where(f.wing > 0).ffill()               # a few bad Cboe prints have both wings equal
    f["score"] = signs(f).sum(axis=1).astype(int)
    fwd = pd.concat([f.SPX.shift(-i) for i in range(1, MONTH + 1)], axis=1)
    f["dip"] = fwd.min(axis=1, skipna=False) / f.SPX - 1       # worst close of the next 20 sessions
    f["after"] = f.SPX.shift(-MONTH) / f.SPX - 1
    return f


def signs(f: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"r9": f.r9 > 1, "r30": f.r30 > 1, "gap": f.gap > 0, "cor": f.COR1M >= CORR_TRIP,
                         "share": f.share >= SHARE_TRIP})


def _dip5(v: pd.DataFrame, mask: pd.Series) -> dict[str, Any]:
    x = v[mask]
    return {"n": int(len(x)), "dip5": round(float((x.dip <= -0.05).mean() * 100), 2) if len(x) else None}


def alert_days(f: pd.DataFrame) -> list[pd.Timestamp]:
    """Closes where the score first reaches ALERT_AT after ALERT_QUIET closes below it."""
    hot = (f.score >= ALERT_AT).to_numpy()
    return [f.index[i] for i in range(ALERT_QUIET, len(f)) if hot[i] and not hot[i - ALERT_QUIET:i].any()]


def streaks(f: pd.DataFrame) -> list[dict[str, Any]]:
    """Runs of closes with 1-month correlation above 3-month. ``after`` / ``dip`` start at the close that ends the run."""
    on = (f.gap > 0).to_numpy()
    out: list[dict[str, Any]] = []
    i = 0
    while i < len(f):
        if not on[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(f) and on[j + 1]:
            j += 1
        r: dict[str, Any] = {"start": f.index[i], "end": f.index[j], "n": j - i + 1, "open": j + 1 >= len(f)}
        if not r["open"]:
            r["since_end"] = len(f) - 1 - j
            r["after"], r["dip"] = float(f.after.iloc[j + 1]), float(f.dip.iloc[j + 1])
        out.append(r)
        i = j + 1
    return out


def turning_points(vals: list[float], keep: int = 3) -> list[int]:
    """First index, up to ``keep`` biggest zigzag turns, last index."""
    n = len(vals)
    step = max(3.0, 0.2 * (max(vals) - min(vals)))
    piv, lo, hi, way = [], 0, 0, 0
    for i in range(1, n):
        lo = i if vals[i] < vals[lo] else lo
        hi = i if vals[i] > vals[hi] else hi
        if way >= 0 and vals[hi] - vals[i] >= step:
            piv.append(hi)
            way, lo = -1, i
        elif way <= 0 and vals[i] - vals[lo] >= step:
            piv.append(lo)
            way, hi = 1, i
    piv = [p for p in dict.fromkeys(piv) if 0 < p < n - 1]
    start = piv.pop(0) if piv and (piv[0] <= 8 or abs(vals[piv[0]] - vals[0]) < step) else 0   # skip a flat first leg
    if n - 1 - (piv[-1] if piv else 0) and piv and abs(vals[piv[-1]] - vals[-1]) < step:
        piv.pop()
    return [start, *piv[-keep:], n - 1]


def since(s: pd.Series, gap: int = 10) -> dict[str, Any] | None:
    """{'side': 'lowest'|'highest', 'day': date} when today's close beats every close for more than ``gap`` sessions."""
    now, past = s.iloc[-1], s.iloc[:-1]
    for side, hit in (("lowest", past <= now), ("highest", past >= now)):
        if not hit.any():
            return {"side": side, "day": None}
        d = hit[hit].index[-1]
        if len(s) - 1 - s.index.get_loc(d) > gap:
            return {"side": side, "day": d.date()}
    return None


def band(f: pd.DataFrame, k: str) -> dict[str, float | str]:
    w = f[k].tail(WINDOW)
    q1, md, q3 = (float(w.quantile(q)) for q in (0.25, 0.5, 0.75))
    now = float(w.iloc[-1])
    return {"now": now, "lo": float(w.min()), "hi": float(w.max()), "q1": q1, "mid": md, "q3": q3,
            "pct": float((w < now).mean() * 100), "zone": "low" if now < q1 else "high" if now > q3 else "usual"}


def peaks(s: pd.Series, n: int = 2, apart: int = 8, floor: float = float("-inf")) -> list[tuple[pd.Timestamp, float]]:
    out: list[tuple[pd.Timestamp, float]] = []
    pos = {d: i for i, d in enumerate(s.index)}
    for d, v in s.iloc[:-1].sort_values(ascending=False).items():
        if v >= floor and all(abs(pos[d] - pos[o]) >= apart for o, _ in out):
            out.append((d, float(v)))
        if len(out) == n:
            break
    return sorted(out)


def holiday_ahead(d: date, days: int = 9) -> str | None:
    """Christmas / Thanksgiving inside the next ``days`` calendar days (the two that move VIX9D)."""
    for i in range(1, days + 1):
        x = d + timedelta(days=i)
        if (x.month, x.day) == (12, 25):
            return "Christmas"
        if x.month == 11 and x.weekday() == 3 and 22 <= x.day <= 28:
            return "Thanksgiving"
    return None


def days_ahead(d: date, n: int = 5) -> list[dict[str, Any]]:
    """The next ``n`` weekdays with closed days, early closes and expiries."""
    from trading_intel.expiry_clock import next_events

    ev = {e["date"]: e["kind"] for e in next_events(d + timedelta(days=1), horizon_days=14)}
    out: list[dict[str, Any]] = []
    x = d
    while len(out) < n:
        x += timedelta(days=1)
        if x.weekday() >= 5:
            continue
        kind = ev.get(x.isoformat())
        if not is_trading_session(x):
            note, off = "closed", True
        elif x in EARLY_CLOSE:
            note, off = f"closes {EARLY_CLOSE[x][0] - 12} pm", True
        elif kind in ("opex", "quarterly_opex"):
            note, off = "options expiry", True
        elif kind == "vixpiration":
            note, off = "VIX expiry", True
        else:
            note, off = "normal", False
        out.append({"day": x.isoformat(), "note": note, "special": off})
    return out


def _smile(rung: dict[str, dict[float, float]], t: float) -> list[tuple[float, float]]:
    from scipy.stats import norm

    pts = []
    for d, iv in rung["put"].items():
        if d <= 45:
            pts.append((norm.ppf(d / 100) * iv * t ** 0.5 + 0.5 * iv * iv * t, iv))
    for d, iv in rung["call"].items():
        if d <= 45:
            pts.append((-norm.ppf(d / 100) * iv * t ** 0.5 + 0.5 * iv * iv * t, iv))
    atm = (rung["put"][50.0] + rung["call"][50.0]) / 2
    pts.append((0.5 * atm * atm * t, atm))
    return sorted(pts)


def priced_odds(rung: dict[str, dict[float, float]], drop: float, days: int = 30) -> float:
    """Chance (0-1) SPX ends ``drop`` lower in ``days``, priced by the put smile (slope of the put price in strike)."""
    from math import exp, log

    from scipy.stats import norm

    t = days / 365
    x, y = zip(*_smile(rung, t), strict=True)

    def put(k: float) -> float:
        iv = float(np.interp(k, x, y)) if k >= x[0] else y[0] + (y[1] - y[0]) / (x[1] - x[0]) * (k - x[0])
        d1 = (-k + 0.5 * iv * iv * t) / (iv * t ** 0.5)
        return exp(k) * norm.cdf(-(d1 - iv * t ** 0.5)) - norm.cdf(-d1)

    s, h = 1 - drop, 0.004
    return float((put(log(s + h)) - put(log(s - h))) / (2 * h))


def skew_facts(now: dict | None, old: dict | None) -> dict[str, Any] | None:
    """Card 8: price of crash / normal insurance, at the price, upside (30-day SPX), now vs the week before."""
    out = {}
    for name, r in (("now", now), ("old", old)):
        try:
            atm = (r["put"][50.0] + r["call"][50.0]) / 2  # type: ignore[index]
            v = {"crash": r["put"][10.0], "put": r["put"][25.0], "atm": atm, "call": r["call"][25.0]}  # type: ignore[index]
            out[name] = {**{k: round(x * 100, 2) for k, x in v.items()}, "ratio": round(v["crash"] / atm, 3),
                         "p5": round(priced_odds(r, 0.05) * 100, 1), "p10": round(priced_odds(r, 0.10) * 100, 1)}  # type: ignore[arg-type]
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            return None
    return out


def vix_split(f: pd.DataFrame) -> pd.DataFrame:
    """Daily VIX change in points = 'together' (index share of stock vol) + 'single' (the stock vol itself)."""
    e2, s2 = f.VIXEQ ** 2, f.share ** 2
    both = f.VIX + f.VIX.shift()
    return pd.DataFrame({"together": s2.diff() * (e2 + e2.shift()) / 2 / both,
                         "single": e2.diff() * (s2 + s2.shift()) / 2 / both, "vix": f.VIX.diff()})


def build(f: pd.DataFrame, upto: date | None = None, futures: list[tuple[date, float]] | None = None,
          skew: tuple[dict | None, dict | None] = (None, None)) -> dict[str, Any] | None:
    """Everything the cards print, as of the last session on or before ``upto``. None when history is too short."""
    if upto is not None:
        f = f[f.index <= pd.Timestamp(upto)]
        f = f.assign(dip=f.dip.where(np.arange(len(f)) < len(f) - MONTH),
                     after=f.after.where(np.arange(len(f)) < len(f) - MONTH))   # an old date must not see its future
    if len(f) < WINDOW + 60:
        return None
    day = f.index[-1].date()
    monday = pd.Timestamp(day - timedelta(days=day.weekday()))
    prev = f[f.index < monday].index[-1]                       # last close of the week before
    i0 = f.index.get_loc(prev)
    wk, was, now = f.iloc[i0 + 1:], f.loc[prev], f.iloc[-1]
    v = f.dropna(subset=["dip", "after"])
    on = {k: bool(x) for k, x in signs(f).iloc[-1].items()}
    split = vix_split(f).iloc[i0 + 1:]
    chg = f.SPX.pct_change()

    mid1, midd = f.COR1M.rolling(WINDOW).median(), f.DSPX.rolling(WINDOW).median()
    boxes = {}
    for name, a, b in (("panic", True, True), ("wave", True, False), ("pickers", False, True), ("quiet", False, False)):
        boxes[name] = _dip5(v, ((v.COR1M > mid1[v.index]) == a) & ((v.DSPX > midd[v.index]) == b) & mid1[v.index].notna())
    last_box = ["panic" if c > a and d > b else "wave" if c > a else "pickers" if d > b else "quiet"
                for c, a, d, b in zip(f.COR1M.tail(6), mid1.tail(6), f.DSPX.tail(6), midd.tail(6), strict=True)]
    m = f.tail(40)
    stops = [{"day": m.index[i].date().isoformat(), "cor": float(m.COR1M.iloc[i]), "disp": float(m.DSPX.iloc[i]),
              "spx": float(m.SPX.iloc[i])} for i in turning_points(m.COR1M.tolist())]

    runs = streaks(f)
    done = [r for r in runs if r["n"] >= LONG_STREAK and not r["open"] and r["after"] == r["after"]]
    last = runs[-1] if runs else None
    al = [d for d in alert_days(f)]
    al_v = v[v.index.isin(al)]
    f60, jump = f.tail(60), f.wing.diff().tail(60)
    jd = jump.idxmax()
    hol = holiday_ahead(day)
    top = f60.COR1M.idxmax()
    share_tail = f.tail(WINDOW)
    lo = {"r9": share_tail.r9.min(), "r30": share_tail.r30.min(), "gap": share_tail.gap.min(),
          "cor": share_tail.COR1M.min(), "share": share_tail.share.min()}
    trip = {"r9": 1.0, "r30": 1.0, "gap": 0.0, "cor": CORR_TRIP, "share": SHARE_TRIP}
    val = {"r9": now.r9, "r30": now.r30, "gap": now.gap, "cor": now.COR1M, "share": now.share}

    def iso(x: Any) -> str | None:  # noqa: ANN401
        return None if x is None else (x.date() if hasattr(x, "date") else x).isoformat()

    lv = lambda r: {k: float(r[k]) for k in (*NEED, *EXTRA, "r9", "r30", "gap", "share", "wing")}  # noqa: E731
    vs = since(f.VIX)
    score = int(now.score)
    bucket = v.score == 0 if score == 0 else v.score.between(1, 2) if score <= 2 else v.score >= 3 if (
        (v.score == score).sum() < 100) else v.score == score
    return {
        "day": day.isoformat(), "prev": iso(prev), "sessions": len(wk), "score": score, "on": on,
        "scores": [{"day": iso(d), "score": int(x)} for d, x in f.score.tail(10).items()],
        "now": lv(now), "was": lv(was), "vix_since": vs and {"side": vs["side"], "day": iso(vs["day"])},
        "odds": {"all": _dip5(v, v.score >= 0), "zero": _dip5(v, v.score == 0), "five": _dip5(v, v.score == 5),
                 "today": _dip5(v, bucket), "gap_on": _dip5(v, v.gap > 0), "gap_off": _dip5(v, v.gap <= 0),
                 "r30_on": _dip5(v, v.r30 > 1), "r30_off": _dip5(v, v.r30 <= 1)},
        "spx": {"week": float(now.SPX / was.SPX - 1), "rv20": float(chg.tail(20).std() * 252 ** 0.5 * 100),
                "big": (lambda s: {"day": iso(s.abs().idxmax()), "ret": float(s[s.abs().idxmax()])})(chg.iloc[i0 + 1:])},
        "band": {k: band(f, k) for k in ("COR1M", "COR3M", "DSPX", "share", "r9", "r30", "wing", "VVIX")},
        "top": {"day": iso(top), **{k: float(f.loc[top, k]) for k in ("COR1M", "COR3M", "DSPX")}},
        "map": {"stops": stops, "mid": [float(mid1.iloc[-1]), float(midd.iloc[-1])], "boxes": boxes,
                "box": last_box[-1], "box_before": last_box[:-1]},
        "split": [{"day": iso(d), "ret": float(chg[d]), "together": float(r.together), "single": float(r.single),
                   "vix": float(r.vix)} for d, r in split.iterrows()],
        "line": {"day": [iso(d) for d in m.index], "r9": m.r9.tolist(), "r30": m.r30.tolist(),
                 "above": int((m.r9 > 1).sum()), "peaks": [{"day": iso(d), "v": x} for d, x in peaks(m.r9, floor=1.0)]},
        "holiday": hol and {"name": hol, "drag": HOLIDAY_DRAG[hol]},
        "curve": [{"name": n, "now": float(now[k]), "was": float(was[k])} for k, n in CURVE
                  if now[k] == now[k] and was[k] == was[k]],
        "futures": [{"month": e.strftime("%b"), "px": p} for e, p in (futures or []) if e > day][:5],
        "skew": skew_facts(*skew),
        "wing": {"peaks": [{"day": iso(d), "v": x} for d, x in peaks(m.wing)],
                 "jump": {"day": iso(jd), "from": float(f.wing.shift()[jd]), "to": float(f.wing[jd])}},
        "streak": {"last": last and {k: (iso(x) if k in ("start", "end") else x) for k, x in last.items()
                                     if k not in ("after", "dip")},
                   "half": float(np.median([r["n"] for r in runs])) if runs else 0.0,
                   "after": sorted(r["after"] * 100 for r in done), "n": len(done),
                   "worst": iso(min(done, key=lambda r: r["after"])["end"]) if done else None,
                   "up": sum(r["after"] > 0 for r in done), "dip5": sum(r["dip"] <= -0.05 for r in done)},
        "watch": [{"k": k, "now": float(val[k]), "trip": trip[k], "on": on[k],
                   "p": float(min(max((val[k] - lo[k]) / (trip[k] - lo[k]), 0.0), 1.0)) if trip[k] > lo[k] else 1.0}
                  for k in ("r9", "r30", "gap", "cor", "share")],
        "ahead": days_ahead(day),
        "alert": {"today": bool(al and al[-1] == f.index[-1]), "days": [iso(d) for d in al[-6:]], "n": len(al_v),
                  "per_year": round(len(al) / max((f.index[-1] - f.index[0]).days / 365.25, 1), 1),
                  "up": int((al_v.after > 0).sum()), "dip5": int((al_v.dip <= -0.05).sum()),
                  "mid": float(al_v.after.median() * 100) if len(al_v) else None,
                  "last": [{"day": iso(d), "score": int(f.score[d]), "after": float(f.after[d] * 100),
                            "dip": float(f.dip[d] * 100)} for d in al_v.index[-4:]]},
    }
