# ruff: noqa: E501, RUF001
"""day_plan_pages - the SPX day plan as TWO house cards for Discord (2026-12-21, Mithil: "combine info from current
and your proposal", "only this image card, no text").

1 The SPX map (price_map_card, evening of 12/21, Mithil "I like big bar"): options bar + chart bar + four tiles, when
  the plan carries plan["map"]. Without it the first version below is drawn: one price bar, Doc's levels left, ours
  right, odds of closing past each.
2 "What happens next?"         where it may close (one bar), an if / then row per zone with the price ladder down the
                               left side, then Doc's own triggers.
Odds = a normal curve sized by the 0DTE straddle still left (sd = straddle x 1.2533) around price: a rough,
symmetric estimate for the 16:00 close, not a touch. Input = the plan dict of synthesis/day_plan.build, Doc's parsed
letter, the change list. Look: fear_kit ("Night"). Descriptor only (rule 4).
"""
from __future__ import annotations

import html
import math
import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from trading_intel.report_pages import fear_kit as k
from trading_intel.report_pages import price_map_card

DEEP = "#7A3B44"             # below the gate, outside the speed-up zone
MIXED = "#5B6B79"            # between the switches: neither calm nor stress
W = k.W


def n0(x: float) -> str:
    return f"{x:,.0f}"


def rng(z: Mapping) -> str:
    return n0(z["lo"]) if abs(z["hi"] - z["lo"]) < 1 else f"{n0(z['lo'])}–{n0(z['hi'])}"


def cdf(x: float, spot: float, straddle: float) -> float:
    """Chance (0-1) of a close below ``x``."""
    return 0.5 * (1 + math.erf((x - spot) / (max(straddle, 0.5) * math.sqrt(math.pi / 2)) / math.sqrt(2)))


def pct(p: float) -> str:
    v = 100 * p
    return "<1%" if v < 0.5 else ">99%" if v > 99.5 else f"{v:.0f}%"


def past(level: Mapping, spot: float, straddle: float) -> float:
    """Chance of a close beyond the level, seen from price (the far edge above, the near edge below)."""
    if (level["lo"] + level["hi"]) / 2 >= spot:
        return 1 - cdf(level["hi"], spot, straddle)
    return cdf(level["lo"], spot, straddle)


def clock(when: str | None) -> str:
    try:
        h, m = (int(v) for v in str(when).split(":"))
    except ValueError:
        return ""
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"


def turns_at_gate(plan: Mapping) -> bool:
    g = (plan.get("roles") or {}).get("gate") or {}
    return "flip" in str(g.get("why") or "")


def state(plan: Mapping, x: float) -> str:
    """'calm' / 'hot' / 'mixed' at price ``x``: price's own side has the day's regime, the far side of the flip the
    other one. Without a flip the whole range keeps the regime."""
    reg = {"pos": "calm", "neg": "hot"}.get(plan.get("regime") or "", "mixed")
    g = (plan.get("roles") or {}).get("gate")
    if not g or not turns_at_gate(plan) or reg == "mixed":
        return reg
    spot, flip = plan["spot"], g["lo"]
    below = x < flip
    if (spot < flip) == below:
        return reg
    other = "hot" if below else "calm"           # short gamma sits below the flip, long gamma above it
    return other


COLOR = {"calm": (k.CALM, k.SKY), "hot": (k.HOT, k.ROSE), "mixed": (k.MUT, "#22303C")}


# ---------------------------------------------------------------- card 1
def stack(want: Sequence[float], size: Sequence[float], lo: float, hi: float) -> list[float]:
    """Top edges (px, in the given order = top to bottom) that never overlap and stay inside lo..hi."""
    y = []
    for w, s in zip(want, size, strict=True):
        y.append(max(w, y[-1] + size[len(y) - 1] if y else lo))
    floor = hi
    for i in range(len(y) - 1, -1, -1):
        y[i] = min(y[i], floor - size[i])
        floor = y[i]
    return y


