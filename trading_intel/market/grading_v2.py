"""MAP grade v2 (2026-12-01, build-queue 0u #1 + #4, Mithil 11/30 one-by-one Q&A after the tolerance test,
project doc claude/tolerance-test-20261130.md §Decisions). Pure, no I/O.

* sigma = the 09:31 0DTE AM straddle / 0.7979 (the cockpit's sigma), NOT the vendor's 08:35 atm_iv
  (11/25: 486 pts vs ~104 real).
* fragility: tol = max(10, sigma / 4); a leg is firm when its 1-vol move < tol (same rule as gamma_map).
* grade: the 6 levels (floor, cap, day_floor, day_cap, book_flip, day_flip) + range70, band = max(8, 0.2 sigma),
  on the stale-tick-filtered minute path from 09:31:
    touch = price within band of the level;
    held  = after the touch price gets back >= band away on the side it came from;
    broke = 3 consecutive one-minute closes beyond the level by more than band, before a hold;
    a touched level with neither by the close counts as broke (fixed before results, tolerance test rule).
  range70: close inside [lo - band, hi + band].
"""

from __future__ import annotations

from typing import Any

STRADDLE_TO_SIGMA = 0.7979      # E|move| = 0.7979 sigma for a normal move
BAND_FLOOR, BAND_FRAC = 8.0, 0.2
FRAG_FLOOR, FRAG_FRAC = 10.0, 0.25
LEVELS = ("floor", "cap", "day_floor", "day_cap", "book_flip", "day_flip")
START_MIN = 9 * 60 + 31
BREAK_CLOSES = 3


def sigma_from_straddle(straddle: float | None) -> float | None:
    return round(straddle / STRADDLE_TO_SIGMA, 2) if straddle and straddle > 0 else None


def band_for(sigma: float | None) -> float:
    return max(BAND_FLOOR, BAND_FRAC * sigma) if sigma else BAND_FLOOR


def fragility(sigma: float | None, wall_move: float | None, flip_move: float | None) -> dict[str, Any]:
    tol = max(FRAG_FLOOR, FRAG_FRAC * sigma) if sigma else FRAG_FLOOR
    walls = None if wall_move is None else wall_move < tol
    flip = None if flip_move is None else flip_move < tol
    verdicts = [v for v in (walls, flip) if v is not None]
    return {"frag_tol": round(tol, 2), "walls_firm": walls, "flip_firm": flip,
            "levels_firm": all(verdicts) if verdicts else None}


def grade_level(path: list[tuple[int, float]], level: float, band: float,
                prior_close: float | None = None) -> dict[str, Any]:
    """One level on one session's minute path (sorted, filtered). Returns touched / held / broke / t."""
    pts = [(m, x) for m, x in path if m >= START_MIN]
    out: dict[str, Any] = {"level": level, "touched": False, "held": None, "broke": None, "t": None}
    if not pts:
        out["touched"] = None
        return out
    side = 0.0
    for i, (m, x) in enumerate(pts):
        if abs(x - level) <= band:
            ref = pts[i - 1][1] if i else (prior_close if prior_close is not None else x)
            side = 1.0 if ref >= level else -1.0
            out.update(touched=True, t=m)
            rest = pts[i + 1:]   # judged AFTER the touch minute
            run = 0
            for _m, y in rest:
                if side * (y - level) >= band:
                    out.update(held=True, broke=False)
                    return out
                run = run + 1 if side * (level - y) > band else 0
                if run >= BREAK_CLOSES:
                    out.update(held=False, broke=True)
                    return out
            out.update(held=False, broke=True)
            return out
    return out


def grade_session_v2(row: dict[str, Any], path: list[tuple[int, float]], sigma: float | None,
                     close: float | None, prior_close: float | None = None) -> dict[str, Any]:
    band = band_for(sigma)
    g: dict[str, Any] = {"v": 2, "band": round(band, 2), "sigma": sigma, "n_min": len(path), "levels": {}}
    for name in LEVELS:
        lv = row.get(name)
        if lv is not None:
            g["levels"][name] = grade_level(path, float(lv), band, prior_close)
    lo, hi = row.get("range70_lo"), row.get("range70_hi")
    if lo is not None and hi is not None and close is not None:
        lo, hi = min(lo, hi), max(lo, hi)
        g["inside_range70"] = (lo - band) <= close <= (hi + band)
    return g


def overlay(d: dict[str, Any]) -> dict[str, Any]:
    """A map_daily row dict with the v2 grade read INTO the old fields the brief's "Yesterday:" line and the Monday
    scorecard use (floor / cap touched + held, inside_range70). Rows without a v2 grade pass through unchanged
    (the old exact-touch columns stay stored, unread once v2 exists)."""
    g = d.get("grade_v2")
    if not isinstance(g, dict) or g.get("v") != 2:
        return d
    out = dict(d)
    lv = g.get("levels") or {}
    for name in ("floor", "cap"):
        x = lv.get(name)
        if x is None:
            continue
        out[f"{name}_touched"] = x.get("touched")
        out[f"{name}_held"] = x.get("held") if x.get("touched") else None
    if g.get("inside_range70") is not None:
        out["inside_range70"] = g["inside_range70"]
    return out
