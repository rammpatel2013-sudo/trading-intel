"""Where each VIX point came from, and what VIX does next if SPX moves (2026-12-22).

Mithil 12/22 ("yes"): VS Tarheels5's point that VIX falls in a rally even when no option gets cheaper ("skew delta"),
drawn as two curves with arrows, each VIX point given to a cause, plus a "what to watch" card. Doc:
claude/vix-point-split-card-20261222.md. The cause names follow the Cboe split already in greeks/vix_decomposition.py
(vol points at sample deltas, top two in the cockpit VIX tab); here the whole strip is re-priced, so the parts are VIX
points and add up to the VIX change.

Pure: no DB, no vendor calls. A day's chain = {(expiry, 'AM' | 'PM'): {(strike, 'C' | 'P'): (bid, ask)}} from ONE close
(oi_chain_eod od_full, real bid / ask for every listed strike). Forward and settlement times come from greeks/defs (D1,
D2), Black-76 from market/clean_book.

    curve(chain, asof, rate)      -> Curve: the 30-day vol at every strike + our own VIX rebuilt the Cboe way
    strip(curve, forward, bump)   -> VIX-style number of that curve with SPX's 30-day forward moved to ``forward``
    split(prev, cur, v0, v1)      -> VIX points: price / level / puts / calls / other, summing to v1 - v0
    ahead(prev, cur, v1, spot)    -> "if SPX goes there, VIX about" rows + the one strike to watch
    usual(curves, days)           -> what a 1% SPX move normally does to vol at the same strike, and the usual miss
    keys(cur, levels, u, spot)    -> each key level: vol there now, and the vol that is normal once SPX gets there

2026-12-22 later (Mithil "yes" to "normal for this move / extra"; "we should do that too so we can predict n monitor"):
Alma's point that part of a same-strike vol change is already implied by the SPX move. Normal = slope of the daily
same-strike change on the SPX move over the sessions BEFORE the one being read (least squares through zero).

Order of the split: move SPX along the OLD curve (price) -> lift or drop the whole curve by the change at today's price
(level) -> swap in the real put side (puts) -> swap in the real call side (calls). ``other`` = what a 16:00 rebuild
cannot see (VIX closes at 16:15, its two expiries are re-weighted daily). Descriptive only (rule 4), not a signal.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from trading_intel.greeks import defs
from trading_intel.market.clean_book import b76, implied_vol
from trading_intel.timeutils import is_trading_session

DAYS = 30.0
T30 = DAYS / 365.0
LO_DTE, HI_DTE = 23.0, 37.0        # Cboe: both expiries have more than 23 and less than 37 days
MIN_STRIKES = 40                   # out-of-the-money strikes an expiry needs
STEP = 5.0
BLEND = 0.02                       # this close to the forward the put vol ramps into the call vol (no step in the curve)
HIST, MIN_HIST = 42, 15            # daily moves used for "normal": at most / at least
FIT = 1.5                          # rebuilt VIX may miss the real close by this much; worse = no card
Chain = dict[tuple[date, str], dict[tuple[float, str], tuple[float | None, float | None]]]


@dataclass(frozen=True)
class Curve:
    forward: float                 # SPX's 30-day forward
    k: np.ndarray                  # strikes, STEP apart
    iv: np.ndarray                 # 30-day vol at each strike (decimal)
    vix: float                     # rebuilt the Cboe way from the same quotes
    expiries: tuple[date, date]

    def at(self, k: float | np.ndarray) -> Any:  # noqa: ANN401
        """Vol points at a strike; flat past the last quoted strike."""
        return np.interp(k, self.k, self.iv) * 100.0


# ---------------------------------------------------------------- one expiry
def _weekly(e: date, fam: str) -> bool:
    """The expiries VIX uses: third-Friday AM, every other Friday PM (Thursday when that Friday is a holiday)."""
    fri = e.weekday() == 4 or (e.weekday() == 3 and not is_trading_session(e + timedelta(days=1)))
    third = 15 <= e.day <= 21
    return fri and (fam == "AM") == third


def _days(e: date, fam: str, asof: datetime) -> float:
    return (defs.years_to_settlement(e, asof, fam) or 0.0) * 365.0


def _pick(chain: Chain, asof: datetime) -> tuple[tuple[date, str], tuple[date, str]] | None:
    """The two expiries either side of 30 days: Cboe's own when both are listed, else the nearest usable ones."""
    for ok in (_weekly, lambda e, fam: True):
        near = [(d, x) for x in chain if ok(*x) and LO_DTE - 7 < (d := _days(*x, asof)) <= DAYS]
        far = [(d, x) for x in chain if ok(*x) and DAYS < (d := _days(*x, asof)) < HI_DTE + 7]
        if near and far:
            return max(near)[1], min(far)[1]
    return None