def our_items(plan: Mapping) -> list[dict[str, Any]]:
    """Our lines, high to low: name, one plain sentence, colour, whether it carries odds."""
    r, spot = plan.get("roles") or {}, plan["spot"]
    anchor = r.get("anchor")
    out: list[dict[str, Any]] = []

    def add(role: str, name: str, sub: str) -> None:
        z = r.get(role)
        if not z or any(abs(z["lo"] - o["lo"]) < 1 and abs(z["hi"] - o["hi"]) < 1 for o in out):
            return
        tape = str(z.get("tape") or "")
        m = re.match(r"customers (sold|bought) (calls|puts)", tape)
        if m:
            sub = f"People {m[1]} {m[2]} here"
        out.append({"lo": z["lo"], "hi": z["hi"], "name": name, "sub": sub, "role": role})

    add("lid", "Lid", "Dealers sell here")
    if r.get("gate"):
        g, reg = r["gate"], plan.get("regime")
        up = g["lo"] >= spot
        sub = ("Above it, moves slow down" if up and reg == "neg" else "Past it, hedging changes side" if up
               else "Below it, moves speed up") if turns_at_gate(plan) else "Through it, moves speed up"
        add("gate", "Gate", sub)
    add("a", "Floor", "Dealers buy here")
    add("up", "Next lid", "Next stop above the lid")
    add("b", "Floor 2", "Next stop below the floor")
    if anchor:
        host = next((o for o in out if o["lo"] <= anchor["lo"] <= o["hi"]), None)
        if host:
            host["sub"] += f". Pulls price to {n0(anchor['lo'])}" if host["hi"] > host["lo"] else ". Pulls price in"
        else:
            add("anchor", "Magnet", "Price drifts back to it")
    rails = plan.get("rails")
    if rails:
        for v, name, word in ((rails[1], "Day top", "high"), (rails[0], "Day low", "low")):
            near = next((o for o in out if min(abs(o["lo"] - v), abs(o["hi"] - v)) <= max(3, 0.0006 * spot)), None)
            if near:
                near["sub"] += f". Day range {word} {n0(v)}"
            else:
                out.append({"lo": v, "hi": v, "name": name, "sub": f"{'Top' if word == 'high' else 'Bottom'} of the full-day range", "role": "rail"})
    return sorted(out, key=lambda o: -(o["lo"] + o["hi"]))


DOC_NAME = {"lid": "His lid", "gate": "His gate", "anchor": "His anchor", "chop": "His chop zone", "fast": "His fast zone",
            "big": "His biggest", "a": "His cushion", "rails": "His straddle"}


def doc_items(doc: Mapping | None, lo: float, hi: float) -> list[dict[str, Any]]:
    """Doc's levels that fit the price bar (max 5), named by the role his words gave them."""
    out = []
    for x in (doc or {}).get("levels") or []:
        if not (lo <= x["lo"] and x["hi"] <= hi) or x["hi"] - x["lo"] > 0.5 * (hi - lo):
            continue
        name = DOC_NAME.get(x.get("role") or "")
        if not name:
            t = re.sub(r"^[\d,.\s–-]+:?\s*", "", str(x.get("text") or "")).strip()
            t = re.split(r"[.,;(]| and ", t)[0].strip()
            name = t[:1].upper() + t[1:] if 0 < len(t) <= 18 else "His level"
        if not any(abs(o["lo"] - x["lo"]) < 1 and abs(o["hi"] - x["hi"]) < 1 for o in out):
            out.append({"lo": x["lo"], "hi": x["hi"], "name": name})
    return sorted(out[:5], key=lambda o: -(o["lo"] + o["hi"]))


def headline(plan: Mapping) -> str:
    g = (plan.get("roles") or {}).get("gate")
    near = bool(g) and abs(g["lo"] - plan["spot"]) <= max(0.35 * plan["straddle"], 0.0011 * plan["spot"])
    if plan.get("regime") == "pos":
        return "[Calm], but the gate is close" if near else "[Calm]: moves should stay small"
    if plan.get("regime") == "neg":
        return "{Jumpy}, and price is at the gate" if near else "{Jumpy}: moves can run today"
    return "Mixed: no clear push either way"


