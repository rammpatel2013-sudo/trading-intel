"""McElligott's three testable signals, as pure functions (2026-11-25, monday1 #25; digest
claude/mcelligott-digest-20261124.md section 3). Inputs are aligned daily series (oldest first); outputs are
event lists + forward-return stats against the unconditional base. No I/O - scripts/mcelligott_tests.py feeds
them from the DB (+ Cboe history files for SKEW / COR1M when the DB is short) and writes the report.

S1 skew steepening near the high (Nomura 6/25/25 "DOG DAYS"): 2-week rise in skew >= its 93rd percentile with SPX
   within 2% of its high -> 1 month later SPX median -0.9% (38% up), VIX median +18.9% (85% higher). Nomura used
   3-month 25-delta skew; the free long-history proxy is the Cboe SKEW index (30-day tail), named as such.
S2 vol-control mega-buy (6/26/25): the largest projected 1-month vol-control buys (50 bp a day assumed for the
   next month) -> SPX higher 1 and 2 months later in all of Nomura's top-10 cases.
S3 dispersion / low implied correlation (2/12/26 "Nasty S&P backtest"): implied correlation at an extreme low
   -> index fine for a month, median SPX negative 2-3 months later.
Descriptor only (rule 4).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import median


def pctile_rank(xs: Sequence[float | None], i: int, lookback: int | None = None) -> float | None:
    """Share of the values before ``i`` (within ``lookback``) that are strictly below xs[i] (ties do not count,
    so a flat series never ranks high); None without 60 values."""
    x = xs[i]
    if x is None:
        return None
    lo = 0 if lookback is None else max(0, i - lookback)
    past = [v for v in xs[lo:i] if v is not None]
    if len(past) < 60:
        return None
    return sum(1 for v in past if v < x) / len(past)


def fwd(xs: Sequence[float | None], i: int, h: int) -> float | None:
    if i + h >= len(xs) or not xs[i] or not xs[i + h]:
        return None
    return xs[i + h] / xs[i] - 1.0


def stats(rets: Sequence[float | None]) -> dict:
    r = [x for x in rets if x is not None]
    if not r:
        return {"n": 0}
    return {"n": len(r), "median_pct": round(100 * median(r), 2), "mean_pct": round(100 * sum(r) / len(r), 2),
            "up_share": round(sum(1 for x in r if x > 0) / len(r), 3)}


def spaced(idx: Sequence[int], gap: int) -> list[int]:
    out: list[int] = []
    for i in idx:
        if not out or i - out[-1] >= gap:
            out.append(i)
    return out


def _report(dates: Sequence, spx: Sequence[float | None], ev: Sequence[int], horizons: Sequence[int],
            vix: Sequence[float | None] | None = None) -> dict:
    out = {"events": [str(dates[i])[:10] for i in ev], "n_events": len(ev)}
    for h in horizons:
        out[f"spx_{h}d"] = stats([fwd(spx, i, h) for i in ev])
        out[f"base_{h}d"] = stats([fwd(spx, i, h) for i in range(len(spx))])
        if vix is not None:
            out[f"vix_{h}d"] = stats([fwd(vix, i, h) for i in ev])
            out[f"vix_base_{h}d"] = stats([fwd(vix, i, h) for i in range(len(vix))])
    return out


def s1_skew_steepening(dates: Sequence, spx: Sequence[float | None], skew: Sequence[float | None],
                       vix: Sequence[float | None], *, chg_days: int = 10, pct: float = 0.93,
                       near_high: float = 0.02, horizon: int = 21) -> dict:
    chg = [None if i < chg_days or skew[i] is None or skew[i - chg_days] is None else skew[i] - skew[i - chg_days]
           for i in range(len(skew))]
    hi, ev = 0.0, []
    for i, p in enumerate(spx):
        if p:
            hi = max(hi, p)
        r = pctile_rank(chg, i)
        if p and r is not None and r >= pct and p >= hi * (1 - near_high):
            ev.append(i)
    ev = spaced(ev, horizon)
    return {"rule": f"skew {chg_days}-day rise >= {int(pct * 100)}th pct, SPX within {near_high:.0%} of its high",
            **_report(dates, spx, ev, (horizon,), vix)}


def vol_control_projection(spx: Sequence[float | None], *, window: int = 63, horizon: int = 21,
                           daily_move: float = 0.005, target: float = 0.10, cap: float = 1.5) -> list[float | None]:
    """Projected 1-month change in vol-control exposure for each day: today's trailing-``window`` realized vol vs
    the same window rolled forward ``horizon`` days of +-``daily_move`` (Nomura's 50 bp assumption)."""
    lr = [None] + [math.log(spx[i] / spx[i - 1]) if spx[i] and spx[i - 1] else None for i in range(1, len(spx))]
    out: list[float | None] = []
    for i in range(len(spx)):
        past = [x for x in lr[max(1, i - window + 1):i + 1] if x is not None]
        if len(past) < window - 2:
            out.append(None)
            continue
        fut = past[horizon:] + [daily_move] * min(horizon, len(past))
        rv0 = math.sqrt(sum(x * x for x in past) / len(past) * 252)
        rv1 = math.sqrt(sum(x * x for x in fut) / len(fut) * 252)
        out.append(min(target / rv1, cap) - min(target / rv0, cap) if rv0 and rv1 else None)
    return out


def s2_vol_control_megabuy(dates: Sequence, spx: Sequence[float | None], *, top: int = 10) -> dict:
    proj = vol_control_projection(spx)
    order = sorted((i for i, v in enumerate(proj) if v is not None), key=lambda i: -proj[i])
    ev = sorted(spaced(sorted(order[: top * 30]), 21))           # candidates, then keep spaced events
    ev = sorted(sorted(ev, key=lambda i: -proj[i])[:top])
    rep = _report(dates, spx, ev, (21, 42))
    rep["rule"] = f"top {top} projected 1-month vol-control buys (50 bp/day assumed), events >= 21 sessions apart"
    rep["exposure_change"] = [round(proj[i], 3) for i in ev]
    return rep


def s3_low_correlation(dates: Sequence, spx: Sequence[float | None], corr: Sequence[float | None], *,
                       pct: float = 0.02, lookback: int = 756) -> dict:
    ev = [i for i in range(len(corr)) if (r := pctile_rank(corr, i, lookback)) is not None and r <= pct]
    ev = spaced(ev, 63)
    return {"rule": f"implied correlation at or under its {int(pct * 100)}th pct (3-year lookback), events 63 apart",
            **_report(dates, spx, ev, (21, 42, 63))}
