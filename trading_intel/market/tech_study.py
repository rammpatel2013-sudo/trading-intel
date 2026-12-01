"""All-stock technical study (batch5, 2026-12-01) - pure maths on one stock's daily bars.

Mithil 12/01: "we need technical study of all stock as we discuss in ripster cloud one and slope of moving
average or fib retracement" (day trades + 1-6 week swings).

Ripster EMA clouds (the two he uses most):
  fast 5/12   +1 when EMA5 > EMA12 (short-term trend up), -1 below
  trend 34/50 +1 when the close is above the whole 34/50 cloud, -1 below it, 0 inside it
  same two on weekly bars (Friday closes). ``c3450_days`` = sessions the daily 34/50 state has held.
Moving-average slope: % change of the 20 / 50 / 200-session simple average over the last 10 sessions.
Fibonacci: the 126-session (~6 month) swing high and low; ``fib_pos`` 0 = at the low, 1 = at the high, and the
nearest of 0.236 / 0.382 / 0.5 / 0.618 / 0.786 measured from the swing high back toward the low when the swing
was up (low first), from the low toward the high when it was down.
Setup label (first that fits):
  bo20 / bd20      close through the prior 20-session high / low with relative volume >= 1.5
  flip_up / flip_dn  daily 34/50 state turned in the last 3 sessions, weekly 34/50 agrees or is inside
  pullback_up      daily + weekly 34/50 up, 5/12 down, close within 2% of the cloud (buy-the-cloud area)
  pullback_dn      the mirror
  trend_up / trend_dn  daily + weekly 34/50 and 5/12 all agree, 50-day slope the same sign
Descriptors only (rule 4) - a setup label is a description of the chart, not a signal to trade.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

FIBS = (0.236, 0.382, 0.5, 0.618, 0.786)
SWING = 126
MIN_BARS = 60


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def _cloud(close: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    e5, e12, e34, e50 = _ema(close, 5), _ema(close, 12), _ema(close, 34), _ema(close, 50)
    fast = np.sign(e5 - e12).astype(int)
    top, bot = np.maximum(e34, e50), np.minimum(e34, e50)
    trend = pd.Series(np.where(close > top, 1, np.where(close < bot, -1, 0)), index=close.index)
    return fast, trend, top, bot


def _slope(close: pd.Series, n: int, back: int = 10) -> float | None:
    if len(close) < n + back:
        return None
    m = close.rolling(n).mean()
    a, b = m.iloc[-1 - back], m.iloc[-1]
    return round(float(b / a - 1) * 100, 3) if a and a == a and b == b else None


def _f(x: Any, nd: int = 4) -> float | None:  # noqa: ANN401
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if math.isfinite(v) else None


def study(bars: pd.DataFrame) -> dict | None:
    """``bars``: one stock, columns date, high, low, close, volume (any order). The row for the LAST bar."""
    if bars is None or len(bars) < MIN_BARS:
        return None
    d = bars.sort_values("date").reset_index(drop=True)
    d["date"] = pd.to_datetime(d["date"])
    c = pd.to_numeric(d["close"], errors="coerce").astype(float)
    h = pd.to_numeric(d["high"], errors="coerce").astype(float).fillna(c)
    lo = pd.to_numeric(d["low"], errors="coerce").astype(float).fillna(c)
    v = pd.to_numeric(d["volume"], errors="coerce").astype(float).fillna(0.0)
    last = float(c.iloc[-1])
    if not last or last != last:
        return None
    fast, trend, top, bot = _cloud(c)
    state = trend.iloc[-1]
    run = 1
    for x in trend.iloc[-2::-1]:
        if x != state:
            break
        run += 1
    # weekly bars: last close of each week (the current partial week counts as this week)
    wk = c.groupby(d["date"].dt.to_period("W-FRI")).last()
    w_fast = w_trend = None
    if len(wk) >= 12:
        wf, wt, _, _ = _cloud(wk.reset_index(drop=True))
        w_fast, w_trend = int(wf.iloc[-1]), int(wt.iloc[-1])
    t, b = float(top.iloc[-1]), float(bot.iloc[-1])
    edge = t if state == 1 else b          # the edge price is on the side of (above: top, below: bottom)
    cloud_dist = (last / edge - 1) * 100 if state != 0 and edge else 0.0
    # 20-session levels (prior 20, excluding today) + breakouts
    hi20 = float(h.iloc[-21:-1].max()) if len(d) > 21 else None
    lo20 = float(lo.iloc[-21:-1].min()) if len(d) > 21 else None
    avg20 = float(v.iloc[-21:-1].mean()) if len(d) > 21 else None
    relvol = (float(v.iloc[-1]) / avg20) if avg20 else None
    bo20 = bool(hi20 is not None and last > hi20)
    bd20 = bool(lo20 is not None and last < lo20)
    # ATR14
    pc = c.shift(1)
    tr = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1)
    atr14 = float(tr.iloc[-14:].mean()) if len(tr) >= 15 else None
    # Fibonacci on the last SWING sessions
    hs, ls = h.iloc[-SWING:], lo.iloc[-SWING:]
    ih, il = int(hs.values.argmax()), int(ls.values.argmin())
    shi, slo = float(hs.iloc[ih]), float(ls.iloc[il])
    up = il < ih
    rng = shi - slo
    fib_pos = fib_near = fib_px = None
    if rng > 0:
        fib_pos = (last - slo) / rng
        # retracement levels measured back from the end of the swing
        levels = {f: (shi - f * rng) if up else (slo + f * rng) for f in FIBS}
        fib_near, fib_px = min(levels.items(), key=lambda kv: abs(kv[1] - last))
    dv = float((c.iloc[-20:] * v.iloc[-20:]).mean()) if len(d) >= 20 else None
    s50 = _slope(c, 50)
    out = {
        "close": _f(last), "c512_d": int(fast.iloc[-1]), "c3450_d": int(state), "c3450_days": run,
        "c512_w": w_fast, "c3450_w": w_trend, "cloud_dist": _f(cloud_dist, 3),
        "slope20": _slope(c, 20), "slope50": s50, "slope200": _slope(c, 200),
        "above200": bool(last > c.rolling(200).mean().iloc[-1]) if len(c) >= 200 else None,
        "swing_hi": _f(shi), "swing_lo": _f(slo), "swing_up": bool(up), "fib_pos": _f(fib_pos, 3),
        "fib_near": fib_near, "fib_near_px": _f(fib_px),
        "hi20": _f(hi20), "lo20": _f(lo20), "bo20": bo20, "bd20": bd20,
        "day_high": _f(h.iloc[-1]), "day_low": _f(lo.iloc[-1]), "atr14": _f(atr14),
        "relvol": _f(relvol, 2), "dv20": _f(dv, 0),
    }
    out["setup"] = setup(out)
    return out


def setup(r: dict) -> str | None:
    rv = r.get("relvol") or 0.0
    dd, wd, fd = r.get("c3450_d"), r.get("c3450_w"), r.get("c512_d")
    s50 = r.get("slope50") or 0.0
    near = abs(r.get("cloud_dist") or 99.0) <= 2.0
    if r.get("bo20") and rv >= 1.5:
        return "bo20"
    if r.get("bd20") and rv >= 1.5:
        return "bd20"
    if dd == 1 and (r.get("c3450_days") or 99) <= 3 and wd in (1, 0):
        return "flip_up"
    if dd == -1 and (r.get("c3450_days") or 99) <= 3 and wd in (-1, 0):
        return "flip_dn"
    if dd == 1 and wd == 1 and fd == -1 and near:
        return "pullback_up"
    if dd == -1 and wd == -1 and fd == 1 and near:
        return "pullback_dn"
    if dd == 1 and wd == 1 and fd == 1 and s50 > 0:
        return "trend_up"
    if dd == -1 and wd == -1 and fd == -1 and s50 < 0:
        return "trend_dn"
    return None