def lean_words(plan: Mapping) -> str:
    """The plan's lean in plain words + what customers did today."""
    t = html.escape(str(plan.get("lean") or "No clear levels yet"))
    main, _, tilt = t.partition(";")
    for a, b in (("Chop / pin ", "slow chop, "), ("Trend risk - lean with the break", "moves can run; watch the break"),
                 ("Mixed - chop ", "mixed, chop "), ("Capped at the lid", "held under the lid"), ("Supported at A", "held up at the floor"),
                 ("Pin near", "price should stick near")):
        main = main.replace(a, b)
    m = re.search(r"net (selling|buying) calls, (selling|buying) puts", tilt)
    extra = ""
    if m:
        w = {"selling": "sellers", "buying": "buyers"}
        extra = (f" Customers are net {w[m[1]]} of both calls and puts today." if m[1] == m[2]
                 else f" Customers are net {w[m[1]]} of calls and {w[m[2]]} of puts today.")
    return main.strip() + "." + extra


def card1(plan: Mapping, doc: Mapping | None, changed: Sequence[str] | None, when: str) -> str:
    spot, st, r = plan["spot"], plan["straddle"], plan.get("roles") or {}
    ours = our_items(plan)
    ends = [spot, *(o["lo"] for o in ours), *(o["hi"] for o in ours)]
    pad = max(4.0, 0.07 * (max(ends) - min(ends)))
    lo, hi = min(ends) - pad, max(ends) + pad
    note = "; ".join(changed or [])
    note = "" if note in ("", "levels unchanged") else note
    h = 800 if note else 846
    top, bx, bw, lx = 44, 292, 64, 390
    y = lambda v: top + (hi - v) / (hi - lo) * (h - top - 8)  # noqa: E731
    b = k.txt(250, 24, "DOC", 26, k.MUT, 800, "end") + k.txt(lx, 24, "OURS", 26, k.MUT, 800) + k.txt(W, 24, "CLOSES PAST IT", 26, k.MUT, 800, "end")

    def rect(a: float, c: float, f: str, x: float = bx, w: float = bw) -> str:
        return f'<rect x="{x}" y="{y(a):.1f}" width="{w}" height="{max(y(c) - y(a), 3):.1f}" fill="{f}"></rect>'

    fill = {"calm": k.BAND, "hot": DEEP, "mixed": MIXED}
    cut = r["gate"]["lo"] if r.get("gate") and turns_at_gate(plan) and lo < r["gate"]["lo"] < hi else None
    for a, c in ((hi, cut), (cut, lo)) if cut else ((hi, lo),):
        b += rect(a, c, fill[state(plan, (a + c) / 2)])
    fast = r.get("fast")
    if fast and fast["lo"] < hi and fast["hi"] > lo:
        b += rect(min(fast["hi"], hi), max(fast["lo"], lo), k.HOT)
    rows = [{"y": y((o["lo"] + o["hi"]) / 2) - 30, "s": 78, "o": o} for o in ours]
    rows.append({"y": y(spot) - 22, "s": 44, "o": None})
    if fast:
        rows.append({"y": y((fast["lo"] + fast["hi"]) / 2) - 18, "s": 40, "o": "fast"})
    rows.sort(key=lambda q: q["y"] + q["s"] / 2)
    for q, t in zip(rows, stack([q["y"] for q in rows], [q["s"] for q in rows], 34, h), strict=True):
        o = q["o"]
        if o is None:
            b += k.txt(lx, t + 34, f"{n0(spot)}  Price now", 32, k.GOLD, 800)
        elif o == "fast":
            b += k.txt(lx, t + 28, f"{rng(fast)}  Speed-up zone", 28, k.HOT, 700)
        else:
            mid = (o["lo"] + o["hi"]) / 2
            c = COLOR[state(plan, mid if o["role"] != "gate" else o["lo"] - 1)][0]
            if o["hi"] - o["lo"] >= 1:
                b += rect(o["hi"], o["lo"], k.INK, bx - 8, bw + 18)
            else:
                b += k.path([(bx - 8, y(mid)), (bx + bw + 10, y(mid))], k.INK, 4)
            b += k.path([(bx + bw + 10, y(mid)), (lx - 10, t + 28)], k.MUT, 2)
            b += (f'<text x="{lx}" y="{t + 42:.0f}" font-size="40" font-weight="800" fill="{k.INK}">{rng(o)}'
                  f'<tspan dx="14" font-size="28" font-weight="700" fill="{c}">{o["name"]}</tspan></text>')
            b += k.txt(lx, t + 73, o["sub"], 26, k.MUT) + k.txt(W, t + 42, html.escape(pct(past(o, spot, st))), 44, k.INK, 800, "end")
    b += k.dot(bx + bw / 2, y(spot), 17, k.GOLD, k.PAPER, 4)
    ds = doc_items(doc, lo, hi)
    for o, t in zip(ds, stack([y((o["lo"] + o["hi"]) / 2) - 28 for o in ds], [72.0] * len(ds), 34, h), strict=True):
        a, c = y(o["hi"]), y(o["lo"])
        b += k.path([(262, a), (276, a), (276, c), (262, c)], k.MUT, 3) if c - a > 4 else k.path([(256, t + 27), (278, (a + c) / 2)], k.MUT, 4)
        b += k.txt(250, t + 32, rng(o), 32, k.INK, 800, "end") + k.txt(250, t + 63, html.escape(o["name"]), 26, k.MUT, 500, "end")
    if not ds:
        b += k.txt(250, 70, "No level here", 26, k.MUT, 500, "end")
    body = k.h1(headline(plan))
    if note:
        for a, c in (("A ", "Floor "), ("B ", "Floor 2 "), ("Up ", "Next lid "), ("Anchor ", "Magnet ")):
            note = re.sub(rf"(^|; |new ){a}", rf"\g<1>{c}", note)
        body += f'<div style="font-size: 28px; line-height: 1.3; font-weight: 600; color: {k.GOLD}">Changed: {html.escape(note)}</div>'
    body += k.svg(W, h, b, "Price bar with Doc's levels, our levels and the odds of closing past each")
    body += k.take("Our lean:", lean_words(plan))
    on = plan.get("overnight")
    src = (("Overnight range " + f"{n0(on[0])}–{n0(on[1])}. " if on else "") + "Blue = moves slow down. Coral = moves speed up. "
           + ("Open interest + today’s volume." if "volume" in str(plan.get("basis")) and "no volume" not in str(plan.get("basis")) else "This morning’s open interest, no volume yet."))
    return k.card("Where are the key prices?", when, body, src, 1, 2, gap=14)


