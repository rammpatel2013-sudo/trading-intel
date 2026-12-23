"""THE implied-vol and skew calculation (D8 / D21) - created 2026-12-22.

Mithil 12/22: "pull data from source, store, compute and pull from that single source wherever we needed". The 12/22
audit (claude/iv-rv-skew-audit-20261222.md) found seven stored "30-day IVs" that disagreed and two skew tables with the
wrong sign on a third of the rows. Two causes: a vendor IV column whose call and put disagree at the same strike, and
short-dated expiries passed off as 30 days. So this module never reads a vendor IV:

    price      mid of a clean bid / ask only (D3 quote gate + a real bid)
    forward    call minus put at the five strikes nearest the money, per expiry and settlement (AM / PM)
    IV         solved from the OUT-of-the-money mid at each strike (puts below the forward, calls above)
    at 25 delta   each wing read at |delta| 0.25 of its own IVs; a wing that does not reach 0.25 is blank
    30 / 60 / 90  straight line in total variance between the two expiries around the tenor (D8 ``iv_at_horizon``);
                  no expiry within a week of it -> blank with a reason, never a nearer expiry under its name
    skew       25-delta put IV minus 25-delta call IV, decimal (house sign: high = puts dear)

Pure: rows in, numbers out. No DB, no clock. The job is scheduler/jobs/house_vol.py, the owner table compass_daily.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np

from trading_intel.greeks import defs as D  # noqa: N812
from trading_intel.market.clean_book import implied_vol, parity_forward

TENORS = (30, 60, 90)
WING = 0.25
MIN_DTE = 2                # an expiry one day out is all event and rounding; it can never bracket 30 days anyway
MAX_DTE = 200
MIN_SIDE = 3               # OTM strikes needed on each side of the forward
MAX_PARITY = 0.01          # the five forward estimates must agree within 1% of the forward
MAX_REL_WIDTH = 0.5
IV_LO, IV_HI = 0.02, 4.0


@dataclass(frozen=True)
class Expiry:
    """One expiry's read (vols decimal). ``why`` is empty when usable."""
    expiry: date
    am: bool
    t: float
    forward: float | None = None
    atm: float | None = None
    p25: float | None = None
    c25: float | None = None
    n: int = 0
    why: str = ""
    strikes: np.ndarray = field(default_factory=lambda: np.array([]), compare=False, repr=False)
    ivs: np.ndarray = field(default_factory=lambda: np.array([]), compare=False, repr=False)


def clean_mid(bid: Any, ask: Any) -> float | None:  # noqa: ANN401
    """Mid of a usable quote: a real bid, not crossed, no wider than half its price."""
    if bid is None or ask is None:
        return None
    b, a = float(bid), float(ask)
    if not (b > 0 and a >= b):
        return None
    m = 0.5 * (a + b)
    return m if m >= 0.02 and (a - b) <= max(0.05, MAX_REL_WIDTH * m) else None


def _delta(ks: np.ndarray, iv: np.ndarray, f: float, t: float, cp: str) -> np.ndarray:
    """Forward delta from THE greeks function (D4) - no private Black-Scholes here."""
    return np.asarray(D.greeks(f, ks, t, iv, f, 0.0, np.full(len(ks), cp))["delta"], float)


def _at_delta(absdelta: np.ndarray, iv: np.ndarray, at: float = WING) -> float | None:
    """IV at |delta| = ``at``; None unless strikes sit on both sides of it (never extrapolated)."""
    if len(iv) < 2:
        return None
    o = np.argsort(absdelta)
    x, y = absdelta[o], iv[o]
    return float(np.interp(at, x, y)) if x[0] <= at <= x[-1] else None


