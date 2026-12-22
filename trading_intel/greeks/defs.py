"""THE house definitions D1-D17 - one function per concept (Single Definition Plan v4, 2026-12-12).

Mithil 12/12: "single definition, single data sources, single calculations"; "make sure there will be improvement
in this than worsening". Every page, job and tool must import these instead of writing its own copy
(tests/greeks/test_defs_registry.py stops new copies). docs/concepts.md is the registry that names each one.

Pure functions only: no DB, no clock reads (the as-of time is always passed in), numpy in / numpy out.
Loaders that need the DB (the live rate) live at the bottom and are the ONE place that reads them.

    D1  years_to_settlement      minutes to each contract's own settlement / 525,600 (half days, AM 09:30)
    D2  rate_for / parity_forward / carry_factor   FRED curve (last stored value if today's is missing), labelled
    D3  quote_quality             crossed / locked / wide / stale / no-price flags; bad input -> no greek
    D4  greeks                    Black-76 on the parity forward, spot sensitivities via carry c = F e^-rT / S
    D5  exposures                 GEX $bn per 1%, VEX $bn per vol pt, CHEX $bn per calendar day
    D6  flip_scan                 every crossing; official = nearest inside 3 expected moves (strike-step + linear);
                                  fine grid + Brent as diagnostics; quality line per crossing; edge flag
    D7  walls                     official = raw OI (live 0DTE: + today's volume); matched-OI version beside it
    D8  atm_iv_at_forward / iv_at_horizon   call/put pair at the forward; total-variance interpolation
    D9  realized_vol              sample stdev of log returns x sqrt(252), decimal
    D10 book_expiries             0dte / next / week (to Friday) / month (to the monthly expiry) / all
    D12 expected_move             S x IV_H x sqrt(N / 252), N = trading sessions incl. overnight
    D14-D17 vomma / speed / zomma / max |GEX| level (not a pin)
    D19 units + time of day       charm per 5 min intraday / per day stored, vanna per vol pt, last smooth column
                                  15:45-15:50, var clock curve (ON in the test cockpit, OFF on main) - 2026-12-13

Positioning label (Mithil 12/12): OI + volume = "activity" - a house proxy, NOT observed dealer inventory.
Sign convention: calls +, puts - (an assumption; the map says "modeled gamma").
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Iterable, Sequence

import numpy as np

from trading_intel.timeutils import EARLY_CLOSE, is_trading_session, session_close

MIN_PER_YEAR = 525_600.0
SESSION_MIN = 390.0
TRADING_DAYS = 252.0
BN = 1e9
POSITION_LABEL = "activity (OI + volume) - house proxy, not observed dealer inventory"
SQ2PI = math.sqrt(2.0 * math.pi)

# multipliers (D5): deliverable per contract
MULTIPLIER = {"ES": 50.0, "NQ": 20.0}
DEFAULT_MULTIPLIER = 100.0


def multiplier(symbol: str) -> float:
    return MULTIPLIER.get(str(symbol).upper(), DEFAULT_MULTIPLIER)


# ===================================================================== D1 time
def settlement_dt(expiry: date, family: str = "PM") -> datetime:
    """When a contract settles (Eastern, naive): PM = that day's close (16:00, 13:00 on a half day); AM = 09:30."""
    t = time(9, 30) if str(family).upper() == "AM" else session_close(expiry)
    return datetime.combine(expiry, t)


def years_to_settlement(expiry: date, asof: datetime, family: str = "PM", floor_min: float = 1.0) -> float | None:
    """D1. Calendar minutes from ``asof`` to settlement / 525,600. None once settled (never priced again).

    The 1-minute floor applies only to a live PM contract in its last minute; AM contracts are out of every book
    from 09:30 of their expiry day."""
    end = settlement_dt(expiry, family)
    mins = (end - asof).total_seconds() / 60.0
    if mins <= 0:
        return None
    if str(family).upper() != "AM":
        mins = max(mins, floor_min)
    return mins / MIN_PER_YEAR