def _both(q: dict[tuple[float, str], tuple[float | None, float | None]], f: float) -> dict[float, tuple[float, float]]:
    """strike -> (call mid, put mid) within BLEND of the forward."""
    mid = {x: (b + a) / 2 for x, (b, a) in q.items() if b is not None and a is not None and b > 0 and a >= b}
    return {k: (mid[(k, "C")], mid[(k, "P")]) for k, c in mid if c == "C" and (k, "P") in mid and abs(k / f - 1) <= BLEND}


def _otm(q: dict[tuple[float, str], tuple[float | None, float | None]], t: float,
         r: float) -> tuple[float, float, np.ndarray, np.ndarray] | None:
    """(forward, K0, strikes, prices): the Cboe strip - no zero bids, stop after two in a row on each side."""
    mid = {x: (b + a) / 2 for x, (b, a) in q.items() if b is not None and a is not None and b > 0 and a >= b}
    pairs = [(k, mid[(k, "C")], mid[(k, "P")]) for k, cp in mid if cp == "C" and (k, "P") in mid]
    if len(pairs) < 5:
        return None
    near = sorted(pairs, key=lambda p: abs(p[1] - p[2]))[:5]                 # call = put at the forward
    f = defs.parity_forward(near, near[0][0], r, t).F
    below = [k for k, _, _ in pairs if k <= f]
    if not below:
        return None
    k0 = max(below)
    out = {k0: (mid[(k0, "C")] + mid[(k0, "P")]) / 2}
    for cp, ks in (("P", sorted((k for k, c in q if c == "P" and k < k0), reverse=True)),
                   ("C", sorted(k for k, c in q if c == "C" and k > k0))):
        dead = 0
        for k in ks:
            if (k, cp) in mid:
                out[k], dead = mid[(k, cp)], 0
            else:
                dead += 1
                if dead == 2:
                    break
    if len(out) < MIN_STRIKES:
        return None
    ks = np.array(sorted(out))
    return f, k0, ks, np.array([out[k] for k in ks])


def _cboe_var(f: float, k0: float, k: np.ndarray, p: np.ndarray, t: float, r: float) -> float:
    return float(2 / t * np.sum(np.gradient(k) / k**2 * math.exp(r * t) * p) - (f / k0 - 1) ** 2 / t)


