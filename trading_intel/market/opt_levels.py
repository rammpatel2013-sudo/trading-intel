"""Index option levels for the live Auction tab (2026-12-10): dealer gamma by strike, call / put wall, gamma flip.

Mithil 12/10: "NDX option collect, allow spx equivalent es level mapping on off toggle" + "es spx nq ndx on one tab".

* SPX 0DTE comes straight from the cockpit's own minute file (live.json), so the tab shows the SAME numbers as the
  cockpit: ladder = gex + gexV per strike (OI + today's volume, the book Mithil reads gamma on), walls = biggest call /
  put gamma (cGEX / pGEX), flip = the cockpit's own profile (mcp/cockpit_live.summarize_live).
* SPX Week = live.json "week" rows (OI, the morning book's IV, every expiry up to 7 days) through ``book``.
* NDX (0DTE and Week) = optionsdata.ai contracts through ``book``: the vendor's per-contract gamma / IV, OI + today's
  volume, naive dealer sign (dealers long calls, short puts = the cockpit's basis).
Units: $bn of delta per 1% move, same as the cockpit. Display only (rule 4).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

YEAR_MIN = 525_600.0


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def bs_gamma(s: float, k: float, t: float, iv: float) -> float:
    """Black-Scholes gamma per 1 unit of spot (r = q = 0)."""
    if s <= 0 or k <= 0 or t <= 0 or iv <= 0:
        return 0.0
    sd = iv * math.sqrt(t)
    d1 = (math.log(s / k) + 0.5 * sd * sd) / sd
    return math.exp(-0.5 * d1 * d1) / (math.sqrt(2 * math.pi) * s * sd)


def _usd_1pct(g: float, pos: float, s: float) -> float:
    return g * pos * 100.0 * s * s * 0.01 / 1e9      # $bn of delta per 1% move


def flip_from_profile(prof: list[tuple[float, float]], spot: float) -> float | None:
    best = None
    for (s0, g0), (s1, g1) in zip(prof, prof[1:], strict=False):
        if g0 == 0 or g0 * g1 < 0:
            x = s0 if g0 == 0 else s0 + (s1 - s0) * (-g0) / (g1 - g0)
            if best is None or abs(x - spot) < abs(best - spot):
                best = x
    return round(best, 1) if best is not None else None


def book(cons: Iterable[Mapping], spot: float, *, band: float = 0.04, grid_step: float | None = None,
         use_vol: bool = True) -> dict:
    """cons: {k, right 'C'|'P', oi, vol, iv, t (years), gamma (optional, at spot)} -> ladder / walls / flip / net.

    Ladder and walls use the vendor gamma when given (else Black-Scholes at spot); the flip re-prices every contract
    on a price grid ±2.5% around spot with its own IV and time."""
    cons = [c for c in cons if _f(c.get("k")) and (c.get("right") in ("C", "P"))]
    by_k: dict[float, float] = {}
    call_k: dict[float, float] = {}
    put_k: dict[float, float] = {}
    live = []
    for c in cons:
        k = float(c["k"])
        pos = (_f(c.get("oi")) or 0.0) + ((_f(c.get("vol")) or 0.0) if use_vol else 0.0)
        iv, t = _f(c.get("iv")), _f(c.get("t"))
        if pos <= 0:
            continue
        g = _f(c.get("gamma"))
        if g is None:
            g = bs_gamma(spot, k, t or 0, iv or 0)
        usd = _usd_1pct(g, pos, spot)
        sign = 1.0 if c["right"] == "C" else -1.0
        by_k[k] = by_k.get(k, 0.0) + sign * usd
        (call_k if sign > 0 else put_k)[k] = (call_k if sign > 0 else put_k).get(k, 0.0) + usd
        if iv and t and iv > 0 and t > 0:
            live.append((k, sign * pos, iv, t))
    ks = sorted(by_k)
    if not ks:
        return {"spot": spot, "ladder": [], "call_wall": None, "put_wall": None, "flip": None, "net_bn": None}
    step = grid_step or (min((b - a) for a, b in zip(ks, ks[1:], strict=False) if b > a) if len(ks) > 1 else spot * 0.001)
    prof = []
    s, hi = math.floor(spot * 0.975 / step) * step, spot * 1.025
    while s <= hi:
        prof.append((s, sum(_usd_1pct(bs_gamma(s, k, t, iv), p, s) for k, p, iv, t in live)))
        s += step
    lo_b, hi_b = spot * (1 - band), spot * (1 + band)
    ladder = [[k, round(by_k[k], 6)] for k in ks if lo_b <= k <= hi_b]
    near = [k for k in ks if lo_b <= k <= hi_b] or ks
    cw = max(near, key=lambda k: call_k.get(k, 0.0)) if call_k else None
    pw = max(near, key=lambda k: put_k.get(k, 0.0)) if put_k else None
    g_now = min(prof, key=lambda p: abs(p[0] - spot))[1] if prof else None
    return {"spot": round(spot, 2), "ladder": ladder, "call_wall": cw, "put_wall": pw,
            "flip": flip_from_profile(prof, spot), "net_bn": round(g_now, 3) if g_now is not None else None}


# ── SPX from the cockpit's live.json ────────────────────────────────────────────────────────────────────────
def spx_from_live(live: Mapping, now: datetime) -> dict:
    """SPX 0DTE (the cockpit's own numbers) + Week book from live.json."""
    from trading_intel.mcp.cockpit_live import summarize_live

    d = live.get("SPX") or {}
    rows, spot = d.get("rows") or [], _f(d.get("spot"))
    if not rows or not spot:
        return {"found": False}
    s = summarize_live(live, "SPX", now)
    g = s.get("gamma") or {}
    band = (spot * 0.96, spot * 1.04)
    ladder = [[_f(r.get("k")), round((_f(r.get("gex")) or 0) + (_f(r.get("gexV")) or 0), 4)] for r in rows
              if _f(r.get("k")) and band[0] <= _f(r.get("k")) <= band[1]]
    out = {"found": True, "asof": str(live.get("ts") or "")[:19], "spot": spot,
           "zero": {"spot": spot, "ladder": sorted(ladder), "call_wall": g.get("call_wall"),
                    "put_wall": g.get("put_wall"), "flip": g.get("flip"), "net_bn": g.get("at_spot_bn_per_1pct"),
                    "book": "0DTE, OI + today's volume (cockpit)"}}
    wk = ((live.get("week") or {}).get("SPX") or {}).get("rows") or []
    cons = []
    for r in wk:
        try:
            t = (datetime.fromisoformat(str(r.get("exp_t"))[:19]) - now).total_seconds() / (365 * 86400)
        except ValueError:
            continue
        if t <= 0:
            continue
        for side, right in (("c", "C"), ("p", "P")):
            cons.append({"k": r.get("k"), "right": right, "oi": r.get(side + "OI"), "iv": r.get(side + "IV"), "t": t})
    if cons:
        w = book(cons, spot, use_vol=False, grid_step=_f(d.get("step")) or 5.0)
        w["book"] = "expiries to 7 days, OI (morning book)"
        out["week"] = w
    return out


# ── NDX from optionsdata.ai contracts ────────────────────────────────────────────────────────────────────────
def ndx_cons(contracts: Iterable[Mapping]) -> list[dict]:
    """optionsdata.ai ``clients.optionsdata.contracts()`` values -> ``book`` input."""
    out = []
    for c in contracts:
        tau = _f(c.get("tau_min"))
        out.append({"k": c.get("strike"), "right": c.get("right"), "oi": c.get("oi"), "vol": c.get("volume"),
                    "iv": c.get("iv"), "gamma": c.get("gamma"), "t": (tau / YEAR_MIN) if tau and tau > 0 else None,
                    "exp": c.get("expiration")})
    return out


def front_forward(contracts: Iterable[Mapping]) -> float | None:
    """Median parity forward of the nearest expiry = the index level the options price off."""
    cs = [c for c in contracts if _f(c.get("fwd"))]
    if not cs:
        return None
    first = min(str(c.get("expiration")) for c in cs)
    f = sorted(_f(c["fwd"]) for c in cs if str(c.get("expiration")) == first)
    return f[len(f) // 2]


def newest_quote_age(contracts: Iterable[Mapping], now_epoch: float) -> float | None:
    ts = [_f(c.get("quote_ns")) for c in contracts]
    ts = [t for t in ts if t]
    return round(now_epoch - max(ts) / 1e9, 1) if ts else None
