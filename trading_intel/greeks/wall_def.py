"""THE call-wall / put-wall definition. Every wall in the system comes from here (2026-12-11 audit).

Why one place: by 12/11 there were 13 wall calculations with different day windows, some counting
box / conversion open interest, some putting a "call wall" below price (SPX showed call wall = put
wall = 7000 with spot 7,044). Math is unchanged; this only fixes WHAT goes in and WHICH strike may win.

The rules (all three are always on):
1. DTE window: the caller picks it (``dte_max``). SQL callers filter in the query, in-memory callers
   use ``filter_dte``.
2. Matched open interest is removed: at one strike + expiry the OI held on BOTH the call and the put
   (min of the two) is box / conversion financing, not a view. It is taken off both sides before ranking.
3. Spot side: the call wall must sit at or above spot, the put wall at or below spot. The biggest pile
   on either side, wherever it sits, is reported separately as the ``magnet``.

Input rows are (expiry, strike, cp, gxoi, oi) - gxoi already on our own IVs where ``book_fix`` applies.
Regime descriptor only, never a signal.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable

TOP_N = 5
DEFAULT_DTE_MAX = 60  # the house default window when a caller does not choose one


class Raw:
    """One (expiry, strike, cp) row: gxoi (own-IV corrected by the caller) and oi."""

    __slots__ = ("expiry", "strike", "cp", "gxoi", "oi")

    def __init__(self, expiry: Any, strike: Any, cp: Any, gxoi: float | None, oi: Any) -> None:
        self.expiry, self.strike, self.cp, self.gxoi, self.oi = expiry, strike, cp, gxoi, oi


class WallRow:
    """One (strike, side) total after the matched-pair removal."""

    __slots__ = ("strike", "cp", "gxoi", "oi")

    def __init__(self, strike: float, cp: str, gxoi: float, oi: float) -> None:
        self.strike, self.cp, self.gxoi, self.oi = strike, cp, gxoi, oi


def net_of_matched(raw: Iterable, *, drop_matched: bool = True) -> tuple[list[WallRow], float]:
    """Sum (expiry, strike, cp) rows to (strike, side). With ``drop_matched`` each side keeps only the OI
    above min(call OI, put OI) at that strike + expiry; gxoi is scaled the same way (gamma*OI is linear in
    OI). Returns the rows and the total matched OI removed (both sides)."""
    by_k: dict[tuple, dict[str, tuple[float, float]]] = {}
    for r in raw:
        if r.strike is None or r.cp is None:
            continue
        side = "C" if str(r.cp).upper().startswith("C") else "P"
        k = (r.expiry, float(r.strike))
        g0, o0 = by_k.setdefault(k, {}).get(side, (0.0, 0.0))
        by_k[k][side] = (g0 + float(r.gxoi or 0.0), o0 + float(r.oi or 0.0))
    tot: dict[tuple[float, str], list[float]] = {}
    removed = 0.0
    for (_exp, strike), sides in by_k.items():
        m = 0.0
        if drop_matched and "C" in sides and "P" in sides:
            m = max(0.0, min(sides["C"][1], sides["P"][1]))
        for side, (g, oi) in sides.items():
            keep = 1.0 if oi <= 0 else max(0.0, oi - m) / oi
            acc = tot.setdefault((strike, side), [0.0, 0.0])
            acc[0] += g * keep
            acc[1] += oi * keep
        removed += 2.0 * m
    return [WallRow(k, side, v[0], v[1]) for (k, side), v in tot.items()], removed


def _num(x: Any) -> float | None:
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def pick_walls(rows: list[WallRow], spot: float | None) -> dict[str, Any]:
    """Call wall / put wall / magnet from matched-netted rows, with the spot-side rule."""
    out: dict[str, Any] = {}
    for label, code in (("call", "C"), ("put", "P")):
        side = [
            {"strike": _num(r.strike), "gxoi": _num(r.gxoi), "oi": _num(r.oi)}
            for r in rows
            if str(r.cp).upper().startswith(code) and r.gxoi is not None
        ]
        side.sort(key=lambda d: (d["gxoi"] or 0.0), reverse=True)
        out[f"{label}_top_strikes"] = side[:TOP_N]
        if spot is not None:
            keep = (lambda d: d["strike"] >= spot) if code == "C" else (lambda d: d["strike"] <= spot)
            side = [d for d in side if d["strike"] is not None and keep(d)]
        out[f"{label}_wall"] = side[0]["strike"] if side else None
        out[f"{label}_wall_gxoi"] = side[0]["gxoi"] if side else None
    by_strike: dict[float, float] = {}
    for r in rows:
        if r.gxoi is not None and r.strike is not None:
            by_strike[float(r.strike)] = by_strike.get(float(r.strike), 0.0) + float(r.gxoi)
    if by_strike:
        mk = max(by_strike, key=by_strike.get)
        out["magnet"] = {"strike": mk, "gxoi": by_strike[mk]}
    out["spot_side_rule"] = spot is not None
    return out


def walls_from_rows(raw: Iterable, *, spot: float | None, drop_matched: bool = True) -> dict[str, Any]:
    """The whole definition in one call: net of matched OI, then pick walls with the spot-side rule."""
    rows, removed = net_of_matched(raw, drop_matched=drop_matched)
    out = pick_walls(rows, spot)
    out["matched_removed"] = bool(drop_matched)
    out["matched_oi_removed"] = removed
    return out


def filter_dte(raw: Iterable, as_of: date, dte_max: int | None, dte_min: int = 0) -> list:
    """Keep rows whose expiry is ``dte_min`` .. ``dte_max`` days after ``as_of`` (None = no upper bound)."""
    out = []
    for r in raw:
        if r.expiry is None:
            continue
        d = (r.expiry - as_of).days
        if d < dte_min or (dte_max is not None and d > dte_max):
            continue
        out.append(r)
    return out
