"""Index option levels for the live Auction tab (2026-12-10): dealer gamma by strike, call / put wall, gamma flip.

Mithil 12/10: "NDX option collect, allow spx equivalent es level mapping on off toggle" + "es spx nq ndx on one tab".

* SPX 0DTE comes straight from the cockpit's own minute file (live.json), so the tab shows the SAME numbers as the
  cockpit: ladder = gex + gexV per strike (OI + today's volume, the book Mithil reads gamma on), walls = biggest call
  gamma at / above spot and biggest put gamma at / below spot (greeks/wall_def rule 3, 2026-12-17), flip = the
  cockpit's own profile (mcp/cockpit_live.summarize_live).
* 2026-12-21 (Mithil): Week books are open interest only; today's volume moves the nearest-expiry (0DTE) book alone.
* SPX Week = live.json "week" rows (OI, the morning book's IV, every expiry up to 7 days) through ``book``.
* NDX (0DTE and Week) = optionsdata.ai contracts through ``book``: the vendor's per-contract gamma / IV, OI + today's
  volume, naive dealer sign (dealers long calls, short puts = the cockpit's basis).
Units: $bn of delta per 1% move, same as the cockpit. Display only (rule 4).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from datetime import time as dtime
from typing import Any

from trading_intel.greeks.wall_def import Raw, walls_from_rows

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
    live = []
    raw: list[Raw] = []      # 2026-12-17: the walls go through THE definition (greeks/wall_def.walls_from_rows, D7)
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
        oi_n = _f(c.get("oi")) or 0.0
        raw.append(Raw(c.get("exp"), k, c["right"], g * oi_n, oi_n,
                       ((_f(c.get("vol")) or 0.0) if use_vol else 0.0), g))
        if iv and t and iv > 0 and t > 0:
            live.append((k, sign * pos, iv, t))
    ks = sorted(by_k)
    if not ks:
        return {"spot": spot, "ladder": [], "call_wall": None, "put_wall": None, "magnet": None, "flip": None,
                "net_bn": None}
    step = grid_step or (min((b - a) for a, b in zip(ks, ks[1:], strict=False) if b > a) if len(ks) > 1 else spot * 0.001)
    prof = []
    s, hi = math.floor(spot * 0.975 / step) * step, spot * 1.025
    while s <= hi:
        prof.append((s, sum(_usd_1pct(bs_gamma(s, k, t, iv), p, s) for k, p, iv, t in live)))
        s += step
    lo_b, hi_b = spot * (1 - band), spot * (1 + band)
    ladder = [[k, round(by_k[k], 6)] for k in ks if lo_b <= k <= hi_b]
    near = [k for k in ks if lo_b <= k <= hi_b] or ks
    # 2026-12-17: walls follow THE definition (greeks/wall_def D7): weight = gamma x (OI + today's volume when
    # ``use_vol``), call wall at / above spot, put wall at / below; the biggest pile either side = magnet (was: biggest
    # pile anywhere, so a "put wall" could sit above price). Strikes inside the ladder band only.
    near_set = set(near)
    wl = walls_from_rows([r for r in raw if float(r.strike) in near_set], spot=spot, basis="oiv" if use_vol else "oi")
    g_now = min(prof, key=lambda p: abs(p[0] - spot))[1] if prof else None
    return {"spot": round(spot, 2), "ladder": ladder, "call_wall": wl.get("call_wall"), "put_wall": wl.get("put_wall"),
            "magnet": (wl.get("magnet") or {}).get("strike"),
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
                    "put_wall": g.get("put_wall"), "magnet": g.get("magnet"), "flip": g.get("flip"), "net_bn": g.get("at_spot_bn_per_1pct"),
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
        w["book"] = "expiries to 7 days, OI only (morning book - fallback when the minute chain bank is empty)"
        out["week"] = w
    return out


# ── SPX Week from the banked minute chain (greeks_chain, source convex_min) ─────────────────────────────────────
WEEK_DAYS = 7


def _expiry_t(exp: date, root: str, now: datetime) -> float:
    """Years to expiry: SPX (AM-settled monthly) settles 09:30, SPXW 16:00."""
    end = datetime.combine(exp, dtime(9, 30) if (root or "").upper() == "SPX" else dtime(16, 0))
    return max(0.0, (end - now).total_seconds()) / (365 * 86400)


def spx_week_from_db(session: Any, spot: float, now: datetime, *, step: float = 5.0) -> dict | None:
    """2026-12-17 (Mithil: walls = OI + today's volume for the DTE window selected): the Week book (expiries to 7 days)
    from the minute chain bank - every expiry at the newest whole pull (every 30 min), today's expiry at the newest
    minute (+-20 strikes). Open interest only since 2026-12-21, through ``book`` / THE wall definition. None when nothing is banked."""
    from sqlalchemy import and_, func, select

    from trading_intel.memory.models import GreeksChain as G

    day0 = datetime.combine(now.date(), dtime(0, 0))
    last_day = now.date() + timedelta(days=WEEK_DAYS)
    base = and_(G.symbol == "SPX", G.source == "convex_min", G.ts >= day0, G.ts <= now)
    t_whole = session.execute(select(func.max(G.ts)).where(base, G.expiry > now.date())).scalar()
    t_min = session.execute(select(func.max(G.ts)).where(base, G.expiry == now.date())).scalar()
    if t_whole is None and t_min is None:
        return None
    got: dict[tuple, Any] = {}
    if t_whole is not None:
        for r in session.execute(select(G).where(base, G.ts == t_whole, G.expiry <= last_day)).scalars():
            got[(r.root, r.expiry, r.strike, r.cp)] = r
    if t_min is not None and (t_whole is None or t_min > t_whole):
        for r in session.execute(select(G).where(base, G.ts == t_min, G.expiry == now.date())).scalars():
            got[(r.root, r.expiry, r.strike, r.cp)] = r          # today's expiry: the fresher minute wins
    cons = [{"k": r.strike, "right": r.cp, "oi": r.oi, "vol": r.volume, "iv": r.iv, "gamma": r.gamma,
             "t": _expiry_t(r.expiry, r.root, now), "exp": r.expiry} for r in got.values()]
    cons = [c for c in cons if c["t"] > 0]
    if not cons:
        return None
    w = book(cons, spot, grid_step=step, use_vol=False)      # 2026-12-21: OI only (Mithil)
    w["book"] = "expiries to 7 days, open interest only (minute chain bank)"
    w["asof"] = max(t for t in (t_whole, t_min) if t is not None).isoformat()[:16]
    w["asof_whole"] = t_whole.isoformat()[:16] if t_whole else None
    return w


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
