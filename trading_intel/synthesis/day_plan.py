# ruff: noqa: E501, N806, N812, RUF001, RUF002, RUF003
"""Our SPX day plan, side by side with Doc's - v4, 2026-12-17 (replaces the unshipped v3 grader).

Mithil 12/17 (16:55-17:45, question by question):
  * levels are drawn "based on your understanding of how Doc's levels are drawn, adding more data we have to
    improve those levels"; the if / then "what happens when this happens" comes from the exposure + knowledge;
  * the plan goes INSIDE the 0DTE card on Telegram (morning card on the new OI, the 09:45 card on OI + volume)
    and as a short text post at 12:00 and 14:00 (plan text only); Discord maybe later;
  * text only - no figure; rows Lean / Lid / Gate / Anchor / Chop / A / B / Up;
  * our plan and Doc's plan SIDE BY SIDE (his lid / gate / anchor and his if / then);
  * no grading, no probabilities, no scoreboard.

Doc's level kinds (from his letters 12/15-12/17): straddle rails (he takes the straddle 06:30-08:00), 1.5x rails,
half-sigma rails, the overnight range, prior close; the biggest positive gamma near price (anchor); where moves speed
up through a level (gate / door / fast zone); the first sticky level above (lid) and the cushion below; chop zone;
up path and down path; customers' side at a strike (sold puts = cushion, bought calls = moves speed up).
What we add: SPY + QQQ agreement on each level (Mithil's 3-index rule), our own tape side per strike (vendor
buy / sell split), live volume in the weight from 09:45, yesterday's value area + VWAP, the house 0DTE flip (D6).

Exposure per strike: house greeks (defs D4) or the vendor's per-contract greeks on the stored minute chain, weight
OI + volume (D5 'activity'), sign calls + / puts - (the naive house sign - a proxy, not dealer inventory).
Pure functions only - the job (scheduler/jobs/day_plan.py) loads the rows. Descriptor only (rule 4).
"""
from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

VERSION = "v4-2026-12-17"
OURS, DOC = "OUR_PLAN", "DOC_PLAN"
STICKY = 0.35            # a strike counts as a level when |net gamma| >= 35% of the biggest in the window
AGREE_PCT = 0.0012       # SPY / QQQ agree when one of their levels sits within 0.12% of the SPX-equivalent price
ROLES = ("lid", "gate", "anchor", "chop", "fast", "up", "a", "b", "big")
ROLE_NAME = {"lean": "Lean", "lid": "Lid", "gate": "Gate", "anchor": "Anchor", "chop": "Chop", "fast": "Speed-up",
             "up": "Up", "a": "A", "b": "B", "big": "Big position", "uppath": "Up path", "downpath": "Down path",
             "rails": "Straddle rails", "rails15": "1.5x rails", "half": "Half-sigma", "overnight": "Overnight",
             "context": "Also"}


# ---------------------------------------------------------------- quotes (morning book, minute chain)
def _mid(r: Mapping) -> float | None:
    b, a = r.get("bid"), r.get("ask")
    if not a or a <= 0 or b is None or b < 0:
        return None
    return (float(b) + float(a)) / 2


