"""Fixed-strike vol reaction (2026-12-16, Mithil "one simple read").

Question it answers: on a move in SPX, did same-strike implied vol move as much as it usually does?
  * the stored board (vol_surface_cm) is a FIXED-DELTA surface - every row moves its strike with spot;
  * so each row is turned back into a strike (Black-Scholes, forward ~ spot, r = 0 - the board's own convention)
    and yesterday's strikes are re-read on today's smile ("same strike, new day");
  * expected change = our own fitted beta (vol points per 1% SPX move, from every stored pair of sessions) x today's
    move; reaction ratio = actual / expected (shown only when SPX moved at least 0.5%).
Wings at yesterday's 10-delta put, 25-delta put, ATM and 25-delta call strikes tell who was paying: a put wing that
rises less than ATM (or falls) on a down day = nobody buying downside.

Pure maths up top (no DB, no clock); the one loader at the bottom reads vol_surface_cm. Descriptor only (rule 4).
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from statistics import NormalDist
from typing import Any

_N = NormalDist()
RUNG = 30                   # days - the read uses the 30-day constant-maturity rung
MIN_MOVE_PCT = 0.5          # below this the ratio is noise: shown as "small move"
PROBES = (("put10", "put", 10.0), ("put25", "put", 25.0), ("atm", None, 50.0), ("call25", "call", 25.0))


def strike_of(delta_pct: float, side: str, iv: float, spot: float, dte: float) -> float | None:
    """Strike of a ``delta_pct``-delta option (forward = spot, r = 0)."""
    if not iv or iv <= 0 or not spot or spot <= 0 or dte <= 0 or not 0 < delta_pct < 100:
        return None
    t = dte / 365.0
    d = delta_pct / 100.0
    d1 = _N.inv_cdf(d) if side == "call" else _N.inv_cdf(1.0 - d)
    return spot * math.exp(-d1 * iv * math.sqrt(t) + 0.5 * iv * iv * t)


def smile(rows: Iterable[Mapping], dte: int = RUNG) -> list[tuple[float, float]]:
    """Board rows of one day -> [(strike, iv)] sorted by strike, the two 50-delta rows averaged into one ATM point."""
    pts: dict[float, list[float]] = {}
    atm: list[tuple[float, float]] = []
    for r in rows:
        if r.get("dte") != dte or r.get("iv") is None or r.get("spot") is None:
            continue
        iv, spot, dl = float(r["iv"]), float(r["spot"]), float(r["delta"])
        k = strike_of(dl, str(r["side"]), iv, spot, dte)
        if k is None:
            continue
        if abs(dl - 50.0) < 1e-6:
            atm.append((k, iv))
            continue
        pts.setdefault(round(k, 2), []).append(iv)
    out = [(k, sum(v) / len(v)) for k, v in pts.items()]
    if atm:
        out.append((sum(a[0] for a in atm) / len(atm), sum(a[1] for a in atm) / len(atm)))
    return sorted(out)


def iv_at(pts: Sequence[tuple[float, float]], k: float) -> float | None:
    """Linear interpolation in strike; None outside the smile (no extrapolation)."""
    if len(pts) < 2 or k < pts[0][0] or k > pts[-1][0]:
        return None
    for (k0, v0), (k1, v1) in zip(pts, pts[1:]):
        if k0 <= k <= k1:
            return v0 if k1 == k0 else v0 + (v1 - v0) * (k - k0) / (k1 - k0)
    return None


def _row(rows: Iterable[Mapping], dte: int, side: str | None, delta: float) -> Mapping | None:
    for r in rows:
        if r.get("dte") == dte and abs(float(r.get("delta") or 0) - delta) < 1e-6 and (side is None or r.get("side") == side):
            return r
    return None


def day_pair(prior: Sequence[Mapping], now: Sequence[Mapping], dte: int = RUNG) -> dict[str, Any] | None:
    """Same-strike change (vol points) at yesterday's 10d put / 25d put / ATM / 25d call strikes, plus the move."""
    p0 = next((r for r in prior if r.get("dte") == dte and r.get("spot")), None)
    p1 = next((r for r in now if r.get("dte") == dte and r.get("spot")), None)
    if not p0 or not p1:
        return None
    s0, s1 = float(p0["spot"]), float(p1["spot"])
    smile1 = smile(now, dte)
    out: dict[str, Any] = {"spot0": s0, "spot1": s1, "move_pct": round((s1 / s0 - 1) * 100, 3), "strikes": {}, "chg": {}}
    for name, side, dl in PROBES:
        r = _row(prior, dte, side or "call", dl)
        if r is None or r.get("iv") is None:
            continue
        k = strike_of(dl, side or "call", float(r["iv"]), s0, dte)
        v1 = iv_at(smile1, k) if k else None
        if k is None or v1 is None:
            continue
        out["strikes"][name] = round(k, 1)
        out["chg"][name] = round((v1 - float(r["iv"])) * 100, 2)
    sticky = _row(now, dte, "call", 50.0), _row(prior, dte, "call", 50.0)
    if all(x is not None and x.get("iv") is not None for x in sticky):
        out["atm_moving"] = round((float(sticky[0]["iv"]) - float(sticky[1]["iv"])) * 100, 2)
    return out if out["chg"] else None