# ---------------------------------------------------------------- the 30-day curve
def curve(chain: Chain, asof: datetime, rate: Callable[[float], float]) -> Curve | None:
    """None when the quotes can't make a clean 30-day curve (missing expiry, too few strikes)."""
    pick = _pick(chain, asof)
    if pick is None:
        return None
    got = []
    for e, fam in pick:
        t = defs.years_to_settlement(e, asof, fam)
        q = chain[(e, fam)]
        if not t or not q:
            return None
        r = rate(t)
        o = _otm(q, t, r)
        if o is None:
            return None
        f, k0, k, p = o
        call = k > k0
        iv = implied_vol(f, k, p * math.exp(r * t), t, call)
        near = _both(q, f)
        i = np.array([n for n, x in enumerate(k) if x in near], dtype=int)
        if len(i):
            cm, pm = (np.array([near[x][side] for x in k[i]]) * math.exp(r * t) for side in (0, 1))
            ci = implied_vol(f, k[i], cm, t, np.ones(len(i), bool))
            pi = implied_vol(f, k[i], pm, t, np.zeros(len(i), bool))
            w = 0.5 + 0.5 * (k[i] / f - 1) / BLEND
            mix = (1 - w) * pi + w * ci
            iv[i] = np.where(np.isfinite(mix), mix, iv[i])
        good = np.isfinite(iv)
        if good.sum() < MIN_STRIKES:
            return None
        got.append((t, f, k[good], iv[good], _cboe_var(f, k0, k, p, t, r)))
    (t1, f1, k1, v1, s1), (t2, f2, k2, v2, s2) = got
    a = (T30 - t1) / (t2 - t1)
    grid = np.arange(math.ceil(min(k1[0], k2[0]) / STEP) * STEP, max(k1[-1], k2[-1]) + STEP / 2, STEP)
    var = (1 - a) * np.interp(grid, k1, v1) ** 2 * t1 + a * np.interp(grid, k2, v2) ** 2 * t2
    tot = (1 - a) * s1 * t1 + a * s2 * t2
    if not (np.all(var > 0) and tot > 0):
        return None
    return Curve(float(math.exp((1 - a) * math.log(f1) + a * math.log(f2))), grid, np.sqrt(var / T30),
                 100 * math.sqrt(tot / T30), (pick[0][0], pick[1][0]))


def strip(k: np.ndarray, iv: np.ndarray, forward: float) -> float:
    """VIX-style number: every out-of-the-money option on this curve priced at ``forward``, weighted 1 / K^2."""
    p = b76(forward, k, np.maximum(iv, 0.01), T30, k > forward)
    return 100 * math.sqrt(2 / T30 * float(np.sum(p / k**2)) * STEP)


def _same_grid(a: Curve, b: Curve) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    k = np.arange(min(a.k[0], b.k[0]), max(a.k[-1], b.k[-1]) + STEP / 2, STEP)
    return k, a.at(k) / 100, b.at(k) / 100


# ---------------------------------------------------------------- card 1: the split
def split(prev: Curve, cur: Curve, v0: float, v1: float) -> dict[str, Any] | None:
    """VIX points by cause (real closes v0 -> v1). None when our rebuilt VIX is too far from the real one."""
    if abs(prev.vix - v0) > FIT or abs(cur.vix - v1) > FIT:
        return None
    k, a, b = _same_grid(prev, cur)
    f0, f1 = prev.forward, cur.forward
    lift = float(cur.at(f1) - prev.at(f1)) / 100
    steps = [strip(k, a, f0), strip(k, a, f1), strip(k, a + lift, f1),
             strip(k, np.where(k < f1, b, a + lift), f1), strip(k, b, f1)]
    price, level, puts, calls = (float(x) for x in np.diff(steps))
    return {"price": price, "level": level, "puts": puts, "calls": calls,
            "other": (v1 - v0) - (steps[-1] - steps[0]), "total": v1 - v0,
            "atm": [float(prev.at(f0)), float(prev.at(f1)), float(cur.at(f1))]}


# ---------------------------------------------------------------- normal for this move (2026-12-22)
def _move(a: Curve, b: Curve) -> tuple[float, float, float]:
    """(SPX move in %, same-strike change in VIX points, same-strike change in vol points at that strike)."""
    k, x, _ = _same_grid(a, b)
    f = b.forward
    d = float(b.at(f) - a.at(f))
    return 100 * math.log(f / a.forward), strip(k, x + d / 100, f) - strip(k, x, f), d