def session_of(ts: datetime) -> date:
    """Decision 3 (12/12): the Eastern trading session a timestamp's DATA belongs to.

    A pull before that day's 09:30 open, or on a weekend / holiday, holds the last completed session's data
    (e.g. a vendor file pulled 00:30 Saturday = Friday's session). From 09:30 on a trading day it is that day."""
    d = ts.date()
    if is_trading_session(d) and ts.time() >= time(9, 30):
        return d
    d -= timedelta(days=1)
    while not is_trading_session(d):
        d -= timedelta(days=1)
    return d


def trading_sessions_between(start: datetime, end: date) -> float:
    """D12 trading time: what is left of today's session (minutes / 390) + full sessions after today through
    ``end`` (inclusive). Overnight counts through the next session (Mithil 12/12: vol goes up overnight too)."""
    d0 = start.date()
    left = 0.0
    if is_trading_session(d0):
        close = datetime.combine(d0, session_close(d0))
        opn = datetime.combine(d0, time(9, 30))
        if start < close:
            full = (close - opn).total_seconds() / 60.0
            left = (close - max(start, opn)).total_seconds() / 60.0 / max(full, 1.0)
    n, d = 0, d0 + timedelta(days=1)
    while d <= end:
        if is_trading_session(d):
            n += 1
        d += timedelta(days=1)
    return left + n


# ===================================================================== D2 rate + forward
@dataclass(frozen=True)
class RateCurve:
    """Points (years, rate decimal) from FRED; ``src`` says where it came from, ``asof`` the value date."""

    points: tuple[tuple[float, float], ...]
    src: str
    asof: date | None
    fallback: bool = False

    def rate(self, T: float) -> float:
        return rate_for(T, self)


def rate_for(T: float, curve: RateCurve) -> float:
    """Straight-line in maturity between curve points; flat beyond the ends."""
    pts = sorted(curve.points)
    if not pts:
        return 0.0
    if T <= pts[0][0]:
        return pts[0][1]
    for (t0, r0), (t1, r1) in zip(pts, pts[1:]):
        if T <= t1:
            return r0 + (r1 - r0) * (T - t0) / (t1 - t0)
    return pts[-1][1]


@dataclass(frozen=True)
class Forward:
    F: float
    src: str          # "parity" or "fallback S e^rT"
    pairs: int


def parity_forward(pairs: Iterable[tuple[float, float, float]], spot: float, r: float, T: float,
                   band: float = 0.02, min_pairs: int = 2) -> Forward:
    """D2. F = K + e^{rT}(C - P), median over valid near-money pairs (|K/S - 1| <= band, both mids > 0).
    Too few pairs -> F = S e^{rT}, labelled fallback."""
    vals = []
    g = math.exp(r * T)
    for K, C, P in pairs:
        if K and C is not None and P is not None and C > 0 and P > 0 and abs(K / spot - 1.0) <= band:
            vals.append(K + g * (C - P))
    if len(vals) >= min_pairs:
        return Forward(float(np.median(vals)), "parity", len(vals))
    return Forward(spot * g, "fallback S e^rT", len(vals))


def carry_factor(F: float, r: float, T: float, S: float) -> float:
    """D2. c = F e^{-rT} / S (= e^{-qT}); held FIXED while spot is moved (F(P) = P F / S)."""
    return F * math.exp(-r * T) / S


# ===================================================================== D3 quote quality
@dataclass(frozen=True)
class Quality:
    valid: bool
    flags: tuple[str, ...] = ()


def quote_quality(bid: float | None, ask: float | None, quote_ts: datetime | None, asof: datetime,
                  max_age_s: float = 180.0, max_rel_width: float = 0.5, min_px: float = 0.01) -> Quality:
    """D3 gate (replaces the 10-vol-point rule). Bad input -> valid=False and the caller makes NO greek for it."""
    flags = []
    if bid is None or ask is None or ask <= 0:
        flags.append("no price")
    else:
        if ask < bid:
            flags.append("crossed")
        elif ask == bid:
            flags.append("locked")
        mid = (bid + ask) / 2.0
        if mid < min_px:
            flags.append("below min price")
        elif bid > 0 and (ask - bid) / mid > max_rel_width:
            flags.append("wide")
    if quote_ts is not None and (asof - quote_ts).total_seconds() > max_age_s:
        flags.append("stale")
    bad = {"no price", "crossed", "below min price"}
    return Quality(not any(f in bad for f in flags), tuple(flags))


