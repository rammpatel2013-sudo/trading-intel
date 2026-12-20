"""Fixed-strike + 25-delta 30-day SPX surface from daily option closes (2026-12-19).

Same maths as the Lakha fixed-strike / skew test (research/lakha_fs_test_20261219, doc
claude/lakha-fixed-strike-skew-test-20261219.md), so the nightly bottom watch reads exactly what was tested:

    expiry_surface(rows, spot, expiry, day)  one expiry's smile for one day: forward from put-call parity on strikes
                                             within 3% of spot, Black-76 IVs (house market/clean_book) of
                                             out-of-the-money closes that traded,
                                             ATM IV at the forward, 25-delta put / call IV, 10-delta put IV
    cm30(surfs)                              30-day constant-maturity ATM / 25d put / 25d call (total-variance
                                             interpolation between the expiries around 30 days)
    fixed_strike_iv(surfs, strike)           30-day IV at one fixed strike (same interpolation)
    daily_cm(bars, spots)                    every day: {"cm": cm30 numbers, "surfs": the expiries used}

Pure: no DB, no vendor calls. Rows are dicts {cp: "C"/"P", strike, day, close, volume}.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

import numpy as np

from trading_intel.market.clean_book import b76, implied_vol

T30 = 30 / 365
MIN_PRICE = 0.3      # SPX points; cheaper closes are too noisy to invert
PARITY_BAND = 0.03   # strikes within 3% of spot set the forward
DTE_MIN, DTE_MAX = 5, 70


def _delta(f: float, k: np.ndarray, t: float, s: np.ndarray, call: np.ndarray) -> np.ndarray:
    """Forward delta from the house Black-76 price (market/clean_book.b76) by a central difference - no own d1
    (Single Definition rule, tests/greeks/test_defs_registry.py). Calls 0..1, puts -1..0."""
    h = f * 1e-4
    return (b76(f + h, k, s, t, call) - b76(f - h, k, s, t, call)) / (2 * h)


def _forward(rows: list[dict[str, Any]], spot: float, t: float) -> float:
    c = {r["strike"]: r["close"] for r in rows if r["cp"] == "C"}
    p = {r["strike"]: r["close"] for r in rows if r["cp"] == "P"}
    both = sorted(k for k in set(c) & set(p) if abs(k / spot - 1) < PARITY_BAND)
    if len(both) >= 3:
        k = np.array(both, float)
        y = np.array([c[x] - p[x] for x in both])
        a, disc = np.linalg.lstsq(np.vstack([np.ones_like(k), -k]).T, y, rcond=None)[0]
        if 0.9 < disc <= 1.01:
            fwd = a / disc
            if 0.985 < fwd / spot < 1.03:
                return float(fwd)
    return float(spot * np.exp(0.02 * t))


def _at_delta(dl: np.ndarray, s: np.ndarray, target: float) -> float | None:
    if len(dl) < 2 or not (dl.min() <= target <= dl.max()):
        return None
    o = np.argsort(dl)
    return float(np.interp(target, dl[o], s[o]))


def expiry_surface(rows: list[dict[str, Any]], spot: float, expiry: date, day: date) -> dict[str, Any] | None:
    """One expiry's smile on one day, or None when too few clean closes."""
    days = (expiry - day).days
    if days < DTE_MIN or days > DTE_MAX:
        return None
    t = (days - 0.3) / 365
    traded = [r for r in rows if (r.get("volume") or 0) > 0 and (r.get("close") or 0) > 0]
    fwd = _forward(traded, spot, t)
    otm = [r for r in traded if r["close"] >= MIN_PRICE and
           ((r["cp"] == "P" and r["strike"] < fwd) or (r["cp"] == "C" and r["strike"] >= fwd))]
    if len(otm) < 8:
        return None
    k = np.array([r["strike"] for r in otm], float)
    cp = np.array([r["cp"] for r in otm])
    s = implied_vol(fwd, k, np.array([r["close"] for r in otm], float), t, cp == "C")
    ok = np.isfinite(s) & (s > 0.02) & (s < 2.9)
    k, cp, s = k[ok], cp[ok], s[ok]
    if len(k) < 4:
        return None
    dl = _delta(fwd, k, t, s, cp == "C")
    x = np.log(k / fwd)
    o = np.argsort(x)
    x, s, dl, cp = x[o], s[o], dl[o], cp[o]
    if not (x.min() < 0 < x.max()):
        return None
    pm, cm = cp == "P", cp == "C"
    return {"expiry": expiry, "dte": days, "t": t, "fwd": fwd, "x": x, "s": s,
            "atm": float(np.interp(0, x, s)), "p25": _at_delta(dl[pm], s[pm], -0.25),
            "c25": _at_delta(dl[cm], s[cm], 0.25), "p10": _at_delta(dl[pm], s[pm], -0.10)}


def _brackets(surfs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lo = sorted((s for s in surfs if 7 <= s["dte"] <= 30), key=lambda s: s["dte"])[-1:]
    hi = sorted((s for s in surfs if 30 < s["dte"] <= 70), key=lambda s: s["dte"])[:1]
    if lo and hi:
        return [lo[0], hi[0]]
    near = sorted(surfs, key=lambda s: abs(s["dte"] - 30))[:1]
    return near if near and abs(near[0]["dte"] - 30) <= 15 else []


def _vinterp(a: tuple[float, float], b: tuple[float, float]) -> float | None:
    (t1, s1), (t2, s2) = a, b
    w = s1 * s1 * t1 + (s2 * s2 * t2 - s1 * s1 * t1) * (T30 - t1) / (t2 - t1)
    return float(np.sqrt(w / T30)) if w > 0 else None


def cm30(surfs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """30-day ATM / 25d put / 25d call / 10d put IV."""
    br = _brackets(surfs)
    if not br:
        return None
    out: dict[str, Any] = {"expiries": [b["expiry"].isoformat() for b in br]}
    for col in ("atm", "p25", "c25", "p10"):
        if len(br) == 1:
            out[col] = br[0][col]
        elif br[0][col] is None or br[1][col] is None:
            out[col] = None
        else:
            out[col] = _vinterp((br[0]["t"], br[0][col]), (br[1]["t"], br[1][col]))
    return out


def fixed_strike_iv(surfs: list[dict[str, Any]], strike: float) -> float | None:
    """30-day IV at one strike; None when the strike sits outside a used smile."""
    vals = []
    for b in _brackets(surfs):
        xx = float(np.log(strike / b["fwd"]))
        if not (b["x"].min() <= xx <= b["x"].max()):
            return None
        vals.append((b["t"], float(np.interp(xx, b["x"], b["s"]))))
    if not vals:
        return None
    return vals[0][1] if len(vals) == 1 else _vinterp(vals[0], vals[1])


def daily_cm(bars: dict[date, list[dict[str, Any]]], spots: dict[date, float]) -> dict[date, dict[str, Any]]:
    """bars: expiry -> rows (all days). spots: day -> SPX close. Returns day -> {"cm", "surfs"}."""
    by_day: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for expiry, rows in bars.items():
        per: dict[date, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            per[r["day"]].append(r)
        for d, rr in per.items():
            if d not in spots:
                continue
            s = expiry_surface(rr, spots[d], expiry, d)
            if s is not None:
                by_day[d].append(s)
    out: dict[date, dict[str, Any]] = {}
    for d, surfs in by_day.items():
        c = cm30(surfs)
        if c is not None:
            out[d] = {"cm": c, "surfs": surfs}
    return out
