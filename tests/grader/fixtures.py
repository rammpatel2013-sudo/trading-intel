"""Synthetic market for grader tests (no database, no vendor): a drifting price, a skewed smile, walls."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from trading_intel.grader.inputs import MarketInputs
from trading_intel.greeks.black_scholes import bs_call_price, bs_put_price


def bars(n: int, start: datetime, freq: str, s0: float, vol: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = s0 * np.exp(np.cumsum(rng.normal(0, vol, n)))
    o = np.r_[s0, c[:-1]]
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    idx = pd.date_range(start, periods=n, freq=freq)
    return pd.DataFrame({"o": o, "h": h, "l": lo, "c": c, "v": rng.uniform(1e6, 3e6, n)}, index=idx)


def market(spot: float = 350.0, days: int = 37) -> MarketInputs:
    asof = datetime(2026, 12, 2, 11, 0)
    daily = bars(300, datetime(2025, 9, 1), "B", 300.0, 0.012, 1)
    daily[["o", "h", "l", "c"]] *= spot / daily["c"].iloc[-1]
    h4 = bars(120, datetime(2026, 9, 1, 9, 30), "4h", spot, 0.006, 2)
    h4[["o", "h", "l", "c"]] *= spot / h4["c"].iloc[-1]
    h1 = bars(300, datetime(2026, 10, 1, 9, 30), "h", spot, 0.004, 3)
    h1[["o", "h", "l", "c"]] *= spot / h1["c"].iloc[-1]
    t = days / 365
    rows = []
    for k in np.arange(spot * 0.8 // 5 * 5, spot * 1.2, 5.0):
        x = np.log(k / spot)
        iv = 0.22 - 0.35 * x + 1.2 * x * x
        for cp, fn in (("C", bs_call_price), ("P", bs_put_price)):
            px = float(fn(spot, np.array([k]), np.array([iv]), np.array([t]), 0.037)[0])
            rows.append({"strike": float(k), "cp": cp, "iv": iv, "px": round(px, 2), "px_src": "last", "oi": 150.0})
    exp = asof.date() + timedelta(days=days)
    return MarketInputs(
        symbol="TEST", asof=asof, spot=spot, expiry=exp, cal_days=float(days), sessions=25,
        chain=pd.DataFrame(rows), expiries=[exp], daily=daily, h4=h4, h1=h1,
        call_wall=round(spot * 1.025 / 5) * 5, put_wall=round(spot * 0.97 / 5) * 5, gamma_flip=spot * 0.985,
        gamma_grid=list(np.linspace(spot * 0.92, spot * 1.08, 41)),
        gamma_vals=list(np.tanh(np.linspace(-2, 2, 41))), net_gex=-500.0, net_gex_pct=0.05,
        rr25=0.04, rr25_pct=0.73, earnings=None, sources={"chain": "synthetic"},
    )
