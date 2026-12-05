"""Synthetic bars and chains for the auction tests (2026-12-05). Deterministic (seeded)."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

import numpy as np


def bars(start: date, days: int, base: float = 7400.0, seed: int = 1, drift: float = 0.0) -> list[dict]:
    """15-minute 24-hour bars Sunday 18:00 -> Friday 17:00, heavy volume in the cash session."""
    rng = np.random.default_rng(seed)
    out, px = [], base
    t = datetime.combine(start, time(0, 0))
    end = t + timedelta(days=days)
    while t < end:
        wd, tt = t.weekday(), t.time()
        trading = (wd < 4 and not (time(17) <= tt < time(18))) or (wd == 4 and tt < time(17)) or (
            wd == 6 and tt >= time(18))
        if trading:
            rth = time(9, 30) <= tt < time(16)
            step = rng.normal(drift, 6.0 if rth else 2.5)
            o = px
            c = round((px + step) * 4) / 4
            h = max(o, c) + abs(rng.normal(0, 2.0))
            lo = min(o, c) - abs(rng.normal(0, 2.0))
            v = float(rng.integers(40_000, 90_000) if rth else rng.integers(2_000, 9_000))
            out.append({"ts": t, "open": o, "high": round(h * 4) / 4, "low": round(lo * 4) / 4, "close": c, "volume": v})
            px = c
        t += timedelta(minutes=15)
    return out


def _bs(s: float, k: float, t: float, iv: float, cp: str) -> tuple[float, float, float]:
    sd = iv * math.sqrt(t)
    d1 = (math.log(s / k) + 0.5 * iv * iv * t) / sd
    d2 = d1 - sd
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    pdf = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    gamma = pdf / (s * sd)
    if cp == "C":
        return s * n(d1) - k * n(d2), n(d1), gamma
    return k * n(-d2) - s * n(-d1), n(d1) - 1, gamma


def chain(asof: date, spot: float = 7406.0, seed: int = 2) -> list[dict]:
    rng = np.random.default_rng(seed)
    exps, d = [], asof
    while len(exps) < 14:
        d += timedelta(days=1)
        if d.weekday() < 5:
            exps.append(d)
    rows = []
    for e in exps:
        t = max((e - asof).days, 0.5) / 365
        for k in range(int(spot * 0.9) // 5 * 5, int(spot * 1.1), 5):
            for cp in ("C", "P"):
                m = math.log(k / spot)
                iv = 0.15 - 0.25 * m + 0.6 * m * m
                px, delta, g = _bs(spot, k, t, iv, cp)
                far = abs(k - spot) / spot
                oi = int(rng.integers(0, 3000) * math.exp(-far * 25) * (1.6 if (cp == "P") == (k < spot) else 1))
                rows.append({"expiry": e, "strike": float(k), "cp": cp, "oi": oi, "volume": int(oi * 0.2),
                             "gamma": g, "iv": iv, "delta": delta, "px_close": round(px, 2), "spot": spot})
    return rows
