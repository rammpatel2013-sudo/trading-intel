# ruff: noqa: E501, RUF001
"""price_map_card - card 1 of the SPX day plan: two tall bars on one price scale (2026-12-21, Mithil: "I like big bar").

Left bar = options, right bar = chart with volume by price; shaded rows = both agree; four tiles under them (dealer
hedging, priced-in move, gamma that runs out today, what is next if the switch breaks). Small gold title line only.
Input = market/price_map.build. Look: fear_kit ("Night"). No scripts. Descriptor only (rule 4).
"""
from __future__ import annotations

import html
import re
from collections.abc import Mapping, Sequence
from typing import Any

from trading_intel.report_pages import fear_kit as k

GREY, ROW, VOL = "#B4C0CC", "#263542", "#6F8496"
H, TOP = 746, 38                 # svg height, top of the bars
OX, TX = 430, 650                # left edge of the options bar / the chart bar
TONE = {"calm": (k.CALM, k.SKY), "hot": (k.HOT, k.ROSE), "mixed": (k.INK, ROW)}


def n0(x: float) -> str:
    return f"{x:,.0f}"


def rng(z: Mapping, short: bool = False) -> str:
    a, b = n0(z["lo"]), n0(z["hi"])
    if a == b:
        return a
    return f"{a}–{b[-2:]}" if short and a[:-2] == b[:-2] else f"{a}–{b}"


def tidy(centres: Sequence[float], gap: float, lo: float, hi: float) -> list[float]:
    """Label centres (top to bottom) moved apart to ``gap`` as evenly as possible, kept inside lo..hi."""
    groups: list[list[float]] = []                      # [sum of wished first positions, count]
    for i, c in enumerate(centres):
        groups.append([c - i * gap, 1])
        while len(groups) > 1 and groups[-2][0] / groups[-2][1] > groups[-1][0] / groups[-1][1]:
            a = groups.pop()
            groups[-1] = [groups[-1][0] + a[0], groups[-1][1] + a[1]]
    first = [g[0] / g[1] for g in groups for _ in range(int(g[1]))]
    n = len(first)
    return [min(max(v, lo), hi - (n - 1) * gap) + i * gap for i, v in enumerate(first)]


def fit(names: Sequence[str], num: str, room: float) -> tuple[str, int]:
    """Joined names + a font size (28 to 24) that fits beside the number; extra names drop off the end."""
    names = list(names)
    while True:
        t = ", ".join([names[0], *(x[:1].lower() + x[1:] if x.startswith(("Big", "Top", "Range", "Week", "Main", "Call")) else x for x in names[1:])])
        for sz in (28, 26, 24):
            if k.wide(num, sz) + k.wide(t, sz) * 0.93 + 10 <= room:
                return t, sz
        if len(names) == 1:
            return t, 24
        names.pop()


def headline(m: Mapping) -> str:
    f, c, z = m["floor"], m["ceiling"], m["inside"]
    if f and c:
        return f"Floor [{rng(f)}]. Ceiling {rng(c)}."
    if z:
        return f"Price sits on a shared level: {rng(z)}."
    if f:
        return f"Floor [{rng(f)}]. No shared ceiling near."
    if c:
        return f"Ceiling {rng(c)}. {{No shared floor near.}}"
    return "Options and chart do not line up today." if m["chart"] else "No chart levels stored today."