def fit_beta(pairs: Sequence[Mapping]) -> dict[str, Any]:
    """OLS of same-strike ATM change (vol pts) on the SPX move (%), every stored pair. Slope = vol pts per 1%."""
    xs = [float(p["move_pct"]) for p in pairs if p.get("chg", {}).get("atm") is not None]
    ys = [float(p["chg"]["atm"]) for p in pairs if p.get("chg", {}).get("atm") is not None]
    n = len(xs)
    if n < 15:
        return {"beta": None, "n": n, "why": "fewer than 15 stored pairs"}
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return {"beta": None, "n": n, "why": "no spread in the moves"}
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    ss = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    st = sum((y - my) ** 2 for y in ys)
    down = [(x, y) for x, y in zip(xs, ys) if x <= -MIN_MOVE_PCT]
    bd = None
    if len(down) >= 8:
        bd = sum(y for _, y in down) / sum(x for x, _ in down)
    return {"beta": round(b, 3), "alpha": round(a, 3), "r2": round(1 - ss / st, 3) if st > 0 else None, "n": n,
            "beta_down": round(bd, 3) if bd is not None else None, "n_down": len(down)}


def reaction(today: Mapping, beta: Mapping) -> dict[str, Any]:
    """Today's pair + the fitted beta -> expected vs actual, ratio, wings, plain words."""
    mv = float(today["move_pct"])
    b = beta.get("beta_down") if mv < 0 and beta.get("beta_down") is not None else beta.get("beta")
    act = today["chg"].get("atm")
    exp = round(b * mv, 2) if b is not None else None
    ratio = round(act / exp, 2) if exp and act is not None and abs(mv) >= MIN_MOVE_PCT and abs(exp) >= 0.2 else None
    p10, c25 = today["chg"].get("put10"), today["chg"].get("call25")
    wing = None
    if p10 is not None and act is not None:
        wing = ("put wing offered" if p10 < act - 0.3 else "put wing bid" if p10 > act + 0.3 else "put wing in line")
    if mv <= -MIN_MOVE_PCT and ratio is not None:
        word = ("vol rose much less than usual - no panic hedging" if ratio < 0.5 else
                "vol rose less than usual - light hedging" if ratio < 0.85 else
                "vol rose about as usual" if ratio <= 1.3 else "vol jumped more than usual - hedging demand")
    elif mv >= MIN_MOVE_PCT and ratio is not None:
        word = ("vol fell much less than usual - fear kept" if ratio < 0.5 else
                "vol fell less than usual" if ratio < 0.85 else
                "vol fell about as usual" if ratio <= 1.3 else "vol crushed more than usual")
    else:
        word = "small move - no reaction read"
    return {"move_pct": mv, "expected": exp, "actual": act, "ratio": ratio, "beta_used": b,
            "wings": dict(today["chg"]), "strikes": dict(today["strikes"]), "atm_moving": today.get("atm_moving"),
            "call_wing_bid": c25 is not None and act is not None and c25 > act + 0.2,
            "wing": wing, "word": word}


# ── loader ──────────────────────────────────────────────────────────────────────────────────────────────
def load(session: Any, symbol: str = "SPX", dte: int = RUNG, max_days: int = 400) -> dict[str, Any]:  # noqa: ANN401
    """Every stored day of the board -> pairs, fitted beta, today's reaction. Reads vol_surface_cm only."""
    from sqlalchemy import select

    from trading_intel.memory.models import VolSurfaceCM

    rows = session.execute(
        select(VolSurfaceCM.ts, VolSurfaceCM.dte, VolSurfaceCM.delta, VolSurfaceCM.side, VolSurfaceCM.iv,
               VolSurfaceCM.spot)
        .where(VolSurfaceCM.symbol == symbol, VolSurfaceCM.dte == dte)
        .order_by(VolSurfaceCM.ts)).all()
    by: dict[Any, list[dict]] = {}
    for ts, d, dl, sd, iv, sp in rows:
        by.setdefault(ts, []).append({"dte": d, "delta": float(dl), "side": sd,
                                      "iv": None if iv is None else float(iv), "spot": None if sp is None else float(sp)})
    days = sorted(by)[-max_days:]
    pairs = []
    for d0, d1 in zip(days, days[1:]):
        p = day_pair(by[d0], by[d1], dte)
        if p:
            p["day"] = str(d1)
            pairs.append(p)
    if not pairs:
        return {"found": False, "why": "fewer than two stored days"}
    beta = fit_beta(pairs[:-1] or pairs)
    out = reaction(pairs[-1], beta)
    out.update(found=True, symbol=symbol, rung=dte, day=pairs[-1]["day"], beta=beta,
               basis="same strike = yesterday's strikes re-read on today's 30-day smile; beta fitted on every stored "
                     "pair before today (vol points per 1% SPX move)")
    return out