# ---------------------------------------------------------------- card 2
def edges(plan: Mapping) -> list[dict[str, Any]]:
    """The prices that split the day, high to low: top of the lid, the gate, bottom of the floor (day range when a
    side has none). Two closer than 3 pts or 15% of the straddle left count as one (lid and floor win)."""
    r, spot, rails = plan.get("roles") or {}, plan["spot"], plan.get("rails") or [None, None]
    out = [{"role": "lid", "v": r["lid"]["hi"]}] if r.get("lid") else [{"role": "top", "v": rails[1]}] if rails[1] and rails[1] > spot else []
    out += [{"role": "a", "v": r["a"]["lo"]}] if r.get("a") else [{"role": "low", "v": rails[0]}] if rails[0] and rails[0] < spot else []
    g = r.get("gate")
    if g and all(abs(g["lo"] - e["v"]) >= max(3, 0.15 * plan["straddle"]) for e in out) and abs(g["lo"] - spot) >= 1:
        out.append({"role": "gate", "v": g["lo"]})
    return sorted(out, key=lambda e: -e["v"])


def zones(plan: Mapping) -> list[dict[str, Any]]:
    """Zones between the edges, high to low: {hi, lo, p, here, by} - ``by`` = the edge you cross to get in."""
    es, spot, st = edges(plan), plan["spot"], plan["straddle"]
    out = []
    for i in range(len(es) + 1):
        hi, lo = es[i - 1] if i else None, es[i] if i < len(es) else None
        p = (cdf(hi["v"], spot, st) if hi else 1.0) - (cdf(lo["v"], spot, st) if lo else 0.0)
        here = (hi is None or spot <= hi["v"]) and (lo is None or spot > lo["v"])
        out.append({"hi": hi, "lo": lo, "p": p, "here": here, "by": None if here else (lo if lo and lo["v"] >= spot else hi)})
    return out