def read_expiry(rows: Iterable[Mapping[str, Any]], expiry: date, am: bool, asof: datetime, rate: float = 0.0) -> Expiry:
    """rows: strike, cp, bid, ask of ONE expiry and settlement."""
    t = D.years_to_settlement(expiry, asof, "AM" if am else "PM")
    if t is None or t <= 0:
        return Expiry(expiry, am, 0.0, why="settled")
    grow = math.exp(rate * t)
    mids: dict[tuple[float, str], float] = {}
    for r in rows:
        m = clean_mid(r.get("bid"), r.get("ask"))
        if m is not None:
            mids[(float(r["strike"]), str(r["cp"]).upper()[:1])] = m * grow      # forward value of the price
    f, spread = parity_forward(mids)
    if f is None or f <= 0:
        return Expiry(expiry, am, t, n=len(mids), why="no forward")
    if (spread or 0.0) > MAX_PARITY * f:
        return Expiry(expiry, am, t, forward=f, n=len(mids), why="call and put prices disagree")
    side: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for cp in ("P", "C"):
        ks = np.array(sorted(k for (k, c) in mids if c == cp and (k <= f if cp == "P" else k >= f)), float)
        if not len(ks):
            return Expiry(expiry, am, t, forward=f, n=len(mids), why="one side has no prices")
        iv = implied_vol(f, ks, np.array([mids[(k, cp)] for k in ks]), t, np.full(len(ks), cp == "C"))
        ok = np.isfinite(iv) & (iv > IV_LO) & (iv < IV_HI)
        ks, iv = ks[ok], iv[ok]
        if len(ks) < MIN_SIDE:
            return Expiry(expiry, am, t, forward=f, n=len(mids), why="too few strikes")
        side[cp] = (ks, iv, np.abs(_delta(ks, iv, f, t, cp)))
    pk, pv, pd_ = side["P"]
    ck, cv, cd = side["C"]
    if pk[-1] < 0.93 * f or ck[0] > 1.07 * f:
        return Expiry(expiry, am, t, forward=f, n=len(mids), why="no strike near the money")
    # at the money: straight line in strike between the nearest put below and the nearest call above the forward
    atm = float(pv[-1]) if ck[0] <= pk[-1] else float(np.interp(f, [pk[-1], ck[0]], [pv[-1], cv[0]]))
    if ck[0] <= pk[-1]:
        atm = 0.5 * (float(pv[-1]) + float(cv[0]))
    k_all, v_all = np.concatenate([pk, ck[ck > pk[-1]]]), np.concatenate([pv, cv[ck > pk[-1]]])
    return Expiry(expiry, am, t, f, atm, _at_delta(pd_, pv), _at_delta(cd, cv), len(mids), strikes=k_all, ivs=v_all)


def read_chain(rows: Iterable[Mapping[str, Any]], asof: datetime, curve: D.RateCurve | None = None) -> list[Expiry]:
    """rows: expiry, strike, cp, bid, ask, am (AM-settled?). One read per expiry and settlement, nearest first."""
    by: dict[tuple[date, bool], list] = {}
    for r in rows:
        dte = (r["expiry"] - asof.date()).days
        if MIN_DTE <= dte <= MAX_DTE:
            by.setdefault((r["expiry"], bool(r.get("am"))), []).append(r)
    out = []
    for (e, am), g in sorted(by.items()):
        t = (e - asof.date()).days / 365.0
        out.append(read_expiry(g, e, am, asof, D.rate_for(t, curve) if curve is not None else 0.0))
    return out


def one_per_date(exps: Iterable[Expiry]) -> list[Expiry]:
    """Usable expiries, nearest first. AM and PM contracts can share a date: the one with more prices is kept, so a
    tenor never averages two clocks."""
    best: dict[date, Expiry] = {}
    for x in exps:
        if not x.why and (x.expiry not in best or x.n > best[x.expiry].n):
            best[x.expiry] = x
    return sorted(best.values(), key=lambda x: x.t)


def solved_rows(exps: Iterable[Expiry]) -> list[dict[str, Any]]:
    """The chain again with OUR IV and delta: one call and one put per strike sharing that strike's IV (a call and a
    put at one strike have one volatility). Shaped for greeks.surface.build_delta_surface, so every stored surface
    (tenor table, delta grid, index skew, stock skew) is the same calculation."""
    out = []
    for x in one_per_date(exps):
        for cp in ("C", "P"):
            for k, v, dl in zip(x.strikes, x.ivs, _delta(x.strikes, x.ivs, float(x.forward), x.t, cp), strict=True):
                out.append({"expiry": x.expiry, "expiration": x.expiry, "strike": float(k), "cp": cp, "opt_kind": cp,
                            "iv": float(v), "delta": float(dl)})
    return out


def summary(exps: Iterable[Expiry], tenors: Iterable[int] = TENORS) -> dict[str, Any]:
    """Constant-maturity numbers: iv30 / iv60 / iv90, put25_N, call25_N, skew25_N and ``why`` {field: reason}."""
    exps = list(exps)
    use = one_per_date(exps)
    out: dict[str, Any] = {"n_exp": len(use), "why": {}}
    for n in tenors:
        h = n / 365.0
        iv, how = D.iv_at_horizon(h, [(x.t, x.atm) for x in use])
        p, hp = D.iv_at_horizon(h, [(x.t, x.p25) for x in use if x.p25 and x.c25])
        c, _ = D.iv_at_horizon(h, [(x.t, x.c25) for x in use if x.p25 and x.c25])
        out[f"iv{n}"], out[f"put25_{n}"], out[f"call25_{n}"] = iv, p, c
        out[f"skew25_{n}"] = p - c if p is not None and c is not None else None
        if iv is None:
            bad = next((x.why for x in exps if x.why and abs(x.t - h) < 20 / 365.0), "")
            out["why"][f"iv{n}"] = bad or ("no usable expiry" if how == "none" else "no expiry near this date")
        elif p is None or c is None:
            out["why"][f"skew25_{n}"] = "wings do not reach 25 delta" if hp == "none" else "no expiry near this date"
    return out
