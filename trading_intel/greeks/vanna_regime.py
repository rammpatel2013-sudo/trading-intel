"""vanna_regime.py - 2026-12-20, Claude for Mithil. The SPX "vanna regime" numbers for one options book.

Mithil 12/20 04:47-05:12: rebuild the V11 vanna_regime_report view from OUR data, then "yes to all recommendations ...
as long as u follow rules of how we collect and store and pull data". So the numbers are worked out ONCE here, stored
in sd_levels (sd_live.py every minute on book 'all'; the 08:35 book once a day as book 'am835',
trading_intel/scheduler/jobs/vanna_regime_am.py), and every page reads them back from sd_levels.

Pure maths only (no DB, no clock): legs in -> numbers out. Greeks and exposures are the house definitions
(defs.greeks D4, defs.exposures D5, defs.atm_iv_at_forward / iv_at_horizon D8); naive sign (calls +, puts -, a
modeled assumption, not observed inventory). Weight = open interest only, the same as the near-dated vanna read on the
Stock page (vanna_near.py), so a contract counts the same everywhere. "Near" = settles 1-8 calendar days after the
session (vanna_near.NEAR_MIN_DAYS / NEAR_MAX_DAYS - one definition); "all" = every leg handed in.

Units (house): VEX $bn of dealer delta per +1 IV point; CHEX $bn per calendar day (D19 stored-daily unit); GEX $bn per
1% move (calls and puts each shown as a size, both positive); *_oi = $ per near contract; IVs as decimals.
Descriptor only (FlashAlpha rule 4): never an alert by itself.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import date, datetime

import numpy as np

from trading_intel.greeks import defs as D
from trading_intel.greeks.vanna_near import NEAR_MAX_DAYS, NEAR_MIN_DAYS

# the sd_levels columns this module fills (migration 0116) - one list, used by the writers and the page loader
COLS: tuple[str, ...] = (
    "vex_near_bn", "vex_all_bn", "vex_near_oi",
    "vex_c_near_bn", "vex_p_near_bn", "vex_c_all_bn", "vex_p_all_bn",
    "chex_near_bn", "chex_all_bn", "chex_near_oi",
    "chex_c_near_bn", "chex_p_near_bn", "chex_c_all_bn", "chex_p_all_bn",
    "gex_calls_bn", "gex_puts_bn", "oi_near", "oi_all", "iv_7d", "iv_30d",
)
AM_BOOK = "am835"           # sd_levels book of the 08:35 morning book row (ts = session day 08:35)
LIVE_BOOK = "all"           # sd_levels book whose rows carry the live numbers (sd_live, every minute)
IV_LO, IV_HI = 0.005, 6.0   # outside = a broken vendor IV -> no greek (D3)
IV_7D, IV_30D = 7 / 365.0, 30 / 365.0

# "all three at a bottom" (Mithil 12/20 05:01: "when it hit bottom in all three, then downturn is over").
# Each line divided by its own highest value of the last BOTTOM_WINDOW sessions (0 = zero, 1 = that high); all three
# at or under BOTTOM_SHARE on the same morning = a bottom morning. First look on our 08:35 books (7/28-12/18, these
# exact maths): it marked 11/20 (the low, +6.3% in 5 sessions), 11/23 and 12/11 (two sessions early; the low came
# 12/15); 12/17 just missed (NVE total at 0.36). 2 episodes in one regime, NOT a tested signal. Page only (rule 4).
BOTTOM_LINES = ("vex_near_bn", "vex_all_bn", "vex_near_oi")
BOTTOM_WINDOW = 20
BOTTOM_SHARE = 0.35


def _f(x) -> float | None:  # noqa: ANN001
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def legs_to_arrays(legs: Iterable[dict], S: float, asof: datetime, curve: D.RateCurve) -> dict | None:
    """Legs in the sd_live / book30 form ({e: date, fam: 'AM'|'PM', k, cOI, pOI, cIV, pIV}; IV as a decimal) -> one
    row per contract side with its own clock (D1), rate (D2) and forward S e^rT (no mids here, labelled like book30).
    Sides with no OI or no valid own IV are dropped (D3)."""
    K, T, IV, CP, W, E, F, R = [], [], [], [], [], [], [], []
    for g in legs:
        e = g.get("e")
        if not isinstance(e, date):
            continue
        t = D.years_to_settlement(e, asof, g.get("fam") or "PM")
        if t is None or t <= 0:
            continue
        r = curve.rate(t)
        for side in ("C", "P"):
            p = "c" if side == "C" else "p"
            oi, iv = _f(g.get(p + "OI")), _f(g.get(p + "IV"))
            if oi is None or oi <= 0 or iv is None or not (IV_LO < iv < IV_HI):
                continue
            K.append(float(g["k"])), T.append(t), IV.append(iv), CP.append(side), W.append(oi), E.append(e)
            F.append(S * math.exp(r * t)), R.append(r)
    if not K:
        return None
    return {"K": np.asarray(K), "T": np.asarray(T), "IV": np.asarray(IV), "CP": np.asarray(CP), "W": np.asarray(W),
            "E": E, "F": np.asarray(F), "R": np.asarray(R)}


def _atm_terms(a: dict) -> list[tuple[float, float]]:
    """(years, ATM IV at the forward) per expiry clock (D8), from the call / put IVs of that expiry only.
    One pass to group (O(n)); a strike missing one side gets NaN for it."""
    by: dict[float, dict[float, list]] = {}
    fwd: dict[float, float] = {}
    for t, k, cp, iv, f in zip(np.round(a["T"], 8), a["K"], a["CP"], a["IV"], a["F"]):
        row = by.setdefault(float(t), {}).setdefault(float(k), [np.nan, np.nan])
        row[0 if cp == "C" else 1] = float(iv)
        fwd.setdefault(float(t), float(f))
    out = []
    for t, rows in by.items():
        if len(rows) < 2:
            continue
        ks = sorted(rows)
        atm = D.atm_iv_at_forward(ks, [rows[k][0] for k in ks], [rows[k][1] for k in ks], fwd[t])
        if atm:
            out.append((t, float(atm)))
    return out


def regime_read(legs: Sequence[dict], S: float, asof: datetime, curve: D.RateCurve,
                mult: float = D.DEFAULT_MULTIPLIER) -> dict | None:
    """One book -> {COLS...} (None where it can't be read) or None when no contract is usable."""
    if not S or S <= 0:
        return None
    a = legs_to_arrays(legs, float(S), asof, curve)
    if a is None:
        return None
    n = len(a["K"])
    g = D.greeks(np.full(n, float(S)), a["K"], a["T"], a["IV"], a["F"], a["R"], a["CP"])
    day = asof.date()
    gap = np.asarray([(e - day).days for e in a["E"]])
    near = (gap >= NEAR_MIN_DAYS) & (gap <= NEAR_MAX_DAYS)
    call, put = a["CP"] == "C", a["CP"] == "P"
    every = np.ones(n, bool)

    def ex(mask: np.ndarray) -> dict:
        if not mask.any():
            return {"gex": 0.0, "vex": 0.0, "chex": 0.0}
        return D.exposures(float(S), {k: v[mask] for k, v in g.items()}, a["W"][mask], a["CP"][mask], mult)

    nr, al = ex(near), ex(every)
    cn, pn, ca, pa = ex(near & call), ex(near & put), ex(every & call), ex(every & put)
    oi_near, oi_all = float(a["W"][near].sum()), float(a["W"].sum())
    terms = _atm_terms(a)
    iv7, _ = D.iv_at_horizon(IV_7D, terms)
    iv30, _ = D.iv_at_horizon(IV_30D, terms)
    per = (lambda bn: bn * D.BN / oi_near) if oi_near > 0 else (lambda bn: None)  # noqa: E731
    out = {
        "vex_near_bn": nr["vex"], "vex_all_bn": al["vex"], "vex_near_oi": per(nr["vex"]),
        "vex_c_near_bn": cn["vex"], "vex_p_near_bn": pn["vex"], "vex_c_all_bn": ca["vex"], "vex_p_all_bn": pa["vex"],
        "chex_near_bn": nr["chex"], "chex_all_bn": al["chex"], "chex_near_oi": per(nr["chex"]),
        "chex_c_near_bn": cn["chex"], "chex_p_near_bn": pn["chex"], "chex_c_all_bn": ca["chex"],
        "chex_p_all_bn": pa["chex"],
        "gex_calls_bn": ca["gex"], "gex_puts_bn": -pa["gex"],          # puts carry the minus sign: show the size
        "oi_near": oi_near, "oi_all": oi_all, "iv_7d": iv7, "iv_30d": iv30,
    }
    return {k: (None if v is None or not math.isfinite(v) else round(float(v), 6)) for k, v in out.items()}


def bottom_marks(rows: Sequence[dict], window: int = BOTTOM_WINDOW, share: float = BOTTOM_SHARE) -> list[dict]:
    """Morning rows (oldest first, each with the BOTTOM_LINES keys) -> per row {"shares": [three shares of the own
    window high] or None, "bottom": bool}. A share needs ``window`` rows of history (incl. the row) and a positive
    high; anything missing -> no mark."""
    out = []
    for i in range(len(rows)):
        if i + 1 < window:
            out.append({"shares": None, "bottom": False})
            continue
        sh = []
        for k in BOTTOM_LINES:
            v = _f(rows[i].get(k))
            hist = [x for x in (_f(r.get(k)) for r in rows[i + 1 - window:i + 1]) if x is not None]
            hi = max(hist) if hist else None
            sh.append(None if v is None or not hi or hi <= 0 else round(v / hi, 3))
        ok = all(s is not None for s in sh)
        out.append({"shares": sh if ok else None, "bottom": bool(ok and all(s <= share for s in sh))})
    return out
