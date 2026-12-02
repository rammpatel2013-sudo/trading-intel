"""Trade grader - context + grade one trade (2026-12-02).

build_context(MarketInputs) -> Context   price picture (4H / daily / weekly), levels, smile, realized moves
grade(Context, legs)        -> dict      the 8-part grade, P/L shape, exits, sizing, simulated odds
Exit rules (Mithil, 2026-12-02): debit -> take +50% of the debit, stop at -50%; credit -> take 50% of the
credit, stop when the loss equals the credit. Size = whole lots so the stop costs at most ``budget`` dollars.
Descriptors, not signals (rule 4).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from trading_intel.grader import scoring as sc
from trading_intel.grader import technicals as tx
from trading_intel.grader.inputs import MarketInputs
from trading_intel.grader.pricing import (
    Leg,
    Smile,
    greeks,
    paths,
    payoff_grid,
    prob_profit,
    simulate,
    value,
)

DRIFTS = {"flat": 0.0, "down": -0.03, "up": 0.03}
MAX_LOTS = 10        # a tiny premium never turns into a pile of contracts
WORST_CASE_X = 4.0   # lots also capped so holding to expiry without the stop costs at most 4x the loss budget


@dataclass
class Context:
    mi: MarketInputs
    frames: dict[str, pd.DataFrame]
    by_tf: dict[str, float]
    bias: float
    levels: dict[str, float]
    pocket: tuple[float, float] | None
    profile: tx.Profile | None
    smile: Smile
    t_years: float
    rv: float
    rv20: float | None
    rv60: float | None
    sims: dict[str, np.ndarray] = field(default_factory=dict)


def build_context(mi: MarketInputs, *, n_paths: int = 12000) -> Context:
    frames = {"d": tx.frame(mi.daily), "w": tx.frame(tx.weekly(mi.daily))}
    if not mi.h4.empty:
        frames = {"4h": tx.frame(mi.h4), **frames}
    by_tf = {k: round(tx.bias(f), 2) for k, f in frames.items()}
    sw = tx.swing(mi.daily)
    vp_bars = mi.h1[mi.h1.index >= pd.Timestamp(sw.low_date)] if not mi.h1.empty else mi.daily.loc[sw.low_date:]
    prof = tx.volume_profile(vp_bars) if len(vp_bars) >= 5 else None
    levels: dict[str, float] = {}
    for k, v in (("call_wall", mi.call_wall), ("put_wall", mi.put_wall), ("flip", mi.gamma_flip)):
        if v is not None:
            levels[k] = round(float(v), 2)
    if prof:
        levels.update(vpoc=prof.poc, val=prof.val, vah=prof.vah)
    levels.update({f"fib{int(f*1000)}": v for f, v in sw.fibs.items()})
    if sw.avwap:
        levels["avwap"] = sw.avwap
    rv20, rv60 = tx.realized_vol(mi.daily["c"], 20), tx.realized_vol(mi.daily["c"], 60)
    rvs = [x for x in (rv20, rv60) if x]
    smile = Smile(mi.chain, mi.spot)
    rv = float(np.mean(rvs)) if rvs else smile.atm
    ctx = Context(mi, frames, by_tf, round(tx.blended_bias(by_tf), 2), levels,
                  tx.thin_pocket(prof) if prof else None, prof, smile, mi.cal_days / 365.0, rv, rv20, rv60)
    ctx.sims = {k: paths(mi.spot, rv, mi.sessions, drift_total=d, n=n_paths, seed=7 + i)
                for i, (k, d) in enumerate(DRIFTS.items())}
    return ctx


def _holidays_inside(today: date, expiry: date) -> bool:
    return any(today <= date(y, m, d) <= expiry for y in (today.year, today.year + 1)
               for m, d in ((12, 25), (1, 1)))


def leg_prices(ctx: Context, legs: list[Leg]) -> tuple[float | None, float]:
    """(quote-mid entry per share or None, min OI). None unless every leg has a live bid/ask. Per-leg snapshot
    IVs or last trades are not used for entry: half a vol point of noise per leg can halve a fly's price."""
    mi, ch = ctx.mi, ctx.mi.chain
    total, mids, oi = 0.0, True, []
    for lg in legs:
        row = ch[(ch["cp"] == lg.cp) & (np.isclose(ch["strike"], lg.strike))]
        if row.empty:
            raise ValueError(f"{lg.cp}{lg.strike:g} is not listed for {mi.expiry}")
        r = row.iloc[0]
        oi.append(float(r["oi"]) if pd.notna(r["oi"]) else 0.0)
        if r.get("px_src") == "mid":
            total += lg.qty * float(r["px"])
        else:
            mids = False
    return (total if mids else None), (min(oi) if oi else 0.0)