# ===================================================================== D4 greeks
def _npdf(x):
    return np.exp(-0.5 * np.asarray(x, float) ** 2) / SQ2PI


try:   # fast normal CDF (scipy is in the image); pure-Python fallback keeps the module importable anywhere
    from scipy.special import ndtr as _ndtr
except Exception:  # pragma: no cover
    _ndtr = None
_erf = np.vectorize(math.erf, otypes=[float])


def _ncdf(x):
    x = np.asarray(x, float)
    if _ndtr is not None:
        return _ndtr(x)
    return 0.5 * (1.0 + _erf(x / math.sqrt(2.0)))


def greeks(S, K, T, sigma, F, r, cp) -> dict[str, np.ndarray]:
    """D4. Black-76 on the forward with spot sensitivities (carry c held fixed). Vectorised.

    Returns per-share: delta, gamma, vega (per 1.00 IV), vanna (dDelta/dsigma), charm (per YEAR, calendar time:
    the change in delta as time passes), vomma, speed, zomma. Rows with T<=0 or sigma<=0 -> NaN (no greek)."""
    S, K, T, sig, F = (np.asarray(a, float) for a in (S, K, T, sigma, F))
    r = np.asarray(r, float)
    call = np.asarray([str(x).upper().startswith("C") for x in np.atleast_1d(cp)]) if not np.isscalar(cp) else \
        np.asarray(str(cp).upper().startswith("C"))
    ok = (T > 0) & (sig > 0) & (K > 0) & (F > 0) & (S > 0)
    T_, s_ = np.where(ok, T, 1.0), np.where(ok, sig, 1.0)
    sq = s_ * np.sqrt(T_)
    c = np.where(ok, F, 1.0) * np.exp(-r * T_) / np.where(ok, S, 1.0)          # carry e^{-qT}
    q = r - np.log(np.where(ok, F, 1.0) / np.where(ok, S, 1.0)) / T_           # implied carry yield
    d1 = (np.log(np.where(ok, F, 1.0) / np.where(ok, K, 1.0)) + 0.5 * s_ * s_ * T_) / sq
    d2 = d1 - sq
    n1 = _npdf(d1)
    delta = np.where(call, c * _ncdf(d1), c * (_ncdf(d1) - 1.0))
    gamma = c * n1 / (np.where(ok, S, 1.0) * sq)
    vega = c * np.where(ok, S, 1.0) * n1 * np.sqrt(T_)
    vanna = -c * n1 * d2 / s_
    charm_c = q * c * _ncdf(d1) - c * n1 * (2.0 * (r - q) * T_ - d2 * sq) / (2.0 * T_ * sq)
    charm = np.where(call, charm_c, charm_c - q * c)
    vomma = vega * d1 * d2 / s_
    speed = -gamma / np.where(ok, S, 1.0) * (1.0 + d1 / sq)
    zomma = gamma * (d1 * d2 - 1.0) / s_
    out = dict(delta=delta, gamma=gamma, vega=vega, vanna=vanna, charm=charm, vomma=vomma, speed=speed, zomma=zomma)
    return {k: np.where(ok, v, np.nan) for k, v in out.items()}


# ===================================================================== D5 exposures
def side_sign(cp) -> np.ndarray:
    """House convention: calls +1, puts -1 (an assumption about who holds what - 'modeled', not observed)."""
    return np.asarray([1.0 if str(x).upper().startswith("C") else -1.0 for x in np.atleast_1d(cp)])


def weight(oi, volume, basis: str = "activity") -> np.ndarray:
    """D5 weights. 'activity' = prior-close OI + today's volume (the map's official basis, labelled a proxy);
    'oi' = prior-close OI only (comparison series)."""
    oi = np.nan_to_num(np.asarray(oi, float))
    if basis == "oi":
        return oi
    if basis != "activity":
        raise ValueError(f"unknown basis {basis!r}")
    return oi + np.nan_to_num(np.asarray(volume, float))


