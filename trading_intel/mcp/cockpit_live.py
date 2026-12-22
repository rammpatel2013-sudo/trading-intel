"""Live cockpit read for Claude (2026-11-13).

The cockpit's live numbers are files on the NAS (written every minute by the cvxmap
containers, served by serve_cvx.py on :8899) - they never go into the database, and
the old DB jobs behind get_live_gex / get_intraday_flow / get_delta_flow are switched
off. These tools read the SAME files the cockpit reads, so Claude sees what Mithil sees:

* ``get_cockpit_live``    - live.json: price, 0DTE expected move, dealer gamma (sign at
  spot, flip, walls), today's 0DTE flow (calls/puts bought vs sold), live 0DTE skew, term.
* ``get_cockpit_surface`` - surface_live_SPX.json: gamma by expiry + ATM IV by expiry +
  the measured spot-vol beta.

Read-only HTTP GETs on the LAN (or the Tailscale address); no vendor call, no DB, no
load on the NAS beyond serving a file. Descriptive, never a signal (rule 4).
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import httpx
import numpy as np

from trading_intel.config import Settings
from trading_intel.greeks.wall_def import Raw, walls_from_rows
from trading_intel.timeutils import eastern_now

_TIMEOUT = 6.0


# ============================================================ fetch
def fetch_json(settings: Settings, name: str) -> tuple[dict | None, str | None]:
    """GET <cockpit>/<name>; the LAN address first, then the Tailscale one."""
    errs = []
    for base in (getattr(settings, "COCKPIT_URL", ""), getattr(settings, "COCKPIT_URL_ALT", "")):
        if not base:
            continue
        url = base.rstrip("/") + "/" + name
        try:
            r = httpx.get(url, timeout=_TIMEOUT, params={"_": int(eastern_now().timestamp())})
            r.raise_for_status()
            return r.json(), None
        except Exception as exc:  # noqa: BLE001 - try the next address, report both
            errs.append(f"{base}: {type(exc).__name__}")
    return None, "; ".join(errs) or "no cockpit address set"


# ============================================================ maths
def _gamma(s: float, k: float, t: float, iv: float) -> float:
    """Black-Scholes gamma per 1 unit of spot (r = q = 0, fine for a 0DTE profile)."""
    if s <= 0 or k <= 0 or t <= 0 or iv <= 0:
        return 0.0
    sd = iv * math.sqrt(t)
    d1 = (math.log(s / k) + 0.5 * sd * sd) / sd
    return math.exp(-0.5 * d1 * d1) / (math.sqrt(2 * math.pi) * s * sd)


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def gamma_profile(rows: list[dict], spot: float, t: float, iv0: float, step: float) -> list[tuple[float, float]]:
    """Naive dealer gamma ($bn of delta per 1% move) on a price grid: dealers long calls, short puts
    (the cockpit's OI basis), each strike at its own IV (ATM IV where missing)."""
    out = []
    lo, hi = spot * 0.975, spot * 1.025
    s = math.floor(lo / step) * step
    while s <= hi:
        g = 0.0
        for r in rows:
            k = _num(r.get("k"))
            if not k:
                continue
            civ = _num(r.get("cIV")) or iv0
            piv = _num(r.get("pIV")) or iv0
            g += (_num(r.get("cOI")) or 0) * _gamma(s, k, t, civ) - (_num(r.get("pOI")) or 0) * _gamma(s, k, t, piv)
        out.append((s, g * 100.0 * s * s * 0.01 / 1e9))
        s += step
    return out


def _flip(profile: list[tuple[float, float]], spot: float) -> float | None:
    best = None
    for (s0, g0), (s1, g1) in zip(profile, profile[1:]):
        if g0 == 0 or g0 * g1 < 0:
            x = s0 if g0 == 0 else s0 + (s1 - s0) * (-g0) / (g1 - g0)
            if best is None or abs(x - spot) < abs(best - spot):
                best = x
    return round(best, 1) if best is not None else None


def _leg_mid(bid: Any, ask: Any) -> float | None:
    """Mid of a usable two-sided quote, else None (same width limit as market.clean_book)."""
    b, a = _num(bid), _num(ask)
    if b is None or a is None or b <= 0 or a <= b or (a - b) > max(1.0, 0.25 * (a + b)):
        return None
    return 0.5 * (a + b)


def live_mids(rows: list[dict]) -> dict[tuple[float, str], float]:
    """{(strike, "C" / "P"): mid} from the live rows' own quotes."""
    out: dict[tuple[float, str], float] = {}
    for r in rows:
        k = _num(r.get("k"))
        if k is None:
            continue
        for cp, bk, ak in (("C", "cB", "cA"), ("P", "pB", "pA")):
            m = _leg_mid(r.get(bk), r.get(ak))
            if m is not None:
                out[(k, cp)] = m
    return out


def live_skew(d: dict) -> dict[str, Any]:
    """0DTE skew from out-of-the-money quotes only (2026-12-21).

    The old read took the strike whose VENDOR delta was closest to the target, on either side of price. Late in the
    day the real 25-delta point falls between two listed strikes, so one in-the-money leg with a bad delta won and
    its IV (65% for SPX, 95% for SPY) was shown as skew. Now: our own delta from each quote's own IV, OTM side only,
    IV read between the two strikes around the target. No strikes around the target -> None, never a guess."""
    from trading_intel.market import clean_book as cb

    rows = d.get("rows") or []
    iv0 = _num(d.get("iv")) or 0.0
    t = _num(d.get("T_iv"))
    out: dict[str, Any] = {"atm_iv": round(iv0, 4) or None, "put25_iv": None, "call25_iv": None, "put10_iv": None,
                           "rr25_pts": None, "put10_over_atm_pts": None,
                           "rule": "out-of-the-money quotes only, our own delta, IV read between the two strikes around it"}
    mids = live_mids(rows)
    f, _ = cb.parity_forward(mids)
    f = f or _num(d.get("forward")) or _num(d.get("spot"))
    if not t or not f:
        out["reason"] = "no time to expiry or forward in the live file"
        return out

    def side(cp: str) -> list[tuple[float, float]]:
        ks = sorted(k for (k, c) in mids if c == cp and (k > f if cp == "C" else k < f))
        if not ks:
            return []
        k = np.array(ks)
        iv = cb.implied_vol(f, k, np.array([mids[(x, cp)] for x in ks]), t, np.full(len(ks), cp == "C"))
        pts = [(math.log(f / x), v) for x, v in zip(ks, iv, strict=True) if math.isfinite(v)]
        dl = []
        for m, v in pts:
            sd = v * math.sqrt(t)
            nd1 = 0.5 * (1.0 + math.erf((m / sd + 0.5 * sd) / math.sqrt(2.0)))
            dl.append((nd1 if cp == "C" else 1.0 - nd1, float(v)))
        return sorted(dl)

    def at(pts: list[tuple[float, float]], target: float) -> float | None:
        lo = [p for p in pts if p[0] <= target]
        hi = [p for p in pts if p[0] > target]
        if not lo or not hi:
            return None
        (d0, v0), (d1, v1) = lo[-1], hi[0]
        return round(v0 + (v1 - v0) * (target - d0) / (d1 - d0), 4)

    # the at-the-money point (delta ~0.5 at the forward) closes the gap between price and the first OTM strike
    puts, calls = side("P"), side("C")
    if iv0:
        puts, calls = sorted([*puts, (0.5, iv0)]), sorted([*calls, (0.5, iv0)])
    p25, c25, p10 = at(puts, 0.25), at(calls, 0.25), at(puts, 0.10)
    out.update({"put25_iv": p25, "call25_iv": c25, "put10_iv": p10,
                "rr25_pts": round((p25 - c25) * 100, 2) if p25 and c25 else None,
                "put10_over_atm_pts": round((p10 - iv0) * 100, 2) if p10 and iv0 else None})
    if None in (p25, c25, p10):
        out["reason"] = "too few good out-of-the-money quotes around the missing delta"
    return out


def _sum(rows: list[dict], key: str) -> float | None:
    vals = [_num(r.get(key)) for r in rows]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


def _wall_raw(rows: list[dict], exp: Any) -> list[Raw]:
    """0DTE rows -> wall_def input. cGEX / pGEX are gamma x OI (same per-contract gamma for the call and put at a
    strike); a strike with no OI takes its gamma from gexV / (cV - pV), the volume-based exposure."""
    out: list[Raw] = []
    for r in rows:
        k = _num(r.get("k"))
        if k is None:
            continue
        coi, poi = _num(r.get("cOI")) or 0.0, _num(r.get("pOI")) or 0.0
        cv, pv = _num(r.get("cV")) or 0.0, _num(r.get("pV")) or 0.0
        cg, pg = _num(r.get("cGEX")) or 0.0, _num(r.get("pGEX")) or 0.0
        gv = _num(r.get("gexV")) or 0.0
        g1 = cg / coi if coi > 0 else pg / poi if poi > 0 else (gv / (cv - pv) if cv != pv else 0.0)
        out += [Raw(exp, k, "C", cg, coi, cv, g1), Raw(exp, k, "P", pg, poi, pv, g1)]
    return out


def summarize_live(live: dict, symbol: str = "SPX", now: datetime | None = None) -> dict[str, Any]:
    sym = symbol.upper()
    d = live.get(sym) or {}
    rows = d.get("rows") or []
    spot = _num(d.get("spot"))
    if not rows or not spot:
        return {"symbol": sym, "found": False, "ts": live.get("ts"), "reason": "no rows for this symbol in live.json"}
    ts = str(live.get("ts") or "")
    age = None
    if now is not None and ts:
        try:
            age = round((now - datetime.fromisoformat(ts[:19])).total_seconds() / 60.0, 1)
        except ValueError:
            age = None
    iv0 = _num(d.get("iv")) or 0.0
    t = _num(d.get("T_greeks")) or 1.0 / 365.0
    step = _num(d.get("step")) or 5.0
    prof = gamma_profile(rows, spot, t, iv0, step)
    g_now = min(prof, key=lambda p: abs(p[0] - spot))[1] if prof else None
    flip = _flip(prof, spot)
    # 2026-12-17 (Mithil: "put wall above the price is not possible" + "live volume for 0DTE and live call wall put
    # wall calculation"): walls go through THE definition (greeks/wall_def D7) - weight = gamma x (OI + today's
    # volume), call wall at / above spot, put wall at / below. The biggest pile on either side is the magnet.
    # 2026-12-21: this is the 0DTE book, the one place volume counts; the OI wall (steady all day) and the wall of
    # today's volume alone are shown beside it.
    wraw = _wall_raw(rows, d.get("exp"))
    wl = walls_from_rows(wraw, spot=spot, basis="oiv")
    side = {}
    for nm, bs in (("oi_walls", "oi"), ("volume_walls", "vol")):
        w1 = walls_from_rows(wraw, spot=spot, basis=bs)
        side[nm] = {"call_wall": w1.get("call_wall"), "put_wall": w1.get("put_wall"),
                    "magnet": (w1.get("magnet") or {}).get("strike")}
    straddle = _num(d.get("straddle"))

    # today's 0DTE flow - measured buy / sell where the vendor sent it
    def prem(vkey: str, mkey: str) -> float:
        return sum((_num(r.get(vkey)) or 0) * (_num(r.get(mkey)) or 0) * 100 for r in rows) / 1e6

    cb, cs, pb, ps = (_sum(rows, k) for k in ("cVb", "cVs", "pVb", "pVs"))
    flow: dict[str, Any] = {"calls_traded": _sum(rows, "cV"), "puts_traded": _sum(rows, "pV"),
                            "call_premium_musd": round(_sum(rows, "cPrem") or 0, 1),
                            "put_premium_musd": round(_sum(rows, "pPrem") or 0, 1)}
    if None not in (cb, cs, pb, ps):
        bull = prem("cVb", "cM") + prem("pVs", "pM")
        bear = prem("pVb", "pM") + prem("cVs", "cM")
        flow.update({"calls_bought": cb, "calls_sold": cs, "puts_bought": pb, "puts_sold": ps,
                     "bullish_premium_musd": round(bull, 1), "bearish_premium_musd": round(bear, 1),
                     "lean": "bullish" if bull > 1.15 * bear else "bearish" if bear > 1.15 * bull else "balanced",
                     "lean_rule": "bullish = calls bought + puts sold; bearish = puts bought + calls sold (premium, $M)"})
    top = sorted(rows, key=lambda r: (_num(r.get("cPrem")) or 0) + (_num(r.get("pPrem")) or 0), reverse=True)[:5]
    flow["top_strikes"] = [{"k": _num(r.get("k")), "call_prem_musd": round(_num(r.get("cPrem")) or 0, 2),
                            "put_prem_musd": round(_num(r.get("pPrem")) or 0, 2)} for r in top]

    skew = live_skew(d)

    ser = d.get("ser") or []
    trend = None
    if len(ser) >= 2:
        a, b = ser[0], ser[-1]
        trend = {"from": a[0], "to": b[0], "net_gex_then": round(a[1], 3), "net_gex_now": round(b[1], 3),
                 "net_dex_then": round(a[2], 3), "net_dex_now": round(b[2], 3)}
    tl = d.get("tl") or []
    path = [x[1] for x in tl if isinstance(x, list) and len(x) > 1 and _num(x[1])]
    vix = live.get("VIX") or {}
    return {
        "symbol": sym, "found": True, "ts": ts, "age_min": age, "spot": spot, "open": _num(d.get("open")),
        "pct_from_open": round((_num(d.get("pct")) or 0) * 100, 2), "mins_to_close": _num(d.get("mins_to_close")),
        "recent_high": max(path) if path else None, "recent_low": min(path) if path else None,
        "recent_window": f"{tl[0][0]}-{tl[-1][0]}" if tl else None,
        "expected_move": {"straddle": straddle, "lower": spot - straddle if straddle else None,
                          "upper": spot + straddle if straddle else None, "expiry": d.get("exp")},
        "gamma": {"book": "0DTE, strikes within +-20 steps; naive sign (dealers long calls, short puts) = cockpit OI basis",
                  "at_spot_bn_per_1pct": round(g_now, 3) if g_now is not None else None,
                  "regime": None if g_now is None else ("long gamma - moves get damped" if g_now > 0 else "short gamma - moves can run"),
                  "flip": flip, "call_wall": wl.get("call_wall"), "put_wall": wl.get("put_wall"),
                  "magnet": (wl.get("magnet") or {}).get("strike"),
                  **side,
                  "wall_rule": "call_wall / put_wall = 0DTE OI + today's live volume (moves in the day); oi_walls = open "
                               "interest only (steady); volume_walls = today's volume only; call wall at / above price, put wall at / below (greeks/wall_def D7); "
                               "magnet = biggest pile",
                  "net_gex_bn": round(sum(_num(r.get("gex")) or 0 for r in rows), 3),
                  "net_dex_bn": round(sum(_num(r.get("dex")) or 0 for r in rows), 3)},
        "gamma_trend": trend,
        "flow_0dte": flow,
        "skew_0dte": skew,
        "term": [{"dte": x.get("dte"), "atm_iv": _num(x.get("iv")), "move_pct": round((_num(x.get("move")) or 0) * 100, 2)}
                 for x in (d.get("term") or [])[:6]],
        "vix": _num(vix.get("spot")),
        "data_fixes": {"volume_filled": d.get("vol_fix"), "volume_source_pct": d.get("vol_src"), "delta": d.get("delta_src") or "vendor"},
        "note": "Live cockpit numbers (same files the cockpit reads). Descriptive, not a signal.",
    }


def summarize_surface(sf: dict) -> dict[str, Any]:
    ks = sf.get("k") or []
    ex = sf.get("ex") or []
    spot = _num(sf.get("x"))
    g = ((sf.get("g") or {}).get("oi")) or []
    va = ((sf.get("va") or {}).get("oi")) or []
    if not ks or not ex:
        return {"found": False, "reason": "surface file has no strikes / expiries"}
    near = [i for i, k in enumerate(ks) if spot and abs(float(k) - spot) <= 0.01 * spot]
    rows = []
    for j, e in enumerate(ex[:10]):
        gj = g[j] if j < len(g) else []
        vj = va[j] if j < len(va) else []
        tot = sum(v or 0 for v in gj)
        rows.append({"expiry": e.get("e"), "dte": e.get("dte"), "fam": e.get("fam"), "atm_iv": _num(e.get("iv")),
                     "gamma_total_bn": round(tot, 3),
                     "gamma_near_spot_bn": round(sum((gj[i] or 0) for i in near if i < len(gj)), 3),
                     "vanna_total_bn": round(sum(v or 0 for v in vj), 3)})
    big = max(rows, key=lambda r: abs(r["gamma_total_bn"]), default=None)
    return {"found": True, "time": sf.get("t"), "day": sf.get("day"), "spot": spot,
            "spot_vol_beta": _num(sf.get("beta")), "beta_src": sf.get("beta_src"),
            "beta_meaning": "vol points per +1% SPX move (negative = vol rises as SPX falls)",
            "by_expiry": rows, "biggest_gamma_expiry": big["expiry"] if big else None,
            "units": "gamma $bn of delta per 1% move, vanna $bn per 1 vol pt; naive OI book (dealers long calls, short puts)"}


# ============================================================ tools
def get_cockpit_live(settings: Settings, symbol: str = "SPX") -> dict[str, Any]:
    live, err = fetch_json(settings, "live.json")
    if live is None:
        return {"symbol": symbol.upper(), "found": False, "reason": f"cockpit not reachable ({err})"}
    return _with_house_levels(settings, summarize_live(live, symbol, now=eastern_now()))


def _with_house_levels(settings: Settings, out: dict[str, Any]) -> dict[str, Any]:
    """2026-12-20: the flip shown is the stored house flip (greeks/session_levels.read: the live minute in a session,
    the next session's rows after it) instead of this tool's own sum - at 16:59 on 12/18 that sum read 7,349.6 on
    options that had already expired. No database -> the tool's own number, labelled."""
    if not out.get("found"):
        return out
    from trading_intel.greeks import session_levels as sl
    from trading_intel.memory.db import make_session_factory

    g = out["gamma"]
    g["flip_source"] = "this tool's own sum over the 0DTE strikes (database not read)"
    try:
        with make_session_factory(settings)() as s:
            house = sl.read(s, out["symbol"])
    except Exception:  # noqa: BLE001 - the live read must work without the database
        return out
    if house.get("found") and "0dte" in house["books"]:
        g["flip"], g["flip_source"] = house["books"]["0dte"]["flip"], f"house 0DTE flip, {house['source']}"
        out["house_flips"] = house
    return out


def get_cockpit_surface(settings: Settings, symbol: str = "SPX") -> dict[str, Any]:
    sf, err = fetch_json(settings, f"surface_live_{symbol.upper()}.json")
    if sf is None:
        return {"symbol": symbol.upper(), "found": False, "reason": f"surface file not reachable ({err})"}
    out = summarize_surface(sf)
    out["symbol"] = symbol.upper()
    return out
