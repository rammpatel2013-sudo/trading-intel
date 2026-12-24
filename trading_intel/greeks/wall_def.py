"""THE call-wall / put-wall definition. Every wall in the system comes from here (2026-12-11 audit).

Why one place: by 12/11 there were 13 wall calculations with different day windows, some counting
box / conversion open interest, some putting a "call wall" below price (SPX showed call wall = put
wall = 7000 with spot 7,044). Math is unchanged; this only fixes WHAT goes in and WHICH strike may win.

The rules:
1. DTE window: the caller picks it (``dte_max``). SQL callers filter in the query, in-memory callers
   use ``filter_dte``.
2. Weight (Mithil 2026-12-21: walls and flip "should not shift based on volume but OI. It might change for 0DTE ...
   based on live vol"): OFFICIAL = raw open interest (``basis`` "oi"). The live 0DTE book alone also counts today's
   volume (``basis`` "oiv": OI + volume) and can show the volume by itself (``basis`` "vol") beside the OI wall.
   This replaces 12/12's "raw OI + today's volume" for every window. Gamma per contract = gxoi / OI, or the row's
   own gamma when it has no OI. The 12/11 version took the
   matched same-strike call/put OI (min of the two) off both sides as "box / conversion"; both reviews of the
   plan showed a box spans TWO strikes, so that is now a sensitivity view shown BESIDE the official walls
   (``matched_view``), never the official answer. Matched OI is taken from the OI part only, never below 0.
3. Spot side: the call wall must sit at or above spot, the put wall at or below spot, and the put wall is ALWAYS below the
   call wall (Mithil 2026-12-23). Only a price exactly on a strike can put both on one strike: the side with more gamma
   there keeps it, the other side takes its next one. The biggest pile
   on either side, wherever it sits, is reported separately as the ``magnet``.

Input rows are (expiry, strike, cp, gxoi, oi) - gxoi already on our own IVs where ``book_fix`` applies.
Regime descriptor only, never a signal.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable

TOP_N = 5
DEFAULT_DTE_MAX = 60  # the house default window when a caller does not choose one
OFFICIAL_DROP_MATCHED = False  # 2026-12-12: the official wall keeps matched OI (see rule 2)
BASIS = "raw open interest"
BASES = {"oi": BASIS, "oiv": "open interest + today's live volume (0DTE only)", "vol": "today's volume only"}
ALT = "matched same-strike call/put OI removed (sensitivity view, not proof of boxes)"


class Raw:
    """One (expiry, strike, cp) row: gxoi (= gamma x OI, own-IV corrected by the caller), oi, today's volume and,
    optionally, the contract's own gamma (needed only when a contract traded but has no OI yet)."""

    __slots__ = ("expiry", "strike", "cp", "gxoi", "oi", "volume", "gamma")

    def __init__(self, expiry: Any, strike: Any, cp: Any, gxoi: float | None, oi: Any,
                 volume: Any = 0.0, gamma: Any = None) -> None:
        self.expiry, self.strike, self.cp, self.gxoi, self.oi = expiry, strike, cp, gxoi, oi
        self.volume, self.gamma = volume, gamma


class WallRow:
    """One (strike, side) total after the matched-pair removal."""

    __slots__ = ("strike", "cp", "gxoi", "oi")

    def __init__(self, strike: float, cp: str, gxoi: float, oi: float) -> None:
        self.strike, self.cp, self.gxoi, self.oi = strike, cp, gxoi, oi