def usual(curves: dict[date, Curve], days: list[date]) -> dict[str, float] | None:
    """{"slope", "miss"} in VIX points per +1% SPX and per day, {"k_slope", "k_miss"} in vol points at one strike, "n", from ``days`` (sessions in order), or None."""
    m = np.array([_move(curves[a], curves[b]) for a, b in zip(days, days[1:], strict=False) if a in curves and b in curves][-HIST:])
    if len(m) < MIN_HIST:
        return None
    x, out = m[:, 0], {"n": len(m)}
    for pre, y in (("", m[:, 1]), ("k_", m[:, 2])):
        slope = float(x @ y / (x @ x))
        out |= {f"{pre}slope": slope, f"{pre}miss": float(np.sqrt(np.mean((y - slope * x) ** 2)))}
    return out


def versus(level: float, ret: float, u: dict[str, float] | None, sessions: int) -> dict[str, float] | None:
    """Same-strike change against normal: extra = actual minus normal; miss grows with the square root of time."""
    if u is None:
        return None
    n = u["slope"] * ret
    return {"normal": n, "extra": level - n, "miss": u["miss"] * math.sqrt(max(sessions, 1)), "n": u["n"]}


def keys(cur: Curve, levels: list[tuple[float, str]], u: dict[str, float] | None, spot: float, top: int = 5) -> list[dict[str, Any]]:
    """Key levels, highest first: vol at that strike now and what is normal there once SPX arrives. Levels closer than
    0.35% become one row (the first named keeps its strike); levels SPX already sits on are left out."""
    if u is None:
        return []
    out: list[dict[str, Any]] = []
    for k, name in levels:
        same = next((o for o in out if abs(o["strike"] / k - 1) < 0.0035), None)
        if same:
            same["names"] += [] if name in same["names"] else [name]
        elif 0.0035 <= abs(k / spot - 1) <= 0.06 and cur.k[0] <= k <= cur.k[-1]:
            now = float(cur.at(k))
            out.append({"strike": float(k), "names": [name], "now": now, "normal": now + u["k_slope"] * 100 * math.log(k / spot)})
    return sorted(sorted(out, key=lambda o: abs(o["strike"] - spot))[:top], key=lambda o: -o["strike"])


# ---------------------------------------------------------------- card 2: what next
def _round(x: float, n: int) -> float:
    return float(round(x / n) * n)


def ahead(cur: Curve, v1: float, spot: float, past: dict[date, Curve], u: dict[str, float] | None = None) -> dict[str, Any]:
    """Today's curve held still, SPX moved: VIX about where? ``past`` = the last sessions' curves; the most fearful one
    is the "fear returns" case. A usual week = spot x vol x sqrt(5 / 252) (one standard deviation)."""
    atm = float(cur.at(cur.forward)) / 100
    week = defs.expected_move(spot, atm, 5)
    f = lambda level: cur.forward * level / spot  # noqa: E731
    gap = v1 - strip(cur.k, cur.iv, cur.forward)           # keeps today's row equal to the real VIX close
    up, dn, big = _round(spot + week, 25), _round(spot - week, 25), _round(spot - 2 * week, 25)
    vix = {name: strip(cur.k, cur.iv, f(x)) + gap for name, x in (("up", up), ("down", dn), ("big", big))}
    rows = [{"key": "A", "what": "up", "spx": up, "vix": vix["up"]}, {"key": "B", "what": "down", "spx": dn, "vix": vix["down"]},
            {"key": "B", "what": "big", "spx": big, "vix": vix["big"]}]
    k = _round(big, 100)
    calm, fear_day = float(cur.at(k)), None
    if past:
        d, c = max(past.items(), key=lambda x: strip(x[1].k, x[1].iv, f(big)))
        v = strip(c.k, c.iv, f(big)) + gap
        if v >= vix["big"] + 0.5 and float(c.at(k)) >= calm + 0.5:
            fear_day = d
            rows.append({"key": "C", "what": "fear", "spx": big, "vix": v})
    fear = float(past[fear_day].at(k)) if fear_day else calm + 2.0
    tell: dict[str, Any] = {"strike": k, "calm": calm, "fear": fear}
    if u:                                          # the same "normal" as the key-level card, so the two never disagree
        n = calm + u["k_slope"] * 100 * math.log(k / spot)
        tell |= {"normal": n, "real": n + u["k_miss"]}
    return {"rows": rows, "fear_day": fear_day.isoformat() if fear_day else None, "week_pts": week, "tell": tell}