def exposures(S, g: dict, w, cp, mult=DEFAULT_MULTIPLIER) -> dict[str, float]:
    """D5 totals in $bn. GEX per 1% move, VEX per +1 vol point, CHEX per calendar day; plus D14/D15 exposures:
    VOLGA $bn per (1 vol pt)^2 (no 1/2 Taylor factor; halve it for the second-order value change),
    dGEX per 1% = 0.01/1e9 * sum s w M (S^3 speed + 2 S^2 gamma) * 0.01 (the S^2 normalisation moves too)."""
    s = side_sign(cp) * np.asarray(w, float) * np.asarray(mult, float)
    S = float(S)

    def tot(x):
        return float(np.nansum(s * x))

    return {
        "gex": tot(g["gamma"]) * S * S * 0.01 / BN,
        "vex": tot(g["vanna"]) * S * 0.01 / BN,
        "chex": tot(g["charm"]) * S / 365.0 / BN,
        "volga": tot(g["vomma"]) * 0.01 * 0.01 / BN,
        "dgex_1pct": tot(S ** 3 * g["speed"] + 2.0 * S * S * g["gamma"]) * 0.01 * 0.01 / BN,
    }


# ===================================================================== D6 flip engine
@dataclass
class Book:
    """One book of contracts for the flip engine (arrays of equal length)."""

    K: np.ndarray
    T: np.ndarray            # years to settlement (D1)
    iv: np.ndarray           # each leg's own IV (D3-gated)
    cp: Sequence[str]
    w: np.ndarray            # D5 weight
    F: np.ndarray            # forward per contract (its expiry's parity forward)
    r: np.ndarray            # rate per contract
    S: float                 # spot the forwards were taken at
    mult: float = DEFAULT_MULTIPLIER

    @classmethod
    def build(cls, K, T, iv, cp, w, F, r, S, mult=DEFAULT_MULTIPLIER) -> "Book":
        a = [np.asarray(x, float) for x in (K, T, iv, w, F, r)]
        keep = np.isfinite(a[0]) & np.isfinite(a[1]) & (a[1] > 0) & np.isfinite(a[2]) & (a[2] > 0)
        cp = np.asarray(list(cp))
        return cls(a[0][keep], a[1][keep], a[2][keep], list(cp[keep]), a[3][keep], a[4][keep], a[5][keep],
                   float(S), mult)


def gex_at(book: Book, P: float | np.ndarray, kind: str = "gamma", chunk: int = 64) -> np.ndarray:
    """Net exposure of ``kind`` ('gamma' -> GEX $bn/1%, 'vanna' -> VEX) with spot moved to P (sticky strike: each
    leg keeps its IV; carry fixed: F(P) = P F / S). Same formulas as ``greeks`` (gamma = c n(d1)/(P s sqrt T),
    vanna = -c n(d1) d2 / s), evaluated for many prices at once (prices x contracts, in chunks)."""
    P = np.atleast_1d(np.asarray(P, float))
    out = np.empty(len(P))
    if not len(book.K):
        out[:] = 0.0
        return out
    s = side_sign(book.cp) * book.w * book.mult
    sq = book.iv * np.sqrt(book.T)
    lnFK = np.log(book.F / book.S / book.K)                      # ln(F(P)/K) = ln P + lnFK
    c = (book.F / book.S) * np.exp(-book.r * book.T)              # carry: F(P) e^-rT / P, fixed
    for i in range(0, len(P), chunk):
        p = P[i:i + chunk][:, None]
        d1 = (np.log(p) + lnFK + 0.5 * sq * sq) / sq
        n1 = np.exp(-0.5 * d1 * d1) / SQ2PI
        if kind == "gamma":
            x = (s * c * n1 / (p * sq)).sum(axis=1)
            out[i:i + chunk] = x * P[i:i + chunk] ** 2 * 0.01 / BN
        elif kind == "vanna":
            x = (s * (-c * n1 * (d1 - sq) / book.iv)).sum(axis=1)
            out[i:i + chunk] = x * P[i:i + chunk] * 0.01 / BN
        else:
            raise ValueError(kind)
    return out


@dataclass
class Crossing:
    price: float                 # official: strike-step grid + straight-line interpolation
    fine: float | None = None    # fine-grid crossing nearest the official one
    brent: float | None = None   # Brent root inside the fine bracket
    converged: bool = False
    dist_pts: float = 0.0
    dist_em: float = 0.0
    slope: float = 0.0           # $bn per point at the crossing (central difference)
    gross: float = 0.0           # sum |exposure| of the book near the crossing (diagnostic)
    edge: bool = False           # strikes do not reach 1.5 EM beyond it -> "edge, not trusted"
    in_window: bool = False