def net_of_matched(raw: Iterable, *, drop_matched: bool | None = None,
                   basis: str = "oi") -> tuple[list[WallRow], float]:
    """Sum (expiry, strike, cp) rows to (strike, side) with weight = OI (less matched OI when ``drop_matched``)
    (``basis`` "oi"), + today's volume ("oiv") or the volume alone ("vol"). Gamma per contract = gxoi / OI, or the
    row's gamma when OI is 0.
    ``drop_matched`` None = the official rule (OFFICIAL_DROP_MATCHED). Returns rows and the matched OI removed."""
    if basis not in BASES:
        raise ValueError(f"unknown wall basis {basis!r}")
    drop = OFFICIAL_DROP_MATCHED if drop_matched is None else bool(drop_matched)
    use_oi, use_vol = basis != "vol", basis != "oi"
    by_k: dict[tuple, dict[str, list[float]]] = {}
    for r in raw:
        if r.strike is None or r.cp is None:
            continue
        side = "C" if str(r.cp).upper().startswith("C") else "P"
        oi = float(getattr(r, "oi", 0.0) or 0.0)
        g = float(r.gxoi or 0.0)
        vol = float(getattr(r, "volume", 0.0) or 0.0)
        gam = g / oi if oi > 0 else float(getattr(r, "gamma", None) or 0.0)
        k = (r.expiry, float(r.strike))
        acc = by_k.setdefault(k, {}).setdefault(side, [0.0, 0.0, 0.0])   # gamma*oi, oi, gamma*volume
        acc[0] += g if use_oi else 0.0     # no OI on the row (gxoi-only callers): gxoi is the whole weight, as before
        acc[1] += oi
        acc[2] += gam * vol if use_vol else 0.0
    tot: dict[tuple[float, str], list[float]] = {}
    removed = 0.0
    for (_exp, strike), sides in by_k.items():
        m = 0.0
        if drop and "C" in sides and "P" in sides:
            m = max(0.0, min(sides["C"][1], sides["P"][1]))
        for side, (g, oi, gv) in sides.items():
            keep = 1.0 if oi <= 0 else max(0.0, oi - m) / oi
            acc = tot.setdefault((strike, side), [0.0, 0.0])
            acc[0] += g * keep + gv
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
    sides: dict[str, list[dict[str, Any]]] = {}
    for label, code in (("call", "C"), ("put", "P")):
        side = [
            {"strike": _num(r.strike), "gxoi": _num(r.gxoi), "oi": _num(r.oi)}
            for r in rows
            if str(r.cp).upper().startswith(code) and r.gxoi is not None
        ]
        side.sort(key=lambda d: (-(d["gxoi"] or 0.0), abs((d["strike"] or 0.0) - (spot or 0.0))))   # ties: the nearer strike (D7)
        out[f"{label}_top_strikes"] = side[:TOP_N]
        if spot is not None:
            keep = (lambda d: d["strike"] >= spot) if code == "C" else (lambda d: d["strike"] <= spot)
            side = [d for d in side if d["strike"] is not None and keep(d)]
        sides[label] = side
    c, p = sides["call"], sides["put"]
    if spot is not None and c and p and c[0]["strike"] == p[0]["strike"]:      # both on the strike price sits on
        sides["put" if (c[0]["gxoi"] or 0.0) >= (p[0]["gxoi"] or 0.0) else "call"].pop(0)
    for label, side in sides.items():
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


def walls_from_rows(raw: Iterable, *, spot: float | None, drop_matched: bool | None = None,
                    basis: str = "oi") -> dict[str, Any]:
    """The whole definition in one call: official walls (raw OI, spot-side rule; ``basis`` for the live 0DTE) plus the
    matched-OI-removed view beside them (``matched_view``). ``drop_matched`` True/False forces one rule for the
    main answer (old callers / tests); None = official."""
    raw = list(raw)
    drop = OFFICIAL_DROP_MATCHED if drop_matched is None else bool(drop_matched)
    rows, removed = net_of_matched(raw, drop_matched=drop, basis=basis)
    out = pick_walls(rows, spot)
    out["matched_removed"] = drop
    out["matched_oi_removed"] = removed
    out["basis"] = BASES[basis] if not drop else ALT
    alt_rows, alt_removed = net_of_matched(raw, drop_matched=not drop, basis=basis)
    alt = pick_walls(alt_rows, spot)
    out["matched_view" if not drop else "official_view"] = {
        "call_wall": alt["call_wall"], "put_wall": alt["put_wall"], "call_wall_gxoi": alt["call_wall_gxoi"],
        "put_wall_gxoi": alt["put_wall_gxoi"], "matched_oi_removed": alt_removed if not drop else 0.0,
        "label": ALT if not drop else BASES[basis]}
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