def color_of(plan: Mapping, z: Mapping) -> str:
    x = plan["spot"] if z["here"] else z["by"]["v"] + (1 if z["by"]["v"] >= plan["spot"] else -1)
    return state(plan, x)


def words(plan: Mapping, z: Mapping) -> tuple[str, str, str, str]:
    """(short name for the bar, if, then, what must agree) for one zone."""
    r, rails, neg_v = plan.get("roles") or {}, plan.get("rails") or [None, None], (plan.get("vanna_m") or 0) < 0
    if z["here"]:
        t = (f"If it stays {n0(z['lo']['v'])} to {n0(z['hi']['v'])}" if z["lo"] and z["hi"]
             else f"If it stays above {n0(z['lo']['v'])}" if z["lo"] else f"If it stays below {n0(z['hi']['v'])}" if z["hi"] else "All day")
        return {"calm": ("Slow chop", t, "Slow chop. Dealers sell rises and buy dips.", ""),
                "hot": ("Jumpy", t, "Jumpy. Small pushes can turn into bigger ones.", "")}.get(
            state(plan, plan["spot"]), ("Mixed", t, "Mixed. No clear push either way.", ""))
    e = z["by"]
    up = e["v"] >= plan["spot"]
    role = r.get({"lid": "lid", "a": "a", "gate": "gate"}.get(e["role"], ""))
    ag = (role or {}).get("agree") or {}
    need = "Needs " + " + ".join(f"{s} {a['k']}" for s, a in ag.items()) if ag else ""
    weak = [s for s, a in ag.items() if not a["ok"]]
    need += f" ({' and '.join(weak)}: no level there)" if weak else ""
    t = f"If it breaks {'above' if up else 'below'} {n0(e['v'])}"
    beyond = z["hi"] if up else z["lo"]
    nxt = beyond["v"] if beyond else (r["up"]["lo"] if up and r.get("up") else r["b"]["hi"] if not up and r.get("b") else rails[1] if up else rails[0])
    ok = nxt is not None and ((nxt > e["v"] + 2) if up else (nxt < e["v"] - 2))
    go = f"Next stop is {n0(nxt)}." if ok else ""
    if e["role"] == "gate":
        calm = state(plan, e["v"] + (1 if up else -1)) == "calm"
        s = "Moves slow down." if calm else "Moves speed up." if up else "Drops speed up."
        return ("Slows down" if calm else "Speeds up", t, f"{s} {go}".strip(), need)
    if up:
        s = f"Room opens toward {n0(nxt)}." if ok else "Past the day’s range."
        s += " If fear falls too, " + ("dealers sell and slow it." if neg_v else "dealers buy and help it up.")
        return ("Opens up", t, s, need)
    s = "Fear rises, and dealers buy, which slows it." if neg_v else "Fear rises, so dealers sell more too."
    return ("Drops", t, f"{s} {go}".strip(), need)