def grade(ctx: Context, legs: list[Leg], *, budget: float = 250.0, name: str | None = None,
          family: str | None = None) -> dict[str, Any]:
    mi, sm = ctx.mi, ctx.smile
    fair = float(value(legs, mi.spot, ctx.t_years, sm, mi.r))
    mid, min_oi = leg_prices(ctx, legs)
    entry, src = (mid, "quote mid") if mid is not None else (fair, "smile curve, no live quote")
    grid, pl = payoff_grid(legs, entry, mi.spot, width=0.5, n=801)
    max_gain, max_loss = float(pl.max()), float(-pl.min())
    edge_drop = pl[0] < pl[10] - 1e-9 or pl[-1] < pl[-11] - 1e-9
    undefined = bool(edge_drop and (pl[0] <= pl.min() + 1e-9 or pl[-1] <= pl.min() + 1e-9))
    debit = entry > 0
    prem = abs(entry)
    target = 0.5 * prem
    stop = 0.5 * prem if debit else prem
    g = greeks(legs, mi.spot, ctx.t_years, sm, mi.r)
    sims = {k: simulate(legs, entry, p, mi.cal_days, sm, mi.r, target=target, stop=stop)
            for k, p in ctx.sims.items()}
    p_rn = prob_profit(legs, entry, sm, mi.spot, ctx.t_years, mi.r)
    rich_puts = sum(lg.qty * (float(sm.iv(lg.strike, mi.spot)) - sm.atm) * 100
                    for lg in legs if lg.cp == "P" and lg.strike < mi.spot)
    pl_at = {k: float(np.interp(v, grid, pl)) for k, v in ctx.levels.items() if k in sc.LEVEL_PULL}
    today = mi.asof.date()
    parts = [
        sc.price_part(fair - entry, max(max_gain, 1e-6), src),
        sc.vol_part(g["vega"] / max(stop, 1e-9), sm.atm, ctx.rv),
        sc.skew_part(rich_puts, mi.rr25_pct),
        sc.time_part(g["theta"], stop, holidays=_holidays_inside(today, mi.expiry),
                     earnings_inside=bool(mi.earnings and mi.earnings <= mi.expiry), short_premium=not debit),
        sc.odds_part(sims["flat"].p_target_first, sims["flat"].avg_pl, stop, p_rn),
        sc.levels_part(pl_at, ctx.levels),
        sc.trend_part(ctx.bias, g["delta"], ctx.by_tf),
        sc.liquidity_part(min_oi, len(legs)),
    ]
    tot = sc.total(parts)
    if undefined:
        tot = min(tot, 30.0)
    lots = 0 if undefined else max(1, int(budget // max(stop * 100, 1e-9)))
    if not undefined and max_loss > 0:
        lots = max(1, min(lots, int(WORST_CASE_X * budget // (max_loss * 100)) or 1))
    lots = min(lots, MAX_LOTS)
    be = _breakevens(grid, pl)
    return {
        "name": name or " ".join(lg.label() for lg in legs), "family": family,
        "legs": [lg.label() for lg in legs], "expiry": mi.expiry.isoformat(),
        "entry": round(entry, 2), "entry_src": src, "fair": round(fair, 2), "debit": debit,
        "max_gain": round(max_gain, 2), "max_loss": None if undefined else round(max_loss, 2),
        "undefined_risk": undefined, "breakevens": be,
        "target": round(target, 2), "stop": round(stop, 2),
        "exit_take": round(entry + target, 2), "exit_stop": round(entry - stop, 2),
        "lots": lots, "dollars_at_risk": round(lots * stop * 100), "dollars_target": round(lots * target * 100),
        "greeks": {k: round(v, 3) for k, v in g.items()},
        "odds": {k: {"target_first": round(s.p_target_first, 2), "stop_first": round(s.p_stop_first, 2),
                     "avg_pl_dollars": round(s.avg_pl * 100), "median_days": s.median_days_to_target}
                 for k, s in sims.items()},
        "p_profit_market": round(p_rn, 2),
        "ev_per_stop": round(sims["flat"].avg_pl / max(stop, 1e-9), 2),
        "parts": [{"key": p.key, "name": sc.NAMES[p.key], "weight": sc.WEIGHTS[p.key], "score": round(p.score, 1),
                   "why": p.why} for p in parts],
        "total": round(tot, 1), "letter": sc.letter(tot),
        "payoff": {"grid": [round(x, 2) for x in grid[::8]], "pl": [round(float(y), 3) for y in pl[::8]]},
    }


def _breakevens(grid: np.ndarray, pl: np.ndarray) -> list[float]:
    s = np.sign(pl)
    ix = np.where(np.diff(s) != 0)[0]
    return [round(float(np.interp(0, [pl[i], pl[i + 1]], [grid[i], grid[i + 1]])
                         if pl[i] < pl[i + 1] else np.interp(0, [pl[i + 1], pl[i]], [grid[i + 1], grid[i]])), 2)
            for i in ix]


def summary(ctx: Context) -> dict[str, Any]:
    """The price picture in numbers (for the card header and the tools)."""
    mi = ctx.mi
    last = {k: f.iloc[-1] for k, f in ctx.frames.items()}
    return {
        "symbol": mi.symbol, "asof": mi.asof.strftime("%Y-%m-%d %H:%M"), "spot": round(mi.spot, 2),
        "expiry": mi.expiry.isoformat(), "days": int(mi.cal_days), "sessions": mi.sessions,
        "lean": {"blended": ctx.bias, **ctx.by_tf},
        "rsi": {k: (round(float(v["rsi"]), 1) if pd.notna(v["rsi"]) else None) for k, v in last.items()},
        "macd_hist": {k: (round(float(v["hist"]), 2) if pd.notna(v["hist"]) else None) for k, v in last.items()},
        "levels": ctx.levels, "thin_pocket": ctx.pocket,
        "iv_atm": round(ctx.smile.atm, 4), "rv20": ctx.rv20 and round(ctx.rv20, 4),
        "rv60": ctx.rv60 and round(ctx.rv60, 4), "net_gex": mi.net_gex, "net_gex_pct": mi.net_gex_pct,
        "rr25_pct": mi.rr25_pct, "earnings": mi.earnings.isoformat() if mi.earnings else None,
        "sources": mi.sources,
    }