def bars_svg(m: Mapping) -> str:
    lo, hi = m["lo"], m["hi"]
    bot = H - 10
    y = lambda v: TOP + (hi - v) / (hi - lo) * (bot - TOP)  # noqa: E731
    b = ""
    for z in m["zones"]:
        a, c = max(y(z["hi"]) - 22, TOP - 6), min(y(z["lo"]) + 22, H)
        b += k.rect(20, a, 1040, c - a, ROW, 12)
    b += k.txt(400, 22, "OPTIONS", 28, k.GOLD, 800, "end") + k.txt(690, 22, "CHART", 28, k.GOLD, 800)
    a, c = m["rails"]
    b += k.rect(OX - 22, y(c), 56, y(a) - y(c), k.BAND, 8)
    sw = m["switch"]
    if sw:
        up, dn = min(max(sw[1], lo), hi), min(max(sw[0], lo), hi)
        b += k.rect(OX, TOP, 12, y(up) - TOP, k.CALM) + k.rect(OX, y(up), 12, y(dn) - y(up), GREY) + k.rect(OX, y(dn), 12, bot - y(dn), k.HOT)
    else:
        b += k.rect(OX, TOP, 12, bot - TOP, GREY)
    v = m["volume"]
    if v:
        n = max(20, round((bot - TOP) / 9))
        st = (hi - lo) / n
        got = []
        for i in range(n):
            p0, p1 = lo + i * st, lo + (i + 1) * st
            j0, j1 = int(p0 - v["base"]), int(p1 - v["base"])
            got.append(sum(v["vol"][max(j0, 0):max(j1, 0)]) / max(j1 - j0, 1))
        big = max(got) or 1
        for i, q in enumerate(got):
            t = y(lo + (i + 1) * st)
            b += k.rect(TX - 4 - 140 * q / big, t + 0.6, 140 * q / big, (bot - TOP) / n - 1.2, VOL)
    b += k.rect(TX, TOP, 12, bot - TOP, GREY)
    if m["value"]:
        p, q = (min(max(x, lo), hi) for x in m["value"])
        b += k.rect(TX, y(q), 12, y(p) - y(q), k.INK)
    s = m["spot"]
    b += k.path([(OX, y(s)), (TX + 6, y(s))], k.INK, 3, True)

    def side(items: Sequence[Mapping], left: bool) -> str:
        rows: list[tuple[float, Any]] = [(y((x["lo"] + x["hi"]) / 2), x) for x in items]
        if left:
            rows.append((y(s), None))
        rows.sort(key=lambda r: r[0])
        o = ""
        for (mid, x), ly in zip(rows, tidy([r[0] for r in rows], 41, TOP + 14, H - 16), strict=True):
            if x is None:
                o += k.txt(OX - 46, ly + 10, f"Now {n0(s)}", 28, k.GOLD, 800, "end")
                continue
            num = rng(x, True)
            c = k.INK
            if left and sw:
                e = (x["lo"] + x["hi"]) / 2
                c = k.CALM if e >= sw[1] - 0.5 else k.HOT if e <= sw[0] + 0.5 else GREY
            t, sz = fit(x["names"], num, 356 if left else 366)
            t = html.escape(t)
            ax, a1, a2 = (OX - 6, OX - 26, OX - 38) if left else (TX - 6, TX + 20, TX + 34)
            if x["hi"] - x["lo"] >= 1:
                o += k.rect(ax, y(x["hi"]) - 2, 24, y(x["lo"]) - y(x["hi"]) + 4, k.INK)
            else:
                o += k.rect(ax, mid - 2, 24, 4, k.INK)
            o += k.seg(a1, mid, a2, ly, k.MUT, 2)
            if left:
                o += f'<text x="{OX - 46}" y="{ly + 10:.0f}" font-size="{sz}" text-anchor="end" fill="{k.INK}" font-weight="500">{t} <tspan fill="{c}" font-weight="800">{num}</tspan></text>'
            else:
                o += f'<text x="{TX + 42}" y="{ly + 10:.0f}" font-size="{sz}" fill="{k.INK}" font-weight="500"><tspan font-weight="800">{num}</tspan> {t}</text>'
        return o

    b += side(m["options"], True) + side(m["chart"], False)
    b += k.dot(OX + 6, y(s), 17, k.GOLD, k.PAPER, 5) + k.dot(TX + 6, y(s), 17, k.GOLD, k.PAPER, 5)
    return k.svg(1080, H, b, "Options levels and chart levels on one price scale")


def next_level(m: Mapping, x: float, up: bool) -> Mapping | None:
    """The next agree zone past ``x``, else the next options level."""
    for side in (m["zones"], m["options"]):
        got = [z for z in side if (z["lo"] > x + 3 if up else z["hi"] < x - 3)]
        if got:
            return min(got, key=lambda z: abs((z["lo"] + z["hi"]) / 2 - x))
    return None


