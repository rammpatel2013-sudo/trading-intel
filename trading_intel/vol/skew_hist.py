"""One-time skew / IV history at a constant 30 and 60 days, rebuilt from CVForge daily option closes.

Created 2026-12-02 for the skew board (alembic 0088; Mithil 12/01 16:22 "one time history for all. Then build
this"). Same contract maths as the on-demand skew scan (``vol/rr_history.py``: as-traded spot, Black-Scholes IV
per contract, 25- and 50-delta IV by interpolation in delta), widened to every monthly expiry 12-100 days out so
each session gives a term of points; then the same constant-maturity step as the nightly chain bank
(``chain_bank.const_maturity`` for ATM in total variance, ``chain_bank._lin`` for the 25-delta wings) at 30 and 60
days. So a history row and a bank row measure the same thing: skew = 25-delta put IV minus 25-delta call IV
(decimals), IV = at-the-money.

Cost: ~40 contract calls per monthly expiry, ~14 expiries in 13 months -> ~550 calls a name. All HTTP through
``clients.cvforge`` (rule 1). Descriptors only (rule 4).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np

from trading_intel.chain_bank import _lin, const_maturity
from trading_intel.vol.rr_history import (
    MIN_OPTION_PRICE,
    _wing,
    implied_vols,
    monthly_expiries,
    occ,
    short_rate,
    strike_grid_multi,
    strike_steps,
)

DTE_LO, DTE_HI = 12, 100       # monthly expiries used on a session (covers 30 and 60 with a point either side)
GRID_N = 9                     # strikes per step size per side (same as the scan)
TENORS = (30, 60)


def option_root(sym: str) -> str:
    """OCC root for our spelling (BRK.B / BRK/B / BRK-B -> BRKB)."""
    return "".join(ch for ch in sym.upper() if ch.isalnum())


def tasks_for(sym: str, spot_by_day: dict[date, float], start: date) -> list[tuple]:
    """(occ ticker, expiry, 'P'|'C', strike, first day, last day) for every contract the history needs."""
    days = sorted(d for d in spot_by_day if d >= start)
    if not days:
        return []
    root = option_root(sym)
    out: list[tuple] = []
    for e in monthly_expiries(days[0], days[-1]):
        win = [d for d in days if DTE_LO <= (e - d).days <= DTE_HI]
        if not win:
            continue
        smin = min(spot_by_day[d] for d in win)
        smax = max(spot_by_day[d] for d in win)
        steps = strike_steps(smax)
        for k in strike_grid_multi(0.65 * smin, 1.02 * smax, GRID_N, steps):
            out.append((occ(root, e, "P", k), e, "P", k, win[0], win[-1]))
        for k in strike_grid_multi(0.98 * smin, 1.35 * smax, GRID_N, steps):
            out.append((occ(root, e, "C", k), e, "C", k, win[0], win[-1]))
    return out


def atm_iv(s: float, t: float, r: float, puts: list[tuple[float, float]], calls: list[tuple[float, float]]) -> float | None:
    """ATM IV by strike at the price: out-of-the-money puts below, calls above (as the wings use), IV interpolated
    in strike at ``s``; needs a strike on each side within 10% of the price. Pure (tested)."""
    pts: list[tuple[float, float]] = []
    for q, cp, ok in ((puts, "P", lambda k: s * 0.90 <= k <= s), (calls, "C", lambda k: s <= k <= s * 1.10)):
        near = [(k, p) for k, p in q if ok(k)]
        if not near:
            continue
        k = np.array([x[0] for x in near], float)
        v = implied_vols(s, k, t, r, np.array([x[1] for x in near], float), cp)
        pts += [(float(a), float(b)) for a, b in zip(k, v, strict=True) if np.isfinite(b)]
    if not pts:
        return None
    pts.sort()
    ks = np.array([x[0] for x in pts])
    vs = np.array([x[1] for x in pts])
    if not ks[0] <= s <= ks[-1]:
        return None
    return float(np.interp(s, ks, vs))


def rows_from_bars(spot_by_day: dict[date, float], bars: Iterable[tuple]) -> dict[date, dict]:
    """Bars ``(expiry, 'P'|'C', strike, day, close)`` -> {day: {iv30, iv60, skew25, skew25_60, n_exp}}.

    Per session every monthly expiry 12-100 days out that gives both wings is a term point; 30 / 60 days are read
    off those points exactly like the chain bank. A tenor that can't be read is None. Pure (tested).
    """
    by: dict[tuple[date, date], dict[str, list]] = {}
    for e, cp, k, d, c in bars:
        if d in spot_by_day and c is not None and c >= MIN_OPTION_PRICE:
            by.setdefault((d, e), {}).setdefault(cp, []).append((k, c))
    pts: dict[date, list[tuple[float, float, float, float | None]]] = {}
    for (d, e), g in by.items():
        dte = (e - d).days
        if not DTE_LO <= dte <= DTE_HI or "P" not in g or "C" not in g:
            continue
        s, t, r = spot_by_day[d], dte / 365, short_rate(d)
        put, call = _wing(s, t, r, g["P"], "P"), _wing(s, t, r, g["C"], "C")
        if put is None or call is None:
            continue
        atm = atm_iv(s, t, r, g["P"], g["C"])
        if atm is None:                                    # fall back to the wings' 50-delta reads
            atms = [x for x in (put[1], call[1]) if not math.isnan(x)]
            atm = float(np.mean(atms)) if atms else None
        pts.setdefault(d, []).append((float(dte), put[0], call[0], atm))
    out: dict[date, dict] = {}
    for d, p in pts.items():
        dtes = [x[0] for x in p]
        row: dict = {"n_exp": len(p)}
        for n in TENORS:
            pv, cv = _lin(dtes, [x[1] for x in p], n), _lin(dtes, [x[2] for x in p], n)
            row[f"iv{n}"] = const_maturity(dtes, [x[3] for x in p], n)
            sk = (pv - cv) if pv is not None and cv is not None else None
            row["skew25" if n == 30 else f"skew25_{n}"] = sk
        if row["skew25"] is not None or row["skew25_60"] is not None:
            out[d] = row
    return out


def fetch_bars(fetch_one, tasks: list[tuple], workers: int = 8) -> list[tuple]:  # noqa: ANN001
    """Run ``fetch_one(occ, first, last) -> [(day, close)]`` over ``tasks`` -> ``(expiry, cp, k, day, close)``."""

    def one(t: tuple) -> list[tuple]:
        tk, e, cp, k, frm, to = t
        return [(e, cp, k, d, c) for d, c in fetch_one(tk, frm, to)]

    out: list[tuple] = []
    with ThreadPoolExecutor(workers) as ex:
        for part in ex.map(one, tasks):
            out.extend(part)
    return out