@dataclass
class FlipResult:
    kind: str
    spot: float
    em: float
    window: tuple[float, float]
    official: Crossing | None
    crossings: list[Crossing] = field(default_factory=list)
    zone: bool = False           # another crossing within 1% of the official one
    note: str = ""


def _linear_roots(P: np.ndarray, G: np.ndarray) -> list[float]:
    out = []
    for i in range(len(P) - 1):
        g1, g2 = G[i], G[i + 1]
        if not (np.isfinite(g1) and np.isfinite(g2)):
            continue
        if g1 == 0.0:
            out.append(float(P[i]))
        elif g1 * g2 < 0:
            out.append(float(P[i] - g1 * (P[i + 1] - P[i]) / (g2 - g1)))
    if len(G) and G[-1] == 0.0:
        out.append(float(P[-1]))
    return out


def flip_scan(book: Book, step: float, em: float, kind: str = "gamma", n_em: float = 3.0,
              fine_step: float | None = None, edge_buffer_em: float = 1.5, slope_h: float | None = None,
              reach: float | None = None) -> FlipResult:
    """D6 / plan section 7 (v4 5.2-5.4). Official crossing = nearest to spot inside S +- n_em x EM, found on the
    strike-step grid with straight-line interpolation (the map's method). Fine grid and Brent are diagnostics only
    (stored, never silently promoted). No crossing in the window -> official None ("NO FLIP") and the farther
    crossings are still listed. Ties -> the lower price. ``reach`` (share of S) only limits how far the far crossings are
    looked for (2026-12-20: a full chain has strikes from 200 to 12,000); the house window itself is never cut."""
    S = book.S
    lo, hi = S - n_em * em, S + n_em * em
    if len(book.K) == 0 or not (em > 0):
        return FlipResult(kind, S, em, (lo, hi), None, [], False, "empty book")
    kmin, kmax = float(np.min(book.K)), float(np.max(book.K))
    g_lo, g_hi = min(lo, kmin), max(hi, kmax)
    if reach is not None:
        g_lo, g_hi = max(g_lo, min(lo, S * (1 - reach))), min(g_hi, max(hi, S * (1 + reach)))
    P = np.arange(math.floor(g_lo / step) * step, math.ceil(g_hi / step) * step + step / 2, step)
    G = gex_at(book, P, kind)
    roots = _linear_roots(P, G)
    fine_step = fine_step or step / 5.0
    slope_h = slope_h or step / 2.0
    out = []
    for x in roots:
        c = Crossing(price=x, dist_pts=abs(x - S), dist_em=abs(x - S) / em, in_window=lo <= x <= hi)
        a, b = x - step, x + step
        Pf = np.arange(a, b + fine_step / 2, fine_step)
        Gf = gex_at(book, Pf, kind)
        fr = _linear_roots(Pf, Gf)
        if fr:
            c.fine = min(fr, key=lambda y: abs(y - x))
            j = int(np.searchsorted(Pf, c.fine))
            j = max(1, min(j, len(Pf) - 1))
            pa, pb = float(Pf[j - 1]), float(Pf[j])
            fa, fb = gex_at(book, [pa, pb], kind)
            if fa == 0.0:
                c.brent, c.converged = pa, True
            elif fa * fb < 0:
                try:
                    from scipy.optimize import brentq

                    c.brent = float(brentq(lambda p: float(gex_at(book, p, kind)[0]), pa, pb, xtol=0.01))
                    c.converged = True
                except Exception:
                    c.converged = False
        gp, gm = gex_at(book, [x + slope_h, x - slope_h], kind)
        c.slope = float((gp - gm) / (2 * slope_h))
        c.gross = float(np.nanmax(np.abs(Gf))) if len(Gf) else 0.0
        c.edge = not (kmin <= x - edge_buffer_em * em and kmax >= x + edge_buffer_em * em)
        out.append(c)
    inside = [c for c in out if c.in_window]
    official = min(inside, key=lambda c: (round(c.dist_pts, 6), c.price)) if inside else None
    zone = bool(official and any(c is not official and abs(c.price - official.price) <= 0.01 * S for c in inside))
    return FlipResult(kind, S, em, (lo, hi), official, out, zone, "" if official else "NO FLIP inside the window")