def tiles(m: Mapping) -> str:
    n, a, st = m["flips_n"], m["flips_above"], m["state"]
    if not n:
        one = ("mixed", "Dealer hedging", "No read", "No gamma flip stored today")
    else:
        where = f"Price is above all {n} flips" if a == n else f"Price is below all {n} flips" if a == 0 else f"Price is above {a} of {n} flips"
        if st == "mixed" and a in (0, n):
            where = "Flips and today’s strikes disagree"
        one = (st, "Dealer hedging", {"calm": "Slows moves", "hot": "Speeds moves", "mixed": "Mixed"}[st], where)
    lo, hi = m["rails"]
    two = ("calm", "Move still priced in" if m["live"] else "Priced-in move today", f"±{m['straddle']:.0f} points", f"{'Day range ' if m['live'] else ''}{n0(lo)} to {n0(hi)}")
    q = m["expiring"]
    three = (("mixed", "Runs out today", "No data", "Gamma by expiry not stored") if q is None else
             ("calm" if q < 0.3 else "hot", "Runs out today", f"{100 * q:.0f}%", f"of all SPX gamma: {'small' if q < 0.15 else 'medium' if q < 0.3 else 'big'}"))
    s, sw = m["spot"], m["switch"]
    if not sw:
        four = ("mixed", f"If {n0(lo)} breaks", "Past day range", "No gamma flip to lean on")
    else:
        down = s > sw[0]
        x = sw[0] if down else sw[1]
        z = next_level(m, x, not down)
        four = (("hot", f"If {n0(x)} breaks", f"{rng(z, True)} next" if z else "No level near", "Hedging adds to the drop") if down else
                ("calm", f"If {n0(x)} is won back", f"{rng(z, True)} next" if z else "No level near", "Hedging starts to slow moves"))

    def box(t: tuple[str, str, str, str]) -> str:
        c, f = TONE[t[0]]
        return (f'<div style="background: {f}; border-top: 8px solid {c}; padding: 12px 22px 16px; height: 142px; box-sizing: content-box">'
                f'<div style="font-size: 28px; line-height: 1.2; font-weight: 700; color: {k.INK}">{t[1]}</div>'
                f'<div style="font-size: 54px; line-height: 1.16; font-weight: 800; letter-spacing: -1px; white-space: nowrap; color: {c}">{t[2]}</div>'
                f'<div style="font-size: 28px; line-height: 1.25; margin-top: 4px; white-space: nowrap; color: {k.INK}">{t[3]}</div></div>')

    return f'<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin: 0 56px">{"".join(box(t) for t in (one, two, three, four))}</div>'


def card(m: Mapping, when: str, no: int = 1, total: int = 2) -> str:
    fib, v = m["fib"], m["volume"]
    d = lambda x: f"{x:%b} {x.day}"  # noqa: E731
    src = "Shaded rows = options and chart agree." + (f" Grey bars = volume since {d(v['since'])}." if v else "") + " "
    if fib:
        src += f"Fib = {d(fib['from'])} {'high' if fib['drop'] else 'low'} to {d(fib['to'])} {'low' if fib['drop'] else 'high'}. "
    src += (f"White = {m['prior_day']}’s value area. " if m["value"] else "") + "Dealer side assumed."
    h = f'''<div style="{k.ROOT}">
<div style="background: {k.HEAD}; padding: 14px 56px; display: flex; justify-content: space-between; font-size: 28px; line-height: 34px; font-weight: 700; color: {k.GOLD}"><span>{html.escape(when)}</span><span style="color: {k.MUT}">{no} / {total}</span></div>
<div id="body" style="padding: 14px 0 0; display: flex; flex-direction: column; gap: 10px"><div style="margin: 0 56px">{k.h1(headline(m))}</div>{bars_svg(m)}{tiles(m)}</div>
<div id="foot" style="margin-top: auto; padding: 8px 56px 14px; font-size: 24px; line-height: 1.28; color: {k.MUT}">{src}</div>
</div>'''
    h = re.sub(r"(?<=\d)-(?=day)", "&#8209;", h)         # tabular figures make a plain hyphen as wide as a digit
    h = h.replace("Priced-in", "Priced&#8209;in")
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>SPX map</title><style>{k.font_css()}body{{margin:0;background:{k.PAPER}}}</style></head><body>{h}</body></html>'