def doc_rows(doc: Mapping | None) -> list[tuple[str, str]]:
    """Doc's own if / then lines, cut to 'trigger' and 'result' (max 3)."""
    out = []
    for x in (doc or {}).get("scenarios") or []:
        t = re.sub(r"\s+", " ", str(x.get("if") or "")).strip()
        m = re.split(r",?\s*\bTHEN\b\s*|\s*→\s*", t, maxsplit=1)
        if len(m) < 2:
            continue
        a, c = re.sub(r"^IF\s+|^(Above|Below):\s*", "", m[0]).strip(), re.split(r"[:.] |, and |, with ", m[1])[0].strip(" .,")
        if not a or not c:
            continue
        cap = lambda s, n: (s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…")  # noqa: E731
        out.append((cap(a[:1].upper() + a[1:], 34), cap(c[:1].upper() + c[1:], 40)))
    return out[:3]


def pic(kind: str, c: str) -> str:
    """The small move drawing: up through a line, chop between two, down through a line."""
    lines, pts = {"up": ([42], [(4, 84), (34, 54), (56, 68), (88, 36), (104, 46), (142, 8)]),
                  "chop": ([14, 90], [(4, 60), (28, 26), (54, 76), (80, 28), (106, 74), (140, 42)]),
                  "down": ([40], [(4, 14), (32, 34), (56, 20), (86, 52), (102, 44), (142, 92)])}[kind]
    b = "".join(k.path([(0, q), (150, q)], k.INK, 3, True) for q in lines)
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    b += k.path(pts[:-1], c, 6) + k.arrow(x0, y0, x1 - x0, y1 - y0, c)
    return f'<div style="flex: none">{k.svg(150, 104, b, kind)}</div>'


def row(plan: Mapping, z: Mapping, first: bool) -> str:
    c, tint = COLOR[color_of(plan, z)]
    _, t, then, need = words(plan, z)
    up = not z["here"] and z["by"]["v"] >= plan["spot"]
    num = "position: absolute; left: -104px; width: 92px; text-align: right; font-weight: 800; line-height: 1; letter-spacing: -.5px"
    lab = ""
    if z["hi"]:
        lab = f'<div style="{num}; top: -6px; transform: translateY(-50%); font-size: 34px; color: {k.INK}">{n0(z["hi"]["v"])}</div>'
    elif first and not z["here"]:
        r, rails = plan.get("roles") or {}, plan.get("rails") or [None, None]
        v = r["up"]["lo"] if r.get("up") else rails[1]
        if v and v > z["lo"]["v"] + 2:
            lab = f'<div style="{num}; top: 0; font-size: 34px; color: {k.INK}">{n0(v)}</div>'
    if z["here"]:
        q = (z["hi"]["v"] - plan["spot"]) / (z["hi"]["v"] - z["lo"]["v"]) if z["hi"] and z["lo"] else 0.5
        q = 100 * min(max(q, 0.36), 0.64)          # keeps the price clear of the two edge labels
        lab += (f'<div style="position: absolute; left: -7px; top: {q:.0f}%; width: 34px; height: 34px; box-sizing: border-box; margin-top: -17px; border-radius: 17px; background: {k.GOLD}; border: 4px solid {k.PAPER}"></div>'
                f'<div style="{num}; top: {q:.0f}%; margin-top: -14px; font-size: 28px; color: {k.GOLD}">{n0(plan["spot"])}</div>')
    ask = f'<div style="font-size: 26px; line-height: 1.25; color: {k.MUT}; margin-top: 4px">{need}</div>' if need else ""
    return (f'<div style="position: relative; margin-left: 104px; background: {tint}; border-left: 20px solid {c}; padding: 14px 20px; display: flex; gap: 22px; align-items: center">'
            f'<div style="position: absolute; left: -20px; top: 0; bottom: 0; width: 0">{lab}</div>{pic("chop" if z["here"] else "up" if up else "down", c)}'
            f'<div><div style="font-size: 32px; font-weight: 800; line-height: 1.2; color: {c}">{t}</div>'
            f'<div style="font-size: 28px; line-height: 1.28; margin-top: 4px; color: {k.INK}">{then}</div>{ask}</div></div>')


def odds_bar(plan: Mapping, zs: Sequence[Mapping]) -> str:
    """Left = lowest close. Block width = odds, the prices sit on the dividers."""
    b, x, items = "", 0.0, []
    for z in reversed(zs):
        w, st = W * z["p"], color_of(plan, z)
        c = {"calm": k.BAND if z["here"] else k.CALM, "hot": k.HOT if z["here"] or z["by"]["role"] == "gate" else DEEP, "mixed": MIXED}[st]
        ink = k.ON if c in (k.HOT, k.CALM) else k.INK
        if w > 0.5:
            b += f'<rect x="{x:.1f}" y="0" width="{w:.1f}" height="92" fill="{c}"></rect>'
        name = words(plan, z)[0]
        if w >= 84:
            named = w >= k.wide(name, 26) + 12
            b += k.txt(x + w / 2, 46 if named else 60, pct(z["p"]), 42, ink, 800, "middle") + (k.txt(x + w / 2, 78, name, 26, ink, 700, "middle") if named else "")
        x += w
        if z["hi"]:
            items.append((min(max(x, 2), W - 2), n0(z["hi"]["v"]), 32))
    for q, _, _ in items:
        b += k.path([(q, 0), (q, 108)], k.INK, 4)
    b += f'<path d="M{W / 2} 94L{W / 2 - 11} 112H{W / 2 + 11}Z" fill="{k.GOLD}"></path>'
    items.append((W / 2, f"{n0(plan['spot'])} now", 28))
    for (_, t, s), q in zip(items, k.spread(items, 0, W), strict=True):
        b += k.txt(q, 140, t, s, k.GOLD if s == 28 else k.INK, 800, "middle")
    return k.svg(W, 160, b, "Where it may close: block width is the odds")


def card2(plan: Mapping, doc: Mapping | None, when: str) -> str:
    zs = zones(plan)
    best = max(zs, key=lambda z: z["p"])
    where = (f"{n0(best['lo']['v'])} to {n0(best['hi']['v'])}" if best["lo"] and best["hi"]
             else f"above {n0(best['lo']['v'])}" if best["lo"] else f"below {n0(best['hi']['v'])}" if best["hi"] else "near price")
    o, c = ("{", "}") if color_of(plan, best) == "hot" else ("[", "]")
    top = f"Most likely close: {o}{where}{c}" if best["p"] >= 0.5 else "Wide open: no zone has even odds"
    body = k.h1(top) + odds_bar(plan, zs)
    body += f'<div style="display: flex; flex-direction: column; gap: 12px">{"".join(row(plan, z, i == 0) for i, z in enumerate(zs))}</div>'
    dr = doc_rows(doc)
    if dr:
        lines = "".join(f'<div style="display: flex; gap: 16px; font-size: 27px; line-height: 1.3; color: {k.INK}"><b style="flex: none; width: 380px">{html.escape(a)}</b><span>{html.escape(t)}</span></div>' for a, t in dr)
        body += f'<div style="background: {k.HEAD}; padding: 14px 24px 16px; display: flex; flex-direction: column; gap: 5px"><div style="font-size: 28px; font-weight: 800; color: {k.GOLD}">What Doc is watching</div>{lines}</div>'
    src = f"Odds are for the 4 PM close, a rough estimate from the straddle (±{plan['straddle']:.1f} pts left). Not odds of a touch. Dealer side is assumed."
    return k.card("What happens next?", when, body, src, 2, 2, gap=14)


def pages(plan: Mapping, doc: Mapping | None, changed: Sequence[str] | None, day: date) -> list[tuple[str, str]]:
    """[(file name, html)] for fear_kit.shoot."""
    t = clock(plan.get("when"))
    when = f"SPX plan · {day:%a %b} {day.day} · {t}".strip(" ·")
    stem = f"spx_plan_{day:%Y%m%d}_{str(plan.get('when') or 'now').replace(':', '')}"
    m = plan.get("map")
    one = price_map_card.card(m, f"SPX map · {day:%a %b} {day.day} · {t}".strip(" ·")) if m else card1(plan, doc, changed, when)
    return [(f"{stem}_1", one), (f"{stem}_2", card2(plan, doc, when))]