def max_abs_level(book: Book, step: float, em: float, n_em: float = 3.0) -> dict[str, float | None]:
    """D17 'max gamma level' (renamed from peak/pin - not a pin until a test shows price clusters there)."""
    S = book.S
    P = np.arange(math.floor((S - n_em * em) / step) * step, math.ceil((S + n_em * em) / step) * step + step / 2, step)
    if not len(P) or not len(book.K):
        return {"max_pos": None, "max_neg": None, "max_abs": None}
    G = gex_at(book, P, "gamma")
    return {"max_pos": float(P[int(np.nanargmax(G))]) if np.nanmax(G) > 0 else None,
            "max_neg": float(P[int(np.nanargmin(G))]) if np.nanmin(G) < 0 else None,
            "max_abs": float(P[int(np.nanargmax(np.abs(G)))])}


# ===================================================================== D7 walls
def walls(strike, cp, oi, volume, gamma, S, mult=DEFAULT_MULTIPLIER, expiry=None,
          basis: str = "oi") -> dict[str, dict]:
    """D7 (Mithil 12/12). THE wall rule lives in ``trading_intel/greeks/wall_def.py`` (its owner since 12/11, used by
    get_walls, exposure, compute_walls, compass, focus, skew walls, wall conviction, EM-break, oi_chain_daily SQL);
    this is the array form of it. Official = raw OI (Mithil 12/21; volume counts only in the live 0DTE book); beside it the matched same-strike call/put OI
    view (a sensitivity view, NOT proof of boxes). Call wall at/above spot, put wall at/below, each side on its own."""
    from trading_intel.greeks import wall_def

    k = np.asarray(strike, float)
    oi = np.nan_to_num(np.asarray(oi, float))
    vol = np.nan_to_num(np.asarray(volume, float))
    g = np.nan_to_num(np.asarray(gamma, float))
    exps = list(expiry) if expiry is not None else [None] * len(k)
    raw = [wall_def.Raw(e, kk, c, gg * o, o, v, gg) for e, kk, c, o, v, gg in zip(exps, k, cp, oi, vol, g)]
    res = wall_def.walls_from_rows(raw, spot=S, basis=basis)
    mv = res.get("matched_view") or {}
    return {"official": {"call_wall": res["call_wall"], "put_wall": res["put_wall"]},
            "matched_removed": {"call_wall": mv.get("call_wall"), "put_wall": mv.get("put_wall")},
            "basis": wall_def.BASES[basis], "alt": wall_def.ALT}


# ===================================================================== D8 ATM IV / horizon IV
def atm_iv_at_forward(strikes, call_iv, put_iv, F: float) -> float | None:
    """D8. Interpolate the call and put IV at K = F (straight line between the two strikes around F) and average
    the pair (bigship 12/11: pair average). One expiry only - never mixes expiries."""
    k = np.asarray(strikes, float)
    out = []
    for iv in (np.asarray(call_iv, float), np.asarray(put_iv, float)):
        ok = np.isfinite(iv) & (iv > 0)
        if ok.sum() < 2:
            continue
        kk, vv = k[ok], iv[ok]
        o = np.argsort(kk)
        kk, vv = kk[o], vv[o]
        if F < kk[0] or F > kk[-1]:
            continue
        out.append(float(np.interp(F, kk, vv)))
    return float(np.mean(out)) if out else None


def iv_at_horizon(T_h: float, terms: Iterable[tuple[float, float]], max_gap: float = 7 / 365.0
                  ) -> tuple[float | None, str]:
    """D8 / plan 5.1. ATM IV at horizon T_h by total variance w = iv^2 T, straight line in T between the two
    expiries around it. Not bracketed -> the nearest expiry within ``max_gap`` labelled 'near'; else None.
    Never extrapolates."""
    pts = sorted((float(t), float(v)) for t, v in terms if t and v and t > 0 and 0.02 <= v <= 2.0)
    if len(pts) >= 3:   # 2026-12-12 retro test: a broken vendor IV on one far expiry (12/01 08:35 book) blew the
        med = float(np.median([v for _, v in pts]))          # window to +-1,498 pts - drop term points 2.5x off
        pts = [(t, v) for t, v in pts if med / 2.5 <= v <= med * 2.5]
    if not pts:
        return None, "none"
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t0 <= T_h <= t1:
            w = v0 * v0 * t0 + (v1 * v1 * t1 - v0 * v0 * t0) * (T_h - t0) / (t1 - t0)
            return math.sqrt(max(w, 0.0) / T_h), "interp"
    t, v = min(pts, key=lambda p: abs(p[0] - T_h))
    if abs(t - T_h) <= max_gap:
        return v, "near"
    return None, "not bracketed"


