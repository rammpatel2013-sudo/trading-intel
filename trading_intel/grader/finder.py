"""Trade grader - find the best risk/reward trade for a symbol (2026-12-02).

Builds candidate trades from the level map in three families, grades each with ``service.grade`` and ranks
by grade (tie-break: average simulated result per dollar of stop).
  Delta  (pick a direction)   put / call debit spreads, flies and broken-wing flies with the body on the
                              target level (put wall below, call wall above)
  Theta  (collect decay)      credit spreads outside the walls, an iron condor, an iron fly at the volume POC
  Vol    (option price level) long straddle / strangle (worth it when options price less than actual moves)
Undefined-risk shapes are never generated; if one is graded it is capped at F. Descriptors, not signals.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from trading_intel.grader.pricing import Leg
from trading_intel.grader.service import Context, grade

FAMILY_WHY = {
    "Delta": "pick a direction: profit if price travels to a level",
    "Theta": "collect time decay: profit if price stays inside a range",
    "Vol": "own movement: profit if price moves more than options expect",
}


class _Strikes:
    def __init__(self, ctx: Context) -> None:
        ch = ctx.mi.chain
        ok = ch[ch["px"].notna()]
        self.puts = np.sort(ok[ok["cp"] == "P"]["strike"].unique())
        self.calls = np.sort(ok[ok["cp"] == "C"]["strike"].unique())
        both = np.intersect1d(self.puts, self.calls)
        near = both[np.abs(both - ctx.mi.spot) < ctx.mi.spot * 0.08]
        diffs = np.diff(near) if len(near) > 2 else np.diff(both)
        self.step = float(np.median(diffs)) if len(diffs) else 1.0

    def near(self, k: float, cp: str) -> float | None:
        arr = self.puts if cp == "P" else self.calls
        return float(arr[np.abs(arr - k).argmin()]) if len(arr) else None

    def below(self, k: float, cp: str) -> float | None:
        arr = self.puts if cp == "P" else self.calls
        a = arr[arr < k - 1e-9]
        return float(a.max()) if len(a) else None

    def above(self, k: float, cp: str) -> float | None:
        arr = self.puts if cp == "P" else self.calls
        a = arr[arr > k + 1e-9]
        return float(a.min()) if len(a) else None


def candidates(ctx: Context) -> list[tuple[str, str, list[Leg]]]:
    s, lv = ctx.mi.spot, ctx.levels
    st = _Strikes(ctx)
    w = st.step * max(1, math.ceil(0.025 * s / st.step))
    narrow = st.step * max(1, math.ceil(0.0125 * s / st.step))
    atm_p, atm_c = st.near(s, "P"), st.near(s, "C")
    t_dn = lv.get("put_wall") if lv.get("put_wall", s) < s - narrow else s - 2 * w
    t_up = lv.get("call_wall") if lv.get("call_wall", s) > s + narrow else s + 2 * w
    b_dn, b_up = st.near(t_dn, "P"), st.near(t_up, "C")
    out: list[tuple[str, str, list[Leg]]] = []

    def f(k: float | None) -> str:
        return "?" if k is None else f"{k:g}"

    def add(fam: str, name: str, legs: list[tuple[int, str, float | None]]) -> None:
        if any(k is None for _, _, k in legs):
            return
        ll = [Leg(q, cp, float(k)) for q, cp, k in legs]
        if len({(lg.cp, lg.strike) for lg in ll}) < len(ll):
            return
        out.append((fam, name, ll))

    # Delta - down
    add("Delta", f"{atm_p:g}/{b_dn:g} put spread", [(1, "P", atm_p), (-1, "P", b_dn)])
    up_w, lo_w = st.near(b_dn + w, "P"), st.near(b_dn - w, "P")
    add("Delta", f"{up_w:g}/{b_dn:g}/{lo_w:g} put fly", [(1, "P", up_w), (-2, "P", b_dn), (1, "P", lo_w)])
    bw = st.near(b_dn - 1.5 * w, "P")
    add("Delta", f"{up_w:g}/{b_dn:g}/{bw:g} put broken-wing fly", [(1, "P", up_w), (-2, "P", b_dn), (1, "P", bw)])
    add("Delta", f"{atm_p:g}/{st.near(s - w, 'P'):g} put spread", [(1, "P", atm_p), (-1, "P", st.near(s - w, "P"))])
    # Delta - up
    add("Delta", f"{atm_c:g}/{b_up:g} call spread", [(1, "C", atm_c), (-1, "C", b_up)])
    cu, cl = st.near(b_up + w, "C"), st.near(b_up - w, "C")
    add("Delta", f"{cl:g}/{b_up:g}/{cu:g} call fly", [(1, "C", cl), (-2, "C", b_up), (1, "C", cu)])
    # Theta
    sp = st.below(min(lv.get("put_wall", s - w), s - w), "P")
    lp = st.near(sp - narrow, "P") if sp else None
    add("Theta", f"{f(sp)}/{f(lp)} put credit spread", [(-1, "P", sp), (1, "P", lp)])
    scl = st.above(max(lv.get("call_wall", s + w), s + w), "C")
    lc = st.near(scl + narrow, "C") if scl else None
    add("Theta", f"{f(scl)}/{f(lc)} call credit spread", [(-1, "C", scl), (1, "C", lc)])
    add("Theta", f"condor {f(lp)}/{f(sp)} - {f(scl)}/{f(lc)}", [(1, "P", lp), (-1, "P", sp), (-1, "C", scl), (1, "C", lc)])
    body = st.near(lv.get("vpoc", s), "P")
    add("Theta", f"iron fly at {f(body)}", [(1, "P", st.near(body - 1.5 * w, "P")), (-1, "P", body),
                                         (-1, "C", body), (1, "C", st.near(body + 1.5 * w, "C"))])
    # Vol
    add("Vol", f"{atm_c:g} straddle", [(1, "P", atm_c), (1, "C", atm_c)])
    add("Vol", f"{st.near(s - w, 'P'):g}/{st.near(s + w, 'C'):g} strangle",
        [(1, "P", st.near(s - w, "P")), (1, "C", st.near(s + w, "C"))])
    seen, uniq = set(), []
    for fam, name, ll in out:
        key = tuple(sorted((lg.qty, lg.cp, lg.strike) for lg in ll))
        if key not in seen:
            seen.add(key)
            uniq.append((fam, name, ll))
    return uniq


MIN_PREMIUM = 0.20   # skip structures too cheap to fill near the model price


def find(ctx: Context, *, budget: float = 250.0, top: int = 12) -> list[dict[str, Any]]:
    graded = []
    for fam, name, legs in candidates(ctx):
        try:
            g = grade(ctx, legs, budget=budget, name=name, family=fam)
        except ValueError:
            continue
        if abs(g["entry"]) >= MIN_PREMIUM:
            graded.append(g)
    # best risk/reward = a positive simulated average first, then by grade
    graded.sort(key=lambda g: (g["ev_per_stop"] <= 0, -g["total"], -g["ev_per_stop"]))
    return graded[:top]


def best_by_family(ranked: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for g in ranked:
        out.setdefault(g["family"], g)
    return out
