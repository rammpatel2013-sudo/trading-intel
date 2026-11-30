"""Component breadth under each ETF (2026-11-23) - pure maths, tested in tests/etf_board/test_components.py.

[stated] Mithil 11/23: "looking into component stock n how they r doing. Tell tell sign is : is breakout working.
Also slope of MA is key". The ETF's price is a weighted average and moves last; its holdings show rotation first.

Per ETF, weighted by fund weight over the holdings we have bars for (``cover`` = that weight share):
  ma50_up   share of holdings whose 50-day average is higher than 10 sessions ago (rising slope)
  ma150_up  same for the 150-day (~30-week, Weinstein Stage 2) average
  ma50_chg  ma50_up now minus 10 sessions ago (is the slope breadth turning)
  bo_n      holdings with a breakout - a close above the prior 50-day closing high - 5 to 20 sessions ago
  bo_hold   weighted share of those still at / above that breakout level today ("is the breakout working")
  series    ma50_up for the last ~60 sessions (card chart vs the ETF's price)
Leg (+1 in / -1 out / 0): slope part (ma50_chg >= +5 pts / <= -5 pts) + breakout part (>= 3 breakouts and
bo_hold >= 60% / <= 40%); the sign of the sum. Uses TODAY's holdings for history (small look-back bias, noted).
Descriptor only (rule 4).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

import numpy as np

# board ETFs that hold stocks (the rest hold futures / bonds / vol - no components)
STOCK_ETFS: tuple[str, ...] = tuple(
    "XLE XOP IEO OIH FCG CRAK AMLP MLPX IBB IHE XPH ARKG XAR SHLD ROKT BUG PKW CGW MOO BOAT RSP USMV QQQ SPY VFMF "
    "PHO JEDI".split()
)
MA_FAST, MA_SLOW, SLOPE_LAG = 50, 150, 10
BO_LOOK, BO_MIN_AGE, BO_MAX_AGE = 50, 5, 20
SERIES = 60
SLOPE_CUT, HOLD_IN, HOLD_OUT, MIN_BO = 0.05, 0.60, 0.40, 3


def norm_symbol(s: str) -> str:
    return s.strip().upper().replace(".", "-").replace("/", "-")


def _sma(c: np.ndarray, n: int) -> np.ndarray:
    """Trailing n-day mean; NaN until n valid closes (NaNs break the window)."""
    out = np.full(len(c), np.nan)
    if len(c) < n:
        return out
    cs = np.concatenate([[0.0], np.cumsum(np.nan_to_num(c))])
    ok = np.concatenate([[0], np.cumsum(~np.isnan(c))])
    s = (cs[n:] - cs[:-n]) / n
    full = (ok[n:] - ok[:-n]) == n
    out[n - 1 :] = np.where(full, s, np.nan)
    return out


def _rising(c: np.ndarray, n: int) -> np.ndarray:
    """1.0 rising / 0.0 not / NaN unknown, per day: SMA(n) today > SMA(n) SLOPE_LAG sessions ago."""
    m = _sma(c, n)
    out = np.full(len(c), np.nan)
    a, b = m[SLOPE_LAG:], m[:-SLOPE_LAG]
    v = ~(np.isnan(a) | np.isnan(b))
    out[SLOPE_LAG:][v] = (a[v] > b[v]).astype(float)
    return out


def breakout(c: np.ndarray) -> tuple[float, bool] | None:
    """Most recent breakout 5-20 sessions ago -> (level, still working today); None if no breakout."""
    t = len(c) - 1
    for b in range(t - BO_MIN_AGE, max(BO_LOOK, t - BO_MAX_AGE) - 1, -1):
        prior = c[b - BO_LOOK : b]
        if np.isnan(c[b]) or np.isnan(prior).any():
            continue
        lvl = prior.max()
        if c[b] > lvl:  # most recent close above the prior 50-day closing high, 5-20 sessions back
            return float(lvl), bool(not np.isnan(c[t]) and c[t] >= lvl)
    return None


def _wavg(vals: Sequence[float], w: Sequence[float]) -> float | None:
    pairs = [(v, x) for v, x in zip(vals, w, strict=True) if not np.isnan(v)]
    tot = sum(x for _, x in pairs)
    return sum(v * x for v, x in pairs) / tot if tot > 0 else None


def breadth(dates: Sequence[date], holdings: Mapping[str, float], closes: Mapping[str, Mapping[date, float]]) -> dict:
    """Component breadth for one ETF on its own session dates (last = today)."""
    total = sum(w for w in holdings.values() if w and w > 0)
    syms = [s for s, w in holdings.items() if w and w > 0 and s in closes]
    out: dict = {"n_holdings": len(holdings), "n_bars": len(syms), "cover": None, "ma50_up": None, "ma150_up": None,
                 "ma50_chg": None, "bo_n": 0, "bo_hold": None, "series": [], "leg": 0}
    if not syms or not total or len(dates) < MA_FAST + SLOPE_LAG + 1:
        return out
    mat = np.array([[closes[s].get(d, np.nan) for d in dates] for s in syms], float)
    w = np.array([holdings[s] for s in syms], float)
    have = ~np.isnan(mat[:, -1])
    out["cover"] = round(float(w[have].sum() / total), 3)
    f = np.array([_rising(r, MA_FAST) for r in mat])
    sl = np.array([_rising(r, MA_SLOW) for r in mat])
    n = len(dates)
    ser = [_wavg(f[:, i], w) for i in range(max(0, n - SERIES), n)]
    out["series"] = [None if v is None else round(v, 3) for v in ser]
    out["ma50_up"] = ser[-1]
    out["ma150_up"] = _wavg(sl[:, -1], w)
    if len(ser) > SLOPE_LAG and ser[-1] is not None and ser[-1 - SLOPE_LAG] is not None:
        out["ma50_chg"] = ser[-1] - ser[-1 - SLOPE_LAG]
    bos = [(breakout(r), x) for r, x in zip(mat, w, strict=True)]
    bos = [(b, x) for b, x in bos if b is not None]
    out["bo_n"] = len(bos)
    if bos:
        out["bo_hold"] = sum(x for b, x in bos if b[1]) / sum(x for _, x in bos)
    out["leg"] = leg(out["ma50_chg"], out["bo_n"], out["bo_hold"])
    for k in ("ma50_up", "ma150_up", "ma50_chg", "bo_hold"):
        if out[k] is not None:
            out[k] = round(float(out[k]), 3)
    return out


def leg(ma50_chg: float | None, bo_n: int, bo_hold: float | None) -> int:
    s = 0
    if ma50_chg is not None:
        s += 1 if ma50_chg >= SLOPE_CUT else -1 if ma50_chg <= -SLOPE_CUT else 0
    if bo_n >= MIN_BO and bo_hold is not None:
        s += 1 if bo_hold >= HOLD_IN else -1 if bo_hold <= HOLD_OUT else 0
    return (s > 0) - (s < 0)