# ===================================================================== D9 realized vol
def realized_vol(closes: Sequence[float], n: int) -> float | None:
    """D9. Sample stdev of the last ``n`` daily log returns x sqrt(252), decimal (0.15 = 15%)."""
    c = np.asarray([x for x in closes if x and x > 0], float)
    if len(c) < n + 1:
        return None
    r = np.diff(np.log(c[-(n + 1):]))
    return float(np.std(r, ddof=1) * math.sqrt(TRADING_DAYS))


# ===================================================================== D10 books
def monthly_expiry(d: date) -> date:
    """Third Friday of d's month, rolled back a day if it is a holiday; if already past, next month's."""
    def third_friday(y, m):
        x = date(y, m, 15)
        x += timedelta(days=(4 - x.weekday()) % 7)
        while not is_trading_session(x):
            x -= timedelta(days=1)
        return x

    tf = third_friday(d.year, d.month)
    if tf < d:
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        tf = third_friday(y, m)
    return tf


def week_end(d: date) -> date:
    """Last trading day of d's week (Friday, or earlier on a holiday week)."""
    x = d + timedelta(days=(4 - d.weekday()) % 7) if d.weekday() <= 4 else d + timedelta(days=(11 - d.weekday()))
    while not is_trading_session(x):
        x -= timedelta(days=1)
    return x


def book_expiries(expiries: Iterable[tuple[date, str]], asof: datetime, book: str) -> list[tuple[date, str]]:
    """D10 (Mithil 12/12): '0dte' next unsettled expiry; 'next' the one after; 'week' every expiry through this
    week's last trading day (on that day = 0dte - show one line); 'month' through the monthly expiry; 'all'."""
    live = sorted({(e, f) for e, f in expiries if years_to_settlement(e, asof, f) is not None})
    if not live:
        return []
    if book == "0dte":
        return live[:1]
    if book == "next":
        return live[1:2]
    if book == "all":
        return live
    today = asof.date()
    if book == "week":
        end = week_end(today)
    elif book == "month":
        end = monthly_expiry(today)
    else:
        raise ValueError(f"unknown book {book!r}")
    got = [x for x in live if x[0] <= end]
    return got or live[:1]


# ===================================================================== D12 expected move
def expected_move(S: float, iv_h: float, n_sessions: float) -> float:
    """D12. One expected move to the book's horizon: S x IV_H x sqrt(N / 252), N in trading sessions."""
    return float(S * iv_h * math.sqrt(max(n_sessions, 0.0) / TRADING_DAYS))


# ===================================================================== D2 loader (the ONE place the rate is read)
CURVE_SERIES = (("DGS1MO", 1 / 12), ("DTB3", 0.25), ("DGS6MO", 0.5), ("DGS1", 1.0))
LAST_RESORT = RateCurve(((0.25, 0.0375),), "none stored - house constant 3.75%", None, True)


def load_rate_curve(session, asof: date) -> RateCurve:
    """D2 (Mithil 12/12: 'Switch to live and if real data is missing use last store value till live number is
    back'). Newest FRED value per series with available_date <= asof; if today's is missing the last stored one is
    used and the curve says so (fallback=True when its date is older than 5 days)."""
    from sqlalchemy import text

    pts, newest = [], None
    for sid, yrs in CURVE_SERIES:
        row = session.execute(text(
            "SELECT date, value FROM macro_series WHERE series_id = :s AND COALESCE(available_date, date) <= :d "
            "ORDER BY date DESC LIMIT 1"), {"s": sid, "d": asof}).first()
        if row is None or row[1] is None:
            continue
        d = row[0] if isinstance(row[0], date) else date.fromisoformat(str(row[0])[:10])
        pts.append((yrs, float(row[1]) / 100.0))
        newest = d if newest is None or d > newest else newest
    if not pts:
        return LAST_RESORT
    old = newest is None or (asof - newest).days > 5
    return RateCurve(tuple(pts), "FRED " + ",".join(s for s, _ in CURVE_SERIES), newest, old)


