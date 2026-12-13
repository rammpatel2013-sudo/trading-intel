"""Gamma flip point (zero-gamma price) via Black-Scholes repricing.

The flip point is the underlying price at which net dealer gamma exposure
crosses zero — below it dealers are typically short gamma (move-amplifying),
above it long gamma (move-dampening). It is a *regime descriptor*, not a
signal (CLAUDE.md rule 4).

Method (chosen 2026-05-21): for each option recompute its Black-Scholes gamma
at a candidate spot ``S`` from the option's strike, IV and time-to-expiry, then
sum the sign-weighted dollar-gamma across the chain and find the zero.
2026-12-13: ``gex_flip`` now uses the house definitions (D1 clock, D6 nearest crossing) - see its docstring.

    net_gex(S) = Σ  sign · Γ_BS(S; K, σ, T) · oi · multiplier · S² · 0.01

Returns ``None`` if net gamma does not change sign across the search interval.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from trading_intel.timeutils import eastern_now

_SIGN = {"C": 1.0, "P": -1.0}
_DEFAULT_MULTIPLIER = 100.0
# Convex returns expiration as days since the Unix epoch (e.g. 20595 = 2026-05-22).
# Anything this large is clearly an epoch-day count, not a days-to-expiry value.
_EPOCH_DAY_THRESHOLD = 10_000


def _expiry_dates(expiration: pd.Series, today: date) -> list:
    """Expiration column -> dates (datetimes, date strings, Convex epoch days, or plain days-to-expiry)."""
    if pd.api.types.is_datetime64_any_dtype(expiration):
        return [None if pd.isna(x) else x.date() for x in pd.to_datetime(expiration, errors="coerce")]
    numeric = pd.to_numeric(expiration, errors="coerce")
    if numeric.notna().all():
        if float(numeric.median()) >= _EPOCH_DAY_THRESHOLD:
            return [x.date() for x in pd.to_datetime(numeric, unit="D", origin="unix")]
        return [today + timedelta(days=int(round(float(x)))) for x in numeric]
    return [None if pd.isna(x) else x.date() for x in pd.to_datetime(expiration, errors="coerce")]


def gex_flip(
    chain: pd.DataFrame,
    spot: float,
    *,
    risk_free_rate: float = 0.04,
    search_range: float = 0.10,
    asof: datetime | None = None,
) -> float | None:
    """Return the zero-gamma price nearest ``spot`` (house rules, 2026-12-13), or None.

    Was: Brent root between the +-``search_range`` ends with a date-only clock - it returned nothing when the curve
    crossed twice in range and could return a far crossing (old-vs-standard test 2026-12-13: missed 58 of 162 house
    flips, worst ~700 SPX pts). Now the house definitions: D1 clock (minutes to each contract's own settlement, from
    ``asof`` = now ET by default; AM for root SPX), forward S e^rT (no mids here), D6 flip_scan = the crossing nearest
    spot inside 3 expected moves, also kept inside +-``search_range``. Needs ``opt_kind, strike, iv, oi,
    expiration`` columns (``multiplier`` and ``root`` optional).
    """
    from trading_intel.greeks import defs as D

    needed = {"opt_kind", "strike", "iv", "oi", "expiration"}
    if chain is None or chain.empty or not needed.issubset(chain.columns):
        return None
    if not np.isfinite(spot) or spot <= 0:
        return None
    at = asof or eastern_now().replace(tzinfo=None)
    df = chain.copy()
    cp = df["opt_kind"].astype(str).str.upper().str[0]
    strike = pd.to_numeric(df["strike"], errors="coerce")
    sigma = pd.to_numeric(df["iv"], errors="coerce")
    oi = pd.to_numeric(df["oi"], errors="coerce")
    roots = df["root"].astype(str).str.upper() if "root" in df.columns else pd.Series("", index=df.index)
    exps = _expiry_dates(df["expiration"], at.date())
    T = np.array([D.years_to_settlement(e, at, "AM" if r == "SPX" else "PM") if e is not None else None
                  for e, r in zip(exps, roots)], dtype=object)
    T = np.array([np.nan if t is None else float(t) for t in T])
    mult = pd.to_numeric(df["multiplier"], errors="coerce").where(lambda m: m > 0) if "multiplier" in df.columns \
        else pd.Series(np.nan, index=df.index)
    valid = (cp.isin(["C", "P"]) & strike.notna() & (strike > 0) & sigma.notna() & (sigma > 0) & oi.notna()
             & np.isfinite(T)).to_numpy()
    if not valid.any():
        return None
    K, iv, w, t = strike.to_numpy(float)[valid], sigma.to_numpy(float)[valid], oi.to_numpy(float)[valid], T[valid]
    w = w * (mult.fillna(_DEFAULT_MULTIPLIER).to_numpy(float)[valid] / _DEFAULT_MULTIPLIER)
    F = spot * np.exp(risk_free_rate * t)
    book = D.Book.build(K, t, iv, list(cp.to_numpy()[valid]), w, F, np.full(len(K), risk_free_rate), spot,
                        _DEFAULT_MULTIPLIER)
    if len(book.K) == 0:
        return None
    near = np.abs(book.K / spot - 1.0) < 0.01
    atm = float(np.median(book.iv[near])) if near.any() else float(np.median(book.iv))
    em = min(spot * atm * np.sqrt(float(np.median(book.T))), search_range * spot / 3.0)
    ks = np.unique(book.K)
    step = float(np.median(np.diff(ks))) if len(ks) > 2 else spot * 0.001
    step = max(step, spot * 0.0002)
    res = D.flip_scan(book, step, em, "gamma")
    return float(res.official.price) if res.official else None

