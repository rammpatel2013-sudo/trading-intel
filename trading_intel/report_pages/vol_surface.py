"""SPX vol surface changes (constant maturity) in the standard look (2026-12-04). Data = market.vol_surface_cm view."""

from __future__ import annotations

import re
from typing import Any

from trading_intel import report_style as rs

_TONE = {"nervous": "r", "relief": "g", "curve re-marked": "a"}
_ROWS = [("put", 10.0), ("put", 15.0), ("put", 25.0), ("put", 35.0), ("atm", 50.0), ("call", 35.0), ("call", 25.0),
         ("call", 15.0), ("call", 10.0)]


def _label(side: str, d: float) -> str:
    return "ATM" if side == "atm" else f"{d:g}Δ{'P' if side == 'put' else 'C'}"


def _cell(table: dict, r: int, side: str, d: float) -> float | None:
    if side == "atm":
        vals = [v for v in (table.get((r, 50.0, "put")), table.get((r, 50.0, "call"))) if v is not None]
        return sum(vals) / len(vals) if vals else None
    return table.get((r, d, side))


def render(view: Any, symbol: str = "SPX") -> str:
    if view is None or not view.rungs:
        return rs.page(f"{symbol} vol surface", rs.hero(f"{symbol} vol surface", "No banked surface yet", ()), [])
    rungs = [r for r in view.rungs if r not in set(view.bad_rungs or [])]
    chg = ((view.spot_now / view.spot_prior - 1) * 100) if view.spot_now and view.spot_prior else None
    label = str(view.read_label or "").replace("-", " ")
    text = re.sub(r"<[^>]+>", "", str(view.read_text or ""))
    first = text.split(" — ")[0].split(". ")[0]
    front = 30 if 30 in rungs else (rungs[0] if rungs else None)
    atm_chg = (view.atm_now.get(front) - view.atm_prior.get(front)) if front and view.atm_now.get(front) is not None \
        and view.atm_prior.get(front) is not None else None
    tiles = [(rs.num(view.spot_now), f"SPX · {rs.num(chg, 1, True)}% on the week"),
             (rs.num(view.atm_now.get(front), 1), f"ATM IV {front}d"),
             (rs.num(atm_chg, 1, True), "ATM change (pts)"),
             (rs.num((view.wing_fixed_strike or {}).get((front, "put")), 1, True), "put wing, fixed strike")]
    regime = next((sp["regime"] for r, sp in sorted((view.split or {}).items()) if r == front), "")
    hero = rs.hero(f"{symbol} vol surface · {view.ts_now} vs {view.ts_prior}", label.capitalize(), tiles,
                   (first[:120], _TONE.get(regime, "n")) if first else None)
    secs = [rs.section("Read", "", f'<div class="card">{rs.esc(text)}</div>')]
    if view.split:
        items, texts = [], []
        for r in rungs:
            sp = view.split.get(r)
            if sp:
                items.append((f"{r}d", sp["lift"], ""))
                texts.append(f"curve {sp['lift']:+.1f} · slide {sp['slide']:+.1f} · {sp['regime']}")
        secs.append(rs.section("How the ATM move splits", "Curve moved = the real re-price; slide = price moved "
                               "along the old curve (normal, tends to snap back).",
                               rs.diverge(items, unit="", lab_w=40, texts=texts)))
    cols = [f"{r}d" for r in rungs]
    labs = [_label(s, d) for s, d in _ROWS]
    secs.append(rs.section("Surface · IV by delta × horizon", "Darker = higher IV. Top = puts, bottom = calls.",
                           rs.heat(labs, cols, [[_cell(view.iv_now, r, s, d) for r in rungs] for s, d in _ROWS])))
    secs.append(rs.section("Changes vs a week ago", "Vol points at a fixed delta. Green = marked up, coral = down.",
                           rs.heat(labs, cols, [[_cell(view.iv_chg, r, s, d) for r in rungs] for s, d in _ROWS],
                                   fmt="{:+.1f}", mode="change")))
    fwd = [None] * len(rungs)
    for k, (a, b) in enumerate(zip(rungs, rungs[1:], strict=False)):
        fwd[k + 1] = view.fwd_now.get((a, b))
    secs.append(rs.section("Term structure", "ATM now vs a week ago; dotted = forward vol between horizons.",
                           rs.lines([("ATM now", "a", [view.atm_now.get(r) for r in rungs]),
                                     ("week ago (prior)", "n", [view.atm_prior.get(r) for r in rungs]),
                                     ("forward vol (prior)", "p", fwd)],
                                    [f"{r}d" for r in rungs], fmt="{:.1f}")))
    foot = ("Constant-maturity horizons, each labelled by its nearest real expiry; broken horizons are left out "
            f"({', '.join(f'{r}d' for r in view.bad_rungs) or 'none'} today). Source get_vol_surface_cm. "
            "Descriptor, not a signal.")
    return rs.page(f"{symbol} vol surface {view.ts_now}", hero, secs, foot)