# ===================================================================== D19 units + time of day (2026-12-13)
# Mithil 12/13 15:12: "make sure we create a standard definition so once we change our mind we can change at one
# place only"; 15:15 "var clock, remove that button in test and make it on by default". The cockpit pages get these
# through scripts/cvxmap/house_consts.js, generated from this block by scripts/cvxmap/gen_house_consts.py (a test
# fails when the file is stale). No other file may write these numbers (tests/greeks/test_house_consts.py).
CHARM_UNIT_INTRADAY_MIN = 5.0        # every intraday charm number: dealer delta per 5 minutes (the MAP's unit)
CHARM_UNIT_DAILY_DAYS = 1.0          # stored daily totals only (CHEX per calendar day)
VANNA_UNIT_VOL_PTS = 1.0             # vanna: delta change per 1 IV point
LAST_SMOOTH_COLUMN = (time(15, 45), time(15, 50))   # "into the close" read: not the 16:00 edge
VAR_CLOCK = {"open_min": 570, "session_min": 390, "open_amp": 1.5, "open_tau": 30.0, "close_amp": 1.0,
             "close_tau": 45.0}
VAR_CLOCK_ON = {"test": True, "main": True}   # 2026-12-14 clean-up: main cockpit too (Mithil 12/13 18:48)


# ===================================================================== D20 correlation direction (2026-12-14)
# Mithil 12/14 12:40 (cockpit clean-up): "High corr = risk (red)" everywhere. Implied correlation (COR1M / COR3M) high =
# stocks moving together = stress; one rule for the VIX regime board (scripts/cvxmap/vixdash.py), the variance stack,
# the Correlation Fuse and the Risk page.
CORR_HIGH_IS_RISK = True


def var_clock_weight(minute_of_day: float) -> float:
    """D19. How busy the market is at this minute vs lunch (= 1): w = 1 + 1.5 e^(-x/30) + e^(-(390-x)/45), x =
    minutes after 09:30 (clamped to the session). Outside the session 1."""
    v = VAR_CLOCK
    m = float(minute_of_day)
    if m < v["open_min"]:
        return 1.0
    x = max(0.0, min(v["session_min"], m - v["open_min"]))
    return 1.0 + v["open_amp"] * math.exp(-x / v["open_tau"]) + v["close_amp"] * math.exp(
        -(v["session_min"] - x) / v["close_tau"])


def charm_per_unit(charm_per_year, unit: str = "intraday"):
    """D19. Per-year charm (D4) -> the house unit: 'intraday' = per 5 minutes, 'daily' = per calendar day."""
    c = np.asarray(charm_per_year, float)
    if unit == "intraday":
        return c * CHARM_UNIT_INTRADAY_MIN / MIN_PER_YEAR
    if unit == "daily":
        return c * CHARM_UNIT_DAILY_DAYS / 365.0
    raise ValueError(f"unknown charm unit {unit!r}")


def house_consts() -> dict:
    """D19 constants for the pages (scripts/cvxmap/house_consts.js)."""
    a, b = LAST_SMOOTH_COLUMN
    return {"CHARM_UNIT_INTRADAY_MIN": CHARM_UNIT_INTRADAY_MIN, "CHARM_UNIT_DAILY_DAYS": CHARM_UNIT_DAILY_DAYS,
            "VANNA_UNIT_VOL_PTS": VANNA_UNIT_VOL_PTS, "LAST_SMOOTH_FROM_MIN": a.hour * 60 + a.minute,
            "LAST_SMOOTH_TO_MIN": b.hour * 60 + b.minute, "VAR_CLOCK": dict(VAR_CLOCK),
            "VAR_CLOCK_ON": dict(VAR_CLOCK_ON), "MIN_PER_YEAR": MIN_PER_YEAR, "CORR_HIGH_IS_RISK": CORR_HIGH_IS_RISK}


__all__ = [n for n in dir() if not n.startswith("_") and n not in ("annotations", "math", "np")]
_ = (EARLY_CLOSE,)
