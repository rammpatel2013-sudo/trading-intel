"""Option levels for the auction read from the closing chain - created 2026-12-05. Pure maths + one DB loader.

Book = every contract in the chain bank's closing pass (greeks_chain, source cvforge_bank, SPX + SPXW / NDX + NDXP),
sized OI + that day's volume (the MAP rule: OI alone misses the day's new trades). Naive dealer sign - the desk view
the reference page uses: dealers long the calls, short the puts. Gamma in $bn per 1% move.

Scopes: book = expiries inside 30 days; 0DTE = the next expiry (the next session's same-day contract);
0-2 DTE = the next three expiries. Flip = where the scope's total gamma crosses zero as price moves (each contract
re-priced with its own IV), nearest the close. Pin = the strike with the most gross gamma within 2 sigma.
Max pain = the strike where the front expiry's option holders collect least. Sigma = the front ATM IV over one
session; straddle = front ATM call + put closing prices.
Descriptors, not signals (rule 4).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

BOOK_DAYS = 30
GRID_PCT = 0.06
GRID_N = 241


def _gamma(spot: np.ndarray | float, k: np.ndarray, t: np.ndarray, iv: np.ndarray) -> np.ndarray:
    s = np.asarray(spot, dtype=float)
    sd = iv * np.sqrt(t)
    d1 = (np.log(s / k) + 0.5 * iv * iv * t) / sd
    return np.exp(-0.5 * d1 * d1) / (math.sqrt(2 * math.pi) * s * sd)


def _t_close(expiry: date, asof: date) -> float:
    """House clock (defs D1, 2026-12-13): minutes from the chain day's close to the contract's settlement (16:00,
    13:00 on a half day). Was whole days (floor half a day) - same for ordinary days, wrong on half days."""
    from trading_intel.greeks.defs import years_to_settlement
    from trading_intel.timeutils import session_close

    t = years_to_settlement(expiry, datetime.combine(asof, session_close(asof)), "PM")
    return t if t is not None else 0.5 / 365.0


def _arrays(rows: Sequence[dict], asof: date) -> dict[str, np.ndarray]:
    k = np.array([float(r["strike"]) for r in rows])
    t = np.array([_t_close(r["expiry"], asof) for r in rows])
    iv = np.array([float(r["iv"]) if r.get("iv") and 0.01 < float(r["iv"]) < 3 else np.nan for r in rows])
    q = np.array([float(r.get("oi") or 0) + float(r.get("volume") or 0) for r in rows])
    sign = np.array([1.0 if r["cp"] == "C" else -1.0 for r in rows])
    return {"k": k, "t": t, "iv": iv, "q": q, "sign": sign}


def live(rows: Sequence[dict], asof: date) -> list[dict]:
    """Contracts still alive the next session (the as-of day's own expiry has settled)."""
    return [r for r in rows if r["expiry"] > asof and r.get("strike")]


def expiries(rows: Sequence[dict]) -> list[date]:
    return sorted({r["expiry"] for r in rows})


def scope(rows: Sequence[dict], asof: date, name: str) -> list[dict]:
    ex = expiries(rows)
    if name == "0DTE":
        keep = set(ex[:1])
    elif name == "0-2DTE":
        keep = set(ex[:3])
    else:
        keep = {e for e in ex if (e - asof).days <= BOOK_DAYS}
    return [r for r in rows if r["expiry"] in keep]


def by_strike(rows: Sequence[dict], spot: float, asof: date) -> dict[float, dict]:
    """$bn per 1% by strike at the close: call (long, +), put (short, -), net."""
    out: dict[float, dict] = {}
    if not rows:
        return out
    a = _arrays(rows, asof)
    g = np.nan_to_num(_gamma(spot, a["k"], a["t"], a["iv"]))
    usd = g * a["q"] * 100 * spot * spot * 0.01 / 1e9
    for r, u, sg in zip(rows, usd, a["sign"]):
        x = out.setdefault(float(r["strike"]), {"call": 0.0, "put": 0.0})
        if sg > 0:
            x["call"] += u
        else:
            x["put"] -= u
    for x in out.values():
        x["net"] = x["call"] + x["put"]
    return out


def net_at(rows: Sequence[dict], prices: np.ndarray, asof: date) -> np.ndarray:
    """Total naive dealer gamma ($bn per 1%) if price were at each of ``prices``."""
    a = _arrays(rows, asof)
    ok = ~np.isnan(a["iv"]) & (a["q"] > 0)
    if not ok.any():
        return np.zeros(len(prices))
    k, t, iv, w = a["k"][ok], a["t"][ok], a["iv"][ok], (a["q"] * a["sign"])[ok]
    out = np.empty(len(prices))
    for i, x in enumerate(prices):
        out[i] = float((_gamma(x, k, t, iv) * w).sum()) * 100 * x * x * 0.01 / 1e9
    return out


def flip(rows: Sequence[dict], spot: float, asof: date) -> float | None:
    """Zero-gamma price nearest the close (None when the curve never crosses inside +-6%)."""
    if not rows:
        return None
    xs = np.linspace(spot * (1 - GRID_PCT), spot * (1 + GRID_PCT), GRID_N)
    ys = net_at(rows, xs, asof)
    cross = [i for i in range(len(xs) - 1) if ys[i] == 0 or (ys[i] < 0) != (ys[i + 1] < 0)]
    if not cross:
        return None
    best = min(cross, key=lambda i: abs(xs[i] - spot))
    x0, x1, y0, y1 = xs[best], xs[best + 1], ys[best], ys[best + 1]
    return float(x0 if y1 == y0 else x0 - y0 * (x1 - x0) / (y1 - y0))


def max_pain(rows: Sequence[dict]) -> float | None:
    """Front-expiry strike where calls + puts in the money are worth least (OI only)."""
    ks = sorted({float(r["strike"]) for r in rows})
    if not ks:
        return None
    best, low = None, None
    for s in ks:
        pay = sum(float(r.get("oi") or 0) * (max(0.0, s - r["strike"]) if r["cp"] == "C" else max(0.0, r["strike"] - s))
                  for r in rows)
        if low is None or pay < low:
            best, low = s, pay
    return best


def atm(rows: Sequence[dict], spot: float) -> dict | None:
    """Front-expiry ATM strike: IV (call / put average) and straddle (closing prices)."""
    if not rows:
        return None
    k = min({float(r["strike"]) for r in rows}, key=lambda x: abs(x - spot))
    c = next((r for r in rows if float(r["strike"]) == k and r["cp"] == "C"), None)
    p = next((r for r in rows if float(r["strike"]) == k and r["cp"] == "P"), None)
    ivs = [float(x["iv"]) for x in (c, p) if x and x.get("iv") and 0.01 < float(x["iv"]) < 3]
    px = [float(x["px_close"]) for x in (c, p) if x and x.get("px_close")]
    return {"strike": k, "iv": sum(ivs) / len(ivs) if ivs else None, "straddle": sum(px) if len(px) == 2 else None}


def sessions_to(expiry: date, asof: date) -> int:
    n, d = 0, asof
    while d < expiry:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return max(n, 1)


def read(rows: Sequence[dict], spot: float, asof: date) -> dict:
    """Every option level the page uses, for one index."""
    alive = live(rows, asof)
    out: dict[str, Any] = {"spot": spot, "asof": asof.isoformat(), "flips": {}, "pins": {}, "n_contracts": len(alive)}
    if not alive:
        return out
    ex = expiries(alive)
    out["front"] = ex[0].isoformat()
    sigma = None
    for name in ("book", "0DTE", "0-2DTE"):
        sc = scope(alive, asof, name)
        out["flips"][name] = flip(sc, spot, asof)
        bs = by_strike(sc, spot, asof)
        if name == "book":
            out["strikes"] = {k: {kk: round(vv, 4) for kk, vv in v.items()} for k, v in sorted(bs.items())}
            out["net_bn"] = round(float(sum(v["net"] for v in bs.values())), 3)
            near = {k: v for k, v in bs.items() if abs(k - spot) <= 0.05 * spot}
            if near:
                out["call_wall"] = max((k for k in near if k >= spot), key=lambda k: near[k]["call"], default=None)
                out["put_wall"] = max((k for k in near if k <= spot), key=lambda k: -near[k]["put"], default=None)
        front = scope(alive, asof, "0DTE")
        if name == "0DTE":
            a = atm(front, spot)
            out["atm"] = a
            if a and a.get("iv"):
                sigma = spot * a["iv"] * math.sqrt(sessions_to(ex[0], asof) / 252.0)
            out["max_pain"] = max_pain(front)
            out["net_0dte_bn"] = round(float(sum(v["net"] for v in bs.values())), 3)
        out["_bs_" + name] = bs
    out["sigma"] = sigma
    rng = 2 * sigma if sigma else 0.02 * spot
    for name in ("book", "0DTE", "0-2DTE"):
        bs = out.pop("_bs_" + name)
        near = {k: abs(v["call"]) + abs(v["put"]) for k, v in bs.items() if abs(k - spot) <= rng}
        out["pins"][name] = max(near, key=near.get) if near else None
    fl = [v for v in out["flips"].values() if v is not None]
    out["flip_lo"], out["flip_hi"] = (min(fl), max(fl)) if fl else (None, None)
    out["regime"] = ("long" if spot > max(fl) else "short" if spot < min(fl) else "at the flip") if fl else None
    return out


def _interp_delta(rows: Sequence[dict], target: float) -> float | None:
    pts = sorted((float(r["delta"]), float(r["iv"])) for r in rows
                 if r.get("delta") is not None and r.get("iv") and 0.01 < float(r["iv"]) < 3)
    if len(pts) < 2:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    if not xs[0] <= target <= xs[-1]:
        return None
    return float(np.interp(target, xs, ys))


def term(rows: Sequence[dict], spot: float, asof: date, n: int = 10) -> list[dict]:
    """IV by expiry for the next ``n`` expiries: ATM IV, the forward vol between this expiry and the one before
    (what the market charges for just those days), and the 25-delta risk reversal (call IV - put IV, vol points)."""
    alive = live(rows, asof)
    out: list[dict] = []
    prev = None
    for e in expiries(alive)[:n]:
        ex = [r for r in alive if r["expiry"] == e]
        a = atm(ex, spot)
        if not a or not a.get("iv"):
            continue
        t = _t_close(e, asof)
        fwd = None
        if prev is not None and t > prev[0]:
            var = (a["iv"] ** 2 * t - prev[1] ** 2 * prev[0]) / (t - prev[0])
            fwd = math.sqrt(var) if var > 0 else None
        c25 = _interp_delta([r for r in ex if r["cp"] == "C"], 0.25)
        p25 = _interp_delta([r for r in ex if r["cp"] == "P"], -0.25)
        out.append({"expiry": e.isoformat(), "dte": (e - asof).days, "atm": round(100 * a["iv"], 2),
                    "fwd": round(100 * fwd, 2) if fwd else None,
                    "rr25": round(100 * (c25 - p25), 2) if c25 is not None and p25 is not None else None})
        prev = (t, a["iv"])
    return out


# ---------------------------------------------------------------- DB
def load_chain(session: Any, symbol: str, before: datetime) -> tuple[datetime | None, float | None, list[dict]]:  # noqa: ANN401
    """The last chain-bank closing pass (16:00 or later) before ``before`` for SPX or NDX."""
    from sqlalchemy import select

    from trading_intel.memory.models import GreeksChain as G

    src = "cvforge_bank"
    last = session.execute(
        select(G.ts).where(G.symbol == symbol, G.source == src, G.ts < before, G.ts >= before - timedelta(days=6))
        .distinct().order_by(G.ts.desc())
    ).scalars().all()
    if not last:
        return None, None, []
    close_runs = [t for t in last if t.hour >= 16]
    ts = close_runs[0] if close_runs else last[0]
    q = select(G.expiry, G.strike, G.cp, G.oi, G.volume, G.gamma, G.iv, G.delta, G.px_close, G.spot).where(
        G.symbol == symbol, G.source == src, G.ts == ts)
    rows = [{"expiry": e, "strike": float(k), "cp": c, "oi": oi, "volume": v, "gamma": g, "iv": iv, "delta": d,
             "px_close": px, "spot": sp} for e, k, c, oi, v, g, iv, d, px, sp in session.execute(q).all()]
    spots = [r["spot"] for r in rows if r["spot"]]
    spot = float(np.median(spots)) if spots else None
    return ts, spot, rows