def parity_spot(legs: Sequence[Mapping], guess: float | None = None) -> float | None:
    """Spot from the 0DTE quotes: strike + call mid - put mid, median over the five strikes nearest ``guess`` (or
    where call and put cost the same). Same-day expiry, so forward = spot."""
    by: dict[float, dict[str, float]] = {}
    for r in legs:
        m = _mid(r)
        if m is not None and (r.get("bid") or 0) > 0:
            by.setdefault(float(r["strike"]), {})[str(r["cp"]).upper()[0]] = m
    both = {k: v for k, v in by.items() if "C" in v and "P" in v}
    if not both:
        return None
    if guess is None:
        guess = min(both, key=lambda k: abs(both[k]["C"] - both[k]["P"]))
    near = sorted(both, key=lambda k: abs(k - guess))[:5]
    vals = sorted(k + both[k]["C"] - both[k]["P"] for k in near)
    return float(vals[len(vals) // 2])


def straddle_mid(legs: Sequence[Mapping], spot: float) -> float | None:
    """Call mid + put mid at the strike nearest spot that has both quotes."""
    by: dict[float, dict[str, float]] = {}
    for r in legs:
        m = _mid(r)
        if m is not None:
            by.setdefault(float(r["strike"]), {})[str(r["cp"]).upper()[0]] = m
    for k in sorted(by, key=lambda k: abs(k - spot))[:3]:
        if "C" in by[k] and "P" in by[k]:
            return by[k]["C"] + by[k]["P"]
    return None


# ---------------------------------------------------------------- strike profile
T_REF = 1.0 / 252.0      # levels are weighed on a one-day horizon, not the minutes left (see profile)


def atm_iv(straddle: float, spot: float, t_left: float) -> float:
    """At-the-money IV from the straddle: straddle ~ 0.8 x S x IV x sqrt(T)."""
    return straddle / (0.8 * spot * t_left ** 0.5) if straddle and spot and t_left and t_left > 0 else 0.0


def profile(legs: Iterable[Mapping], spot: float, iv: float, t_ref: float = T_REF) -> list[dict]:
    """Per strike (sorted high -> low): g = net gamma $ per 1% move, v = net vanna $ per +1 vol point (calls +,
    puts -, weight OI + today's volume = D5 'activity'), cb/cs/pb/ps = customer calls / puts bought / sold today,
    w = contracts. Greeks are house D4 on ONE at-the-money IV and a ONE-DAY horizon: with the real minutes left,
    0DTE gamma piles onto the strike at the money and every other position vanishes by the afternoon - the
    one-day horizon keeps each strike weighed by its size near price, the way a morning screen reads it."""
    import numpy as np

    from trading_intel.greeks import defs as D

    legs = [r for r in legs if float(r.get("strike") or 0) > 0]
    if not legs or not spot or not iv:
        return []
    K = np.array([float(r["strike"]) for r in legs])
    cp = [str(r["cp"]).upper()[0] for r in legs]
    gk = D.greeks(spot, K, t_ref, np.full(len(K), iv), spot, 0.0, cp)
    acc: dict[float, dict] = {}
    for i, r in enumerate(legs):
        k = K[i]
        w = float(r.get("oi") or 0) + float(r.get("volume") or 0)
        s = 1.0 if cp[i] == "C" else -1.0
        a = acc.setdefault(k, {"k": float(k), "g": 0.0, "v": 0.0, "cb": 0.0, "cs": 0.0, "pb": 0.0, "ps": 0.0, "w": 0.0})
        a["g"] += s * float(np.nan_to_num(gk["gamma"][i])) * w * 100 * spot * spot * 0.01
        a["v"] += s * float(np.nan_to_num(gk["vanna"][i])) * w * 100 * spot * 0.01
        a["w"] += w
        side = "c" if s > 0 else "p"
        a[side + "b"] += float(r.get("vol_buy") or 0)
        a[side + "s"] += float(r.get("vol_sell") or 0)
    return sorted(acc.values(), key=lambda x: -x["k"])


def zones(prof: Sequence[Mapping], spot: float, width: float, step: float) -> list[dict]:
    """Levels in the window: long-gamma PEAKS (a strike at least as big as both neighbours and >= 25% of the biggest
    long-gamma strike on its side of price, widened to neighbours >= 80% of the peak - sticky, price slows there) and short-gamma
    CLUSTERS (neighbouring strikes below zero with |g| >= 10% of that biggest - moves speed up there)."""
    near = sorted((p for p in prof if abs(p["k"] - spot) <= width), key=lambda p: p["k"])
    mx = max((p["g"] for p in near), default=0.0)
    if mx <= 0:
        return []
    side_mx = {s_: max((p["g"] for p in near if (p["k"] > spot) == s_), default=0.0) for s_ in (True, False)}
    out: list[dict] = []
    for i, p in enumerate(near):
        g = p["g"]
        left = near[i - 1]["g"] if i else -1e30
        right = near[i + 1]["g"] if i + 1 < len(near) else -1e30
        if g > 0 and g >= 0.25 * side_mx[p["k"] > spot] and g >= left and g >= right:   # per side of price
            lo = hi = p["k"]
            side = p["k"] > spot              # a zone never spans the price: widen only on its own side
            j = i - 1
            while j >= 0 and near[j]["g"] >= 0.8 * g and (near[j]["k"] > spot) == side:
                lo, j = near[j]["k"], j - 1
            j = i + 1
            while j < len(near) and near[j]["g"] >= 0.8 * g and (near[j]["k"] > spot) == side:
                hi, j = near[j]["k"], j + 1
            if out and out[-1]["sign"] == "+" and lo - out[-1]["hi"] <= step * 1.01 and (out[-1]["lo"] > spot) == side:
                out[-1]["hi"], out[-1]["g"] = max(hi, out[-1]["hi"]), max(g, out[-1]["g"])
            else:
                out.append({"lo": lo, "hi": hi, "g": g, "sign": "+"})
    neg: list[dict] = []
    for p in near:
        if p["g"] < 0 and -p["g"] >= 0.10 * mx:
            if neg and p["k"] - neg[-1]["hi"] <= step * 1.01:
                neg[-1]["hi"], neg[-1]["g"] = p["k"], neg[-1]["g"] + p["g"]
            else:
                neg.append({"lo": p["k"], "hi": p["k"], "g": p["g"], "sign": "-"})
    return sorted(out + neg, key=lambda z: z["lo"])


def _gap(spot: float) -> float:
    return max(8.0, spot * 0.0015) if spot > 2000 else max(1.0, spot * 0.0015)


def roles(prof: Sequence[Mapping], spot: float, straddle: float, step: float, flip0: float | None = None) -> dict:
    """The level roles from one strike profile. Each role: {lo, hi, why, sign}."""
    width = max(1.5 * straddle, spot * 0.012)
    zs = zones(prof, spot, width, step)
    pos = [z for z in zs if z["sign"] == "+"]
    near = max(step, 0.15 * straddle)
    up_edge, dn_edge = spot + near, spot - near          # strikes this close to price are 'at price' (the anchor)
    above = [dict(z, lo=max(z["lo"], step * -(-up_edge // step))) for z in pos if z["hi"] >= up_edge]
    below = [dict(z, hi=min(z["hi"], step * (dn_edge // step))) for z in pos if z["lo"] <= dn_edge][::-1]
    above = [z for z in above if z["lo"] <= z["hi"]]
    below = [z for z in below if z["lo"] <= z["hi"]]
    gap = _gap(spot)
    out: dict[str, dict] = {}

    def z2(z: Mapping, why: str) -> dict:
        return {"lo": z["lo"], "hi": z["hi"], "why": why, "sign": z["sign"]}

    if above:
        out["lid"] = z2(above[0], "first sticky level above price (long gamma: dealers sell into it)")
        nxt = next((z for z in above[1:] if z["lo"] >= above[0]["hi"] + gap), None)
        if nxt:
            out["up"] = z2(nxt, "next sticky level above the lid")
    if below:
        out["a"] = z2(below[0], "first test below (long gamma: dealers buy into it)")
        b = next((z for z in below[1:] if z["hi"] <= below[0]["lo"] - gap), None)
        if b:
            out["b"] = z2(b, "second test below")
    an = [p for p in prof if abs(p["k"] - spot) <= max(straddle, spot * 0.004) and p["g"] > 0]
    if an:
        x = max(an, key=lambda p: p["g"])
        out["anchor"] = {"lo": x["k"], "hi": x["k"], "sign": "+",
                         "why": "biggest long-gamma strike near price - price drifts back to it"}
    fast = [z for z in zs if z["sign"] == "-"]
    if fast:
        f = min(fast, key=lambda z: min(abs(z["lo"] - spot), abs(z["hi"] - spot)))
        out["fast"] = z2(f, "dealers short gamma here - moves speed up")
    if flip0 is not None and abs(flip0 - spot) <= 2.0 * straddle + spot * 0.004:
        out["gate"] = {"lo": round(flip0), "hi": round(flip0), "sign": "0",
                       "why": "today's gamma flip - through it, hedging turns from slowing moves to pushing them"}
    elif fast:
        e = f["hi"] if f["hi"] < spot else f["lo"]
        out["gate"] = {"lo": e, "hi": e, "sign": "0", "why": "edge of the speed-up zone - through it, moves speed up"}
    if "lid" in out and "a" in out:
        out["chop"] = {"lo": out["a"]["hi"], "hi": out["lid"]["lo"], "why": "between the first tests", "sign": ""}
    big = max((p for p in prof if abs(p["k"] - spot) <= 2.5 * straddle), key=lambda p: p["w"], default=None)
    if big and big["w"] > 0:
        out["big"] = {"lo": big["k"], "hi": big["k"], "sign": "", "why": f"most contracts today ({big['w']:,.0f})"}
    return out


def equiv(level: float, spx: float, other: float) -> float:
    return level * other / spx


def agree(lo: float, hi: float, spx: float, others: Mapping[str, Mapping]) -> dict[str, dict]:
    """For SPY / QQQ: the equivalent strike and whether one of its sticky levels sits there (within 0.12%)."""
    out: dict[str, dict] = {}
    for sym, o in others.items():
        s = o.get("spot")
        if not s or o.get("zones") is None:
            continue
        e_lo, e_hi = equiv(lo, spx, s), equiv(hi, spx, s)
        tol = s * AGREE_PCT + (o.get("step") or 1) * 0.5
        hit = next((z for z in o["zones"] if z["lo"] - tol <= e_hi and z["hi"] + tol >= e_lo), None)
        out[sym] = {"k": round((e_lo + e_hi) / 2), "ok": hit is not None,
                    "z": (hit["lo"], hit["hi"]) if hit else None}
    return out


def tape(prof: Sequence[Mapping], lo: float, hi: float) -> str:
    """Customers' side at the level's strikes today (vendor buy / sell split): the bigger of the four nets."""
    xs = [p for p in prof if lo - 1e-9 <= p["k"] <= hi + 1e-9]
    if not xs:
        return ""
    c = sum(p["cb"] - p["cs"] for p in xs)
    p_ = sum(p["pb"] - p["ps"] for p in xs)
    if max(abs(c), abs(p_)) < 500:
        return ""
    if abs(p_) >= abs(c):
        return "customers sold puts here (cushion)" if p_ < 0 else "customers bought puts here (moves speed up)"
    return "customers bought calls here (moves speed up)" if c > 0 else "customers sold calls here (lid)"


def _k(x: float | None) -> str:
    return "–" if x is None else f"{x:,.0f}"


def _rng(lo: float, hi: float) -> str:
    return _k(lo) if abs(hi - lo) < 1e-9 else f"{_k(lo)}–{_k(hi)}"


def regime_word(key: str | None) -> str:
    return {"pos": "long gamma (moves damped)", "neg": "short gamma (moves feed themselves)",
            "mid": "between the switches (mixed)"}.get(key or "", "unknown")


def scenarios(r: Mapping, regime: str | None, vanna: float | None, agr: Mapping, spot: float) -> list[dict]:
    """IF / THEN from the exposure: regime + vanna sign + the roles + 3-index agreement."""
    out: list[dict] = []
    neg_v = vanna is not None and vanna < 0
    lid, a, b, up, gate = (r.get(x) for x in ("lid", "a", "b", "up", "gate"))
    if regime == "pos" and lid and a:
        out.append({"icon": "◆", "c": "n", "if": f"BASE: holds {_rng(a['hi'], lid['lo'])}",
                    "then": "Chop / pin. Long gamma: dealers sell rips and buy dips."})
    elif regime == "neg":
        out.append({"icon": "◆", "c": "a", "if": "BASE: moves feed themselves",
                    "then": "Short gamma: trade the break, not the fade. First stops "
                            + " / ".join(_rng(z["lo"], z["hi"]) for z in (a, lid) if z) + "."})
    elif lid and a:
        out.append({"icon": "◆", "c": "n", "if": f"BASE: chop {_rng(a['hi'], lid['lo'])} until one side breaks",
                    "then": "Between the switches: hedging is mixed."})
    if lid:
        spy = (agr.get("lid") or {}).get("SPY") or {}
        tgt = _rng(up["lo"], up["hi"]) if up else "the straddle top"
        why = ("a rally with IV falling makes dealers sell (negative vanna) = headwind at the lid"
               if neg_v else "a rally with IV falling makes dealers buy (positive vanna) = tailwind")
        out.append({"icon": "▲", "c": "g", "if": f"IF {_rng(lid['lo'], lid['hi'])} clears"
                    + (f" (SPY {spy['k']})" if spy else "") + f" → THEN {tgt}", "then": why[0].upper() + why[1:] + "."})
    if gate:
        side = "down" if gate["lo"] < spot else "up"
        out.append({"icon": "▼" if side == "down" else "▲", "c": "r" if side == "down" else "g",
                    "if": f"IF {_k(gate['lo'])} gives way" if side == "down" else f"IF {_k(gate['lo'])} converts",
                    "then": "That is today's gamma flip: past it, dealer hedging adds to the move."})
    if a:
        tgt = ("B " + _rng(b["lo"], b["hi"])) if b else "the straddle bottom"
        why = ("a drop lifts IV and dealers buy (negative vanna) = cushion at A first"
               if neg_v else "a drop lifts IV and dealers sell (positive vanna) = adds to the drop")
        all3 = all(x.get("ok") for x in (agr.get("a") or {}).values()) and bool(agr.get("a"))
        out.append({"icon": "▼", "c": "r", "if": f"IF A {_rng(a['lo'], a['hi'])} gives way"
                    + (" on all 3" if all3 else "") + f" → THEN {tgt}", "then": why[0].upper() + why[1:] + "."})
    tells = []
    for role in ("lid", "a"):
        for sym, x in (agr.get(role) or {}).items():
            tells.append(f"{sym} {x['k']}")
    if tells:
        out.append({"icon": "👁", "c": "a", "if": "TELL: " + " and ".join(tells[:2]),
                    "then": "A break counts only when SPX, SPY and QQQ break together; one alone is noise."})
    out.append({"icon": "!", "c": "r", "if": "CAVEAT",
                "then": "Dealer side is the naive guess (calls long, puts short). Levels and 3-index agreement stand either way."})
    return out


def lean(regime: str | None, r: Mapping, tilt: str = "") -> str:
    lid, a, gate, an = r.get("lid"), r.get("a"), r.get("gate"), r.get("anchor")
    if regime == "neg":
        s = "Trend risk - lean with the break" + (f" of {_k(gate['lo'])}" if gate else "")
    elif lid and a:
        s = ("Chop / pin " if regime == "pos" else "Mixed - chop ") + _rng(a["hi"], lid["lo"])
    elif lid:
        s = f"Capped at the lid {_rng(lid['lo'], lid['hi'])}" + (f", pinned near {_k(an['lo'])}" if an else "")
    elif a:
        s = f"Supported at A {_rng(a['lo'], a['hi'])}" + (f", pinned near {_k(an['lo'])}" if an else "")
    elif an:
        s = f"Pin near {_k(an['lo'])}"
    else:
        s = "No clear levels yet"
    return s + (f"; {tilt}" if tilt else "")


def build(spx: Mapping, others: Mapping[str, Mapping], inputs: Mapping) -> dict[str, Any]:
    """The whole plan. ``spx`` / ``others[sym]`` = {"spot", "step", "legs"}; ``inputs`` = straddle, one_sigma,
    regime (pos / neg / mid), flip0, prior (yesterday's ES auction row in SPX points), vwap, overnight,
    prior_close, rails_from (spot the rails are drawn around), when ('HH:MM'), basis ('OI' / 'OI + volume')."""
    S, strad = float(spx["spot"]), float(inputs["straddle"])
    t_left = float(inputs.get("t_left") or T_REF)
    iv = float(spx.get("iv") or 0) or atm_iv(strad, S, t_left)
    prof = profile(spx["legs"], S, iv)
    r = roles(prof, S, strad, float(spx.get("step") or 5), inputs.get("flip0"))
    oth = {}
    for sym, o in others.items():
        if not o.get("legs") or not o.get("spot"):
            continue
        st_ = float(o["straddle"]) if o.get("straddle") else strad * float(o["spot"]) / S
        p = profile(o["legs"], float(o["spot"]), float(o.get("iv") or 0) or atm_iv(st_, float(o["spot"]), t_left))
        oth[sym] = {"spot": float(o["spot"]), "step": float(o.get("step") or 1),
                    "zones": zones(p, float(o["spot"]), max(1.5 * st_, float(o["spot"]) * 0.012), float(o.get("step") or 1))}
    agr = {k: agree(v["lo"], v["hi"], S, oth) for k, v in r.items() if k in ("lid", "gate", "anchor", "a", "b", "up")}
    for k, v in r.items():
        v["agree"] = agr.get(k, {})
        v["tape"] = tape(prof, v["lo"], v["hi"]) if k in ("lid", "anchor", "a", "b", "up", "big") else ""
    # vanna's sign: start-of-day OI only (today's volume is two-way - it says nothing about who holds) on the REAL
    # time left, +-1.2% - the Exposure tab's OI view (12/17 14:03: SPX -$60M, ours -$91M at 14:00, same sign)
    oi_legs = [dict(x, volume=0) for x in spx["legs"]]
    vn = sum(p["v"] for p in profile(oi_legs, S, iv, t_left) if abs(p["k"] - S) <= S * 0.012)
    gn = sum(p["g"] for p in prof if abs(p["k"] - S) <= 0.5 * strad)
    regime = inputs.get("regime") or ("pos" if gn > 0 else "neg" if gn < 0 else None)
    c_net = sum(p["cb"] - p["cs"] for p in prof)
    p_net = sum(p["pb"] - p["ps"] for p in prof)
    tilt = ""
    if abs(c_net) + abs(p_net) > 5000:
        tilt = ("customers net buying calls" if c_net > 0 else "customers net selling calls") + ", " + \
               ("buying puts" if p_net > 0 else "selling puts")
    rf = float(inputs.get("rails_from") or S)
    one = inputs.get("one_sigma")
    ctx = []
    pr = inputs.get("prior") or {}
    for key, lab in (("vah", "value high"), ("val", "value low"), ("poc", "POC")):
        if pr.get(key) is not None:
            ctx.append((float(pr[key]), lab))
    if inputs.get("vwap") is not None:
        ctx.append((float(inputs["vwap"]), "yday VWAP"))
    if inputs.get("prior_close") is not None:
        ctx.append((float(inputs["prior_close"]), "prior close"))
    if inputs.get("flip_all") is not None:
        ctx.append((float(inputs["flip_all"]), "house flip (all expiries)"))
    on = inputs.get("overnight") or {}
    return {"found": True, "version": VERSION, "when": inputs.get("when"), "basis": inputs.get("basis"),
            "spot": round(S, 1), "straddle": round(strad, 1), "regime": regime, "regime_word": regime_word(regime),
            "gamma_near_bn": round(gn / 1e9, 2), "vanna_m": round(vn / 1e6, 1), "roles": r,
            "rails": [round(rf - strad), round(rf + strad)], "rails15": [round(rf - 1.5 * strad), round(rf + 1.5 * strad)],
            "half": [round(rf - 0.5 * one), round(rf + 0.5 * one)] if one else None,
            "overnight": [round(on["low"]), round(on["high"])] if on.get("low") is not None else None,
            "context": [(round(p), lab) for p, lab in sorted(ctx, reverse=True)],
            "lean": lean(regime, r, tilt), "scenarios": scenarios(r, regime, vn, agr, S)}


# ---------------------------------------------------------------- Doc's letter -> roles + road map (comparison only)
_NUM = r"\d{1,2},\d{3}(?:\.\d+)?|\d{4}(?:\.\d+)?"
_KEYS = (("lid", ("lid",)), ("gate", ("gate", "door")), ("anchor", ("anchor",)), ("chop", ("chop", "working area",
         "battle", "where we start")), ("fast", ("speed up", "fast")), ("big", ("biggest",)), ("a", ("cushion", "floor")))


def _nums(s: str) -> list[float]:
    return [float(x.replace(",", "")) for x in re.findall(_NUM, s) if 1000 <= float(x.replace(",", "")) <= 20000]


def _section(text: str, head: str, stops: Sequence[str]) -> str:
    i = text.find(head)
    if i < 0:
        return ""
    body = text[i + len(head):]
    ends = [body.find(s) for s in stops if body.find(s) > 0]
    return body[: min(ends)] if ends else body[:2500]


def parse_doc(text: str) -> dict[str, Any]:
    """Doc's lean, levels by role, rails, paths and road map from his letter (formats of 12/15-12/17)."""
    out: dict[str, Any] = {"found": bool(text), "roles": {}, "levels": [], "scenarios": []}
    m = re.search(r"^\s*(?:LEAN|Lean):\s*(.+)$", text, re.M)
    if m:
        out["lean"] = m.group(1).strip()
    lv = _section(text, "LEVELS & LINES", ("🔒", "🎓", "🗂️", "CHEAT CARD", "BELOW THE LINE"))
    for line in lv.split("\n"):
        line = line.strip(" •\t")
        ns = _nums(line)
        if not ns:
            continue
        low = line.lower()
        role = next((r for r, keys in _KEYS if any(k in low for k in keys)), None)
        if "expected range" in low or "straddle" in low:
            role = "rails"
        out["levels"].append({"lo": min(ns[:2]), "hi": max(ns[:2]), "role": role, "text": line[:110]})
        if role and role not in out["roles"]:
            out["roles"][role] = {"lo": min(ns[:2]), "hi": max(ns[:2]), "text": line[:110]}
    pats = {"rails": r"(?:STRADDLE[^:\n]*|AM straddle[^:\n]*):\s*[^\n]*?(" + _NUM + r")\s*/\s*(" + _NUM + ")",
            "rails15": r"1\.5×:\s*(" + _NUM + r")\s*/\s*(" + _NUM + ")",
            "half": r"AM ½σ:\s*(" + _NUM + r")\s*/\s*(" + _NUM + ")",
            "overnight": r"OVERNIGHT:\s*(" + _NUM + r")\s*→\s*(" + _NUM + ")"}
    for key, p in pats.items():
        m = re.search(p, text)
        if m:
            a, b = (float(x.replace(",", "")) for x in m.groups())
            out[key] = [round(min(a, b)), round(max(a, b))]
    m = re.search(r"STRADDLE[^:\n]*:\s*~?(\d{2,3})|AM straddle\s*~?(\d{2,3})", text)
    if m:
        out["straddle"] = float(m.group(1) or m.group(2))
    for key, p in (("uppath", r"(?:UP PATH|Upside):\s*(.+)"), ("downpath", r"(?:DOWN PATH|Downside):\s*(.+)")):
        m = re.search(p, text)
        if m:
            out[key] = m.group(1).strip()[:90]
    road = _section(text, "ROAD MAP", ("🛠️", "TRADE CONSTRUCTION", "MARKET LAB", "🧪"))
    for line in road.split("\n"):              # his road-map zone bullets fill roles the LEVELS list left empty
        s0 = line.strip()
        if not s0.startswith("•"):
            continue
        s0 = s0.strip(" •\t")
        ns = _nums(s0)
        low = s0.lower()
        role = next((r for r, keys in _KEYS if any(k in low for k in keys)), None)
        if ns and role and role not in out["roles"]:
            out["roles"][role] = {"lo": min(ns[:2]), "hi": max(ns[:2]), "text": s0[:110]}
    for line in road.split("\n"):
        if line.strip().startswith("•"):
            continue
        s = line.strip(" •\t")
        if not s or not _nums(s):
            continue
        if re.search(r"\bIF\b|THEN|→|converts|gives way|clears|holds|reclaim", s):
            up = any(w in s.lower() for w in ("above", "converts", "clears", "reclaim", "up to"))
            down = any(w in s.lower() for w in ("below", "gives way", "lose", "lost", "under"))
            icon, c = ("▲", "g") if up and not down else ("▼", "r") if down and not up else ("◆", "n")
            if s.lower().startswith(("zones", "the battle")):
                continue
            out["scenarios"].append({"icon": icon, "c": c, "if": s[:160], "then": ""})
    out["scenarios"] = out["scenarios"][:6]
    return out


# ---------------------------------------------------------------- side by side
def _ours_role(p: Mapping, role: str) -> str:
    x = (p.get("roles") or {}).get(role)
    if not x:
        return "–"
    ag = " · ".join(f"{s} {a['k']} {'✓' if a['ok'] else '✗'}" for s, a in (x.get("agree") or {}).items())
    extra = "; ".join(t for t in (x.get("tape"),) if t)
    return _rng(x["lo"], x["hi"]) + (f" ({ag})" if ag else "") + (f" - {extra}" if extra else "")


def rows_side_by_side(p: Mapping, d: Mapping | None) -> list[tuple[str, str, str]]:
    """(role name, ours, Doc's) rows for the card and the text post."""
    d = d or {}
    dr = d.get("roles") or {}

    def doc(role: str) -> str:
        x = dr.get(role)
        return x["text"] if x else "–"

    def pair(v: Sequence | None) -> str:
        return f"{_k(v[0])} / {_k(v[1])}" if v else "–"

    out = [("lean", p.get("lean") or "–", d.get("lean") or "–")]
    for role in ("lid", "gate", "anchor", "chop", "fast", "big"):
        out.append((role, _ours_role(p, role), doc(role)))
    rr = p.get("roles") or {}
    up = " → ".join(_rng(rr[x]["lo"], rr[x]["hi"]) for x in ("lid", "up") if x in rr) or "–"
    dn = " → ".join(_rng(rr[x]["lo"], rr[x]["hi"]) for x in ("a", "b") if x in rr) or "–"
    out.append(("uppath", up, d.get("uppath") or "–"))
    out.append(("downpath", "A " + dn if dn != "–" else "–", d.get("downpath") or "–"))
    out.append(("a", _ours_role(p, "a"), doc("a")))
    out.append(("b", _ours_role(p, "b"), "–"))
    out.append(("up", _ours_role(p, "up"), "–"))
    ra = p.get("rails")                       # the morning rails: their own half width, not the straddle left now
    out.append(("rails", pair(ra) + (f" (±{(ra[1] - ra[0]) / 2:.0f})" if ra else ""), pair(d.get("rails"))
                + (f" (~{d['straddle']:.0f})" if d.get("straddle") else "")))
    out.append(("rails15", pair(p.get("rails15")), pair(d.get("rails15"))))
    out.append(("half", pair(p.get("half")), pair(d.get("half"))))
    out.append(("overnight", pair(p.get("overnight")), pair(d.get("overnight"))))
    ctx = " · ".join(f"{lab} {_k(v)}" for v, lab in p.get("context") or [])
    if ctx:
        out.append(("context", ctx, ""))
    return out


def _e(s: Any) -> str:  # noqa: ANN401
    return html.escape(str(s))


def plan_html(p: Mapping, d: Mapping | None) -> str:
    """The card section (replaces the old If / then box). Standard report look, text only, phone first."""
    if not p or not p.get("found"):
        return ""
    head = (f'<p class="cap">Built {_e(p.get("when"))} on {_e(p.get("basis"))} · SPX {_k(p.get("spot"))} · '
            f'{_e(p.get("regime_word"))}. Ours from our data; Doc from his letter, beside it for comparison only.</p>')
    rows = []
    for role, o, dc in rows_side_by_side(p, d):
        rows.append(f'<div class="card" style="padding:7px 10px;margin:4px 0"><b>{_e(ROLE_NAME.get(role, role))}</b>'
                    f'<div style="font-size:14px">Ours: {_e(o)}</div>'
                    + (f'<div style="font-size:14px;color:var(--mut)">Doc: {_e(dc)}</div>' if dc else "") + "</div>")
    ifs = "".join(f'<div class="card row"><span class="ic {x["c"]}">{_e(x["icon"])}</span><div><b>{_e(x["if"])}</b>'
                  f'{f"<span class=t>{_e(x["then"])}</span>" if x.get("then") else ""}</div></div>'
                  for x in p.get("scenarios") or [])
    dif = "".join(f'<div class="card row"><span class="ic {x["c"]}">{_e(x["icon"])}</span><div><b>{_e(x["if"])}</b></div></div>'
                  for x in (d or {}).get("scenarios") or [])
    body = (head + "".join(rows) + '<h2 style="font-size:15px;margin-top:10px">If / then - ours</h2>' + ifs
            + ('<h2 style="font-size:15px;margin-top:10px">If / then - Doc</h2>' + dif if dif else
               '<p class="cap">Doc\'s letter not in yet.</p>'))
    return f'<section class="band sec"><div class="wrap"><h2>Today\'s plan</h2>{body}</div></section>'


def changes(prev: Mapping | None, p: Mapping) -> list[str]:
    """What moved since the last build: regime, and each role's level."""
    if not prev:
        return []
    out = []
    if prev.get("regime") != p.get("regime"):
        out.append(f"gamma {regime_word(prev.get('regime'))} → {regime_word(p.get('regime'))}")
    a, b = prev.get("roles") or {}, p.get("roles") or {}
    for role in ("lid", "gate", "anchor", "a", "b", "up"):
        x, y = a.get(role), b.get(role)
        if x and y and (round(x["lo"]) != round(y["lo"]) or round(x["hi"]) != round(y["hi"])):
            out.append(f"{ROLE_NAME[role]} {_rng(x['lo'], x['hi'])} → {_rng(y['lo'], y['hi'])}")
        elif x and not y:
            out.append(f"{ROLE_NAME[role]} {_rng(x['lo'], x['hi'])} gone")
        elif y and not x:
            out.append(f"new {ROLE_NAME[role]} {_rng(y['lo'], y['hi'])}")
    return out or ["levels unchanged"]


def telegram_text(p: Mapping, d: Mapping | None, prev: Mapping | None) -> str:
    """The 12:00 / 14:00 post: plan text only (HTML parse mode), short lines for the phone."""
    lines = [f"<b>SPX plan {_e(p.get('when'))}</b> · SPX {_k(p.get('spot'))} · {_e(p.get('regime_word'))}"]
    ch = changes(prev, p)
    if ch:
        lines.append("<b>Changed:</b> " + _e("; ".join(ch)))
    for role, o, dc in rows_side_by_side(p, d):
        if role in ("rails15", "half", "overnight", "context", "b", "up", "big"):
            continue
        lines.append(f"<b>{_e(ROLE_NAME.get(role, role))}</b>: {_e(o)}" + (f"\n   Doc: {_e(dc)}" if dc and dc != "–" else ""))
    lines.append("<b>If / then</b>")
    for x in p.get("scenarios") or []:
        if x["if"] == "CAVEAT":
            continue
        lines.append(f"{x['icon']} {_e(x['if'])}" + (f" - {_e(x['then'])}" if x.get("then") else ""))
    return "\n".join(lines)