def drawn(c: Curve, lo: float, hi: float) -> list[tuple[float, float]]:
    """(strike, vol) every 25 points for the picture."""
    return [(float(k), round(float(c.at(k)), 2)) for k in np.arange(_round(lo, 25), _round(hi, 25) + 1, 25)]


def build(curves: dict[date, Curve], closes: dict[date, float], vix: dict[date, float], day: date,
          back: int = 5, levels: list[tuple[float, str]] | None = None) -> dict[str, Any] | None:
    """Everything both cards show, JSON-ready. ``curves`` may miss days; the week needs the session ``back`` closes
    before ``day`` (one either side is taken when that night has no clean curve)."""
    days = [d for d in sorted(closes) if d <= day]
    if day not in curves or day not in vix or len(days) < back + 1 or days[-1] != day:
        return None
    usable = lambda d: d in curves and d in vix  # noqa: E731
    base = next((days[-1 - n] for n in (back, back + 1, back - 1) if n < len(days) and usable(days[-1 - n])), None)
    if base is None:
        return None
    cur, old = curves[day], curves[base]
    week = split(old, cur, vix[base], vix[day])
    if week is None:
        return None
    one = split(curves[days[-2]], cur, vix[days[-2]], vix[day]) if usable(days[-2]) else None
    u = usual(curves, days[-HIST - 1:])
    ret = lambda a: 100 * math.log(cur.forward / curves[a].forward)  # noqa: E731
    wk = versus(week["level"], ret(base), usual(curves, days[:days.index(base) + 1]), len(days) - 1 - days.index(base))
    dy = versus(one["level"], ret(days[-2]), usual(curves, days[:-1]), 1) if one else None
    past = {d: curves[d] for d in days[-11:-1] if d in curves}
    nxt = ahead(cur, vix[day], closes[day], past, u)
    at = lambda c, k: round(float(c.at(k)), 2)  # noqa: E731
    xs = [closes[base], closes[day]]
    pad = max(0.02 * closes[day], 0.25 * abs(xs[1] - xs[0]))
    lv = [r["spx"] for r in nxt["rows"]] + [closes[day]]
    fear = curves[date.fromisoformat(nxt["fear_day"])] if nxt["fear_day"] else None
    pad2 = 0.12 * (max(lv) - min(lv))
    return {
        "day": day.isoformat(), "base": base.isoformat(), "prev": days[-2].isoformat(), "spot": closes[day],
        "base_spot": closes[base], "vix": vix[day], "base_vix": vix[base], "rebuilt": round(cur.vix, 2),
        "week": week, "one": one, "ahead": nxt, "week_vs": wk, "one_vs": dy, "usual": u,
        "keys": keys(cur, levels or [], u, closes[day]),
        "p_atm": at(cur, closes[day]), "pic3": drawn(cur, 0.93 * closes[day], 1.07 * closes[day]),
        "pic": {"old": drawn(old, min(xs) - pad, max(xs) + pad), "new": drawn(cur, min(xs) - pad, max(xs) + pad),
                "p1": (closes[base], at(old, closes[base])), "p2": (closes[day], at(old, closes[day])),
                "p3": (closes[day], at(cur, closes[day]))},
        "pic2": {"now": drawn(cur, min(lv) - pad2, max(lv) + pad2),
                 "fear": drawn(fear, min(lv) - pad2, max(lv) + pad2) if fear else None,
                 "at": {str(x): at(cur, x) for x in lv}, "fear_at": at(fear, nxt["rows"][-1]["spx"]) if fear else None},
    }
