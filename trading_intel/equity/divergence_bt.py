"""Backtest of the weekly RSI + MACD divergence scan (2026-12-14, cockpit clean-up Part C, Mithil: Divergence "fine",
plus a backtest and a Mag7 option).

Walk-forward, no look-ahead: for every stock and every week t, run the SAME rule (equity/divergence.find) on weekly bars
up to t only. A setup is counted once, at the first week it shows (side + swing week), and again at the first week its
trigger confirms (weekly close through the swing-week high / low). Forward returns from that week's close: 4, 8 and 13
weeks. Baseline = every stock-week of the same universe and span (so the edge is "vs any week", not vs zero).
Bear setups are scored as a short (sign flipped).

Caveats printed with the result: the universe is TODAY's liquid $5-50 list (survivorship: names that died are missing),
weekly closes only (no fills, no costs), overlapping signals in a market-wide selloff count many times.
Descriptor only; the scan stays a setup list unless the record says otherwise.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

from trading_intel.equity import divergence as dv

HORIZONS = (4, 8, 13)
MAG7 = ("AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA")


def _fwd(wc: np.ndarray, t: int, h: int) -> float | None:
    if t + h >= len(wc) or not (wc[t] > 0):
        return None
    return 100.0 * (wc[t + h] / wc[t] - 1.0)


def walk(wk: list[date], wh: np.ndarray, wl: np.ndarray, wc: np.ndarray) -> list[dict[str, Any]]:
    """Signals of one stock: [{week, side, grade, kind: 'seen'|'confirmed', fwd: {4: %, 8: %, 13: %}}]."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    conf: set[tuple[str, int]] = set()
    for t in range(dv.MIN_WEEKS, len(wc)):
        for hit in dv.find(wh[: t + 1], wl[: t + 1], wc[: t + 1]):
            key = (hit["side"], hit["i2"])
            sgn = 1.0 if hit["side"] == "bull" else -1.0
            for kind, store, ok in (("seen", seen, True), ("confirmed", conf, hit["status"] == "confirmed")):
                if not ok or key in store:
                    continue
                store.add(key)
                f = {h: _fwd(wc, t, h) for h in HORIZONS}
                out.append({"week": wk[t].isoformat(), "side": hit["side"], "grade": hit["grade"], "kind": kind,
                            "fwd": {h: (None if v is None else sgn * v) for h, v in f.items()}})
    return out


def _stat(vals: list[float]) -> dict[str, Any]:
    v = [x for x in vals if x is not None]
    if not v:
        return {"n": 0}
    a = np.array(v)
    return {"n": len(v), "avg": round(float(a.mean()), 2), "median": round(float(np.median(a)), 2),
            "win": round(100.0 * float((a > 0).mean()), 1), "worst": round(float(a.min()), 1)}


def summarize(signals: list[dict], base: dict[int, list[float]]) -> dict[str, Any]:
    out: dict[str, Any] = {"baseline": {h: _stat(base.get(h, [])) for h in HORIZONS}, "groups": {}}
    for side in ("bull", "bear"):
        for kind in ("seen", "confirmed"):
            for grade in ("A", "B", "any"):
                rows = [s for s in signals if s["side"] == side and s["kind"] == kind and (grade == "any" or s["grade"] == grade)]
                out["groups"][f"{side}|{kind}|{grade}"] = {h: _stat([r["fwd"][h] for r in rows]) for h in HORIZONS}
    return out


def backtest(bars: dict[str, tuple[list[date], np.ndarray, np.ndarray, np.ndarray]], syms: list[str]) -> dict[str, Any]:
    signals: list[dict] = []
    base: dict[int, list[float]] = {h: [] for h in HORIZONS}
    for s in syms:
        b = bars.get(s)
        if not b:
            continue
        wk, wh, wl, wc = dv.weekly(*b)
        if len(wc) < dv.MIN_WEEKS + 5:
            continue
        for t in range(dv.MIN_WEEKS, len(wc)):
            for h in HORIZONS:
                f = _fwd(wc, t, h)
                if f is not None:
                    base[h].append(f)
        for x in walk(wk, wh, wl, wc):
            x["sym"] = s
            signals.append(x)
    res = summarize(signals, base)
    res["names"] = len([s for s in syms if s in bars])
    res["recent"] = sorted(signals, key=lambda r: r["week"])[-40:]
    return res
