"""Trade grader - pricing and simulation (2026-12-02). Pure maths, no I/O.

  Leg / parse_legs()  "+1 P350 -2 P340 +1 P330" -> legs
  Smile               cubic fit of the chain's out-of-the-money IVs against log(strike/spot); "sticky
                      moneyness": when price moves, each strike's IV slides along the same curve
  value()             Black-Scholes value of a set of legs at any spot / time left
  payoff_grid()       P/L at expiry across a price grid (per 1 lot, in option points)
  greeks()            delta, theta per day, vega per vol point (bump-and-reprice)
  simulate()          day-by-day price paths (fat-tailed, df 4) with exits: take profit, stop, or hold to
                      expiry - returns the share of paths that hit the target first and the average P/L
Prices are per share (x100 per contract). Descriptors, not signals (rule 4).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from trading_intel.greeks.black_scholes import bs_call_price, bs_put_price

LEG_RE = re.compile(r"([+-]?\d*)\s*([CPcp])\s*(\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class Leg:
    qty: int        # + long, - short
    cp: str         # "C" or "P"
    strike: float

    def label(self) -> str:
        return f"{'+' if self.qty > 0 else ''}{self.qty} {self.cp}{self.strike:g}"


def parse_legs(spec: str) -> list[Leg]:
    """'+1 P350 -2 P340 +1 P330' (qty optional, default +1) -> legs. Raises ValueError if empty."""
    legs = []
    for q, cp, k in LEG_RE.findall(spec.replace(",", " ")):
        qty = int(q) if q not in ("", "+", "-") else (-1 if q == "-" else 1)
        if qty:
            legs.append(Leg(qty, cp.upper(), float(k)))
    if not legs:
        raise ValueError(f"no legs found in {spec!r}; use e.g. '+1 P350 -2 P340 +1 P330'")
    return legs


class Smile:
    """IV by strike from the chain: OTM puts below spot, OTM calls above, cubic in log-moneyness."""

    def __init__(self, chain: pd.DataFrame, spot: float, *, span: float = 0.25) -> None:
        c = chain.dropna(subset=["iv"])
        c = c[(c["iv"] > 0.02) & (c["iv"] < 3.0)]
        otm = c[((c["cp"] == "P") & (c["strike"] <= spot)) | ((c["cp"] == "C") & (c["strike"] > spot))]
        x = np.log(otm["strike"].to_numpy(float) / spot)
        keep = np.abs(x) <= span
        x, y = x[keep], otm["iv"].to_numpy(float)[keep]
        if len(x) < 4:
            raise ValueError("not enough option IVs near the money to fit a smile")
        self.ref = spot
        self.lo, self.hi = float(x.min()), float(x.max())
        self.coef = np.polyfit(x, y, 3 if len(x) >= 6 else 2)
        self.atm = float(self.iv(np.array([spot]), spot)[0])

    def iv(self, strike: np.ndarray | float, spot: np.ndarray | float) -> np.ndarray:
        x = np.clip(np.log(np.asarray(strike, float) / np.asarray(spot, float)), self.lo, self.hi)
        return np.clip(np.polyval(self.coef, x), 0.05, 3.0)


def value(legs: list[Leg], spot: np.ndarray | float, t_years: float, smile: Smile, r: float) -> np.ndarray:
    """Value of the legs (per share, signed: + = worth money to us) at ``spot`` with ``t_years`` left."""
    s = np.asarray(spot, float)
    if t_years <= 1e-6:
        return sum(lg.qty * (np.maximum(s - lg.strike, 0) if lg.cp == "C" else np.maximum(lg.strike - s, 0))
                   for lg in legs)
    total = np.zeros_like(s, dtype=float)
    for lg in legs:
        sig = smile.iv(lg.strike, s)
        k = np.full_like(s, lg.strike, dtype=float)
        px = (bs_call_price if lg.cp == "C" else bs_put_price)(s, k, sig, np.full_like(s, t_years), r)
        total = total + lg.qty * px
    return total


def payoff_grid(legs: list[Leg], entry: float, spot: float, *, width: float = 0.25,
                n: int = 401) -> tuple[np.ndarray, np.ndarray]:
    """(grid, P/L at expiry per share) over spot*(1 +/- width)."""
    grid = np.linspace(spot * (1 - width), spot * (1 + width), n)
    return grid, value(legs, grid, 0.0, None, 0.0) - entry  # type: ignore[arg-type]


def greeks(legs: list[Leg], spot: float, t_years: float, smile: Smile, r: float) -> dict[str, float]:
    """Delta (per $1), theta (per calendar day), vega (per 1 vol point, parallel shift) - per share."""
    v0 = float(value(legs, spot, t_years, smile, r))
    up, dn = float(value(legs, spot + 1, t_years, smile, r)), float(value(legs, spot - 1, t_years, smile, r))
    th = float(value(legs, spot, max(t_years - 1 / 365, 1e-6), smile, r)) - v0
    bumped = _Shifted(smile, 0.01)
    vg = float(value(legs, spot, t_years, bumped, r)) - v0  # type: ignore[arg-type]
    return {"delta": (up - dn) / 2, "gamma": up - 2 * v0 + dn, "theta": th, "vega": vg}


class _Shifted:
    def __init__(self, smile: Smile, shift: float) -> None:
        self._s, self._d = smile, shift

    def iv(self, strike: np.ndarray | float, spot: np.ndarray | float) -> np.ndarray:
        return self._s.iv(strike, spot) + self._d


@dataclass(frozen=True)
class SimResult:
    p_target_first: float
    p_stop_first: float
    avg_pl: float          # per share, after exits
    median_days_to_target: float | None


def paths(spot: float, vol: float, sessions: int, *, drift_total: float = 0.0, n: int = 20000,
          seed: int = 7) -> np.ndarray:
    """(n, sessions) price paths: fat-tailed daily moves (Student t, df 4, scaled to ``vol`` a year)."""
    rng = np.random.default_rng(seed)
    z = rng.standard_t(4, (n, sessions)) / np.sqrt(2.0)
    lr = z * vol / np.sqrt(252.0) + drift_total / sessions
    return spot * np.exp(np.cumsum(lr, axis=1))


def simulate(legs: list[Leg], entry: float, price_paths: np.ndarray, cal_days: float, smile: Smile, r: float,
             *, target: float, stop: float) -> SimResult:
    """Walk each path one session at a time, re-pricing the legs; exit at +``target`` or -``stop``
    (per share P/L), else hold to expiry. Same stop/target logic for debit and credit trades."""
    n, sessions = price_paths.shape
    step = cal_days / sessions
    pl = np.empty((n, sessions))
    for d in range(sessions):
        t_left = max(cal_days - step * (d + 1), 0.0) / 365.0
        pl[:, d] = value(legs, price_paths[:, d], t_left, smile, r) - entry
    idx = np.arange(sessions)
    hit_t = np.where(pl >= target, idx, sessions).min(axis=1)
    hit_s = np.where(pl <= -stop, idx, sessions).min(axis=1)
    t_first = (hit_t < hit_s) & (hit_t < sessions)
    s_first = (hit_s < hit_t) & (hit_s < sessions)
    out = np.where(t_first, target, np.where(s_first, -stop, pl[:, -1]))
    med = float(np.median(hit_t[t_first] + 1)) if t_first.any() else None
    return SimResult(float(t_first.mean()), float(s_first.mean()), float(out.mean()), med)


def risk_neutral_cdf(smile: Smile, spot: float, t_years: float, r: float) -> tuple[np.ndarray, np.ndarray]:
    """Market-implied chance of finishing below each price (from call-price slope across strikes)."""
    k = np.linspace(spot * 0.6, spot * 1.4, 1601)
    c = bs_call_price(spot, k, smile.iv(k, spot), np.full_like(k, t_years), r)
    cdf = np.clip(1 + np.exp(r * t_years) * np.gradient(c, k), 0, 1)
    return k, np.maximum.accumulate(cdf)


def prob_profit(legs: list[Leg], entry: float, smile: Smile, spot: float, t_years: float, r: float) -> float:
    """Market-implied chance the trade is above water at expiry."""
    k, cdf = risk_neutral_cdf(smile, spot, t_years, r)
    pdf = np.diff(cdf, prepend=0.0)
    pl = value(legs, k, 0.0, smile, r) - entry
    return float(pdf[pl > 0].sum())
