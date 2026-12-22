# ruff: noqa: E501, RUF001
"""stock_map_card - the first picture of "swing NVDA" (2026-12-22): options bar, price graph with its trend lines and the
chart levels on ONE price scale, shaded where options and chart agree, four tiles under it.
Input = market/stock_map.build. Look: fear_kit ("Night"), same family as price_map_card (SPX). No scripts, no I/O.
"""
from __future__ import annotations

import html
import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from trading_intel.report_pages import fear_kit as k
from trading_intel.report_pages.price_map_card import GREY, ROW, TONE, tidy

VOL = "#53687A"
LINE = {20: k.GOLD, 50: "#C9A7FF", 200: "#F2F6FA", "vwap": "#7BE0AD"}
H, TOP, BOT = 722, 12, 680
OX, X0, X1 = 322, 366, 846            # options bar, first candle, right edge of the graph


def digits(m: Mapping) -> int:
    """Decimals so that neighbouring levels stay different numbers."""
    span = m["hi"] - m["lo"]
    return 0 if span >= 40 else 1 if span >= 6 else 2


def num(v: float, d: int) -> str:
    return f"{v:,.{d}f}"


def rng(z: Mapping, d: int) -> str:
    a, b = num(z["lo"], d), num(z["hi"], d)
    return a if a == b else f"{a}–{b}"


def short(z: Mapping, d: int) -> str:
    """A level's number beside the bar: one number when two would run off the card."""
    t = rng(z, d)
    return t if len(t) <= 7 else num((z["lo"] + z["hi"]) / 2, d)


def _d(x: date) -> str:
    return f"{x:%b} {x.day}"


def headline(m: Mapping) -> str:
    d = digits(m)
    t = {"up": "[Uptrend].", "down": "{Downtrend}.", "mixed": "No clear trend."}[m["trend"]]
    f, c, z = m["floor"], m["ceiling"], m["inside"]
    if z:
        return f"{t} Testing {rng(z, d)} now."
    if f and c:
        return f"{t} Floor {rng(f, d)}, ceiling {rng(c, d)}." if len(rng(f, d) + rng(c, d)) <= 15 else f"{t} Between {num(f['hi'], d)} and {num(c['lo'], d)}."
    if f:
        return f"{t} Floor {rng(f, d)}."
    if c:
        return f"{t} Ceiling {rng(c, d)}."
    return f"{t} No shared level near." if m["options"] else f"{t} No options on this one."


def _name(names: Sequence[str], room: int) -> str:
    names = [x for x in names if x != "Big strike"] or list(names)      # a wall is a big strike already
    t = names[0]
    for x in names[1:]:
        n = f"{t}, {x[:1].lower() + x[1:]}"
        if len(n) > room:
            break
        t = n
    return html.escape(t)


def graph(m: Mapping) -> str:
    lo, hi, bars, px, d = m["lo"], m["hi"], m["bars"], m["price"], digits(m)
    y = lambda v: TOP + (hi - v) / (hi - lo) * (BOT - TOP)  # noqa: E731
    n = len(bars)
    st = (X1 - X0) / max(n, 1)
    x = lambda i: X0 + (i + 0.5) * st  # noqa: E731
    b = ""
    for z in m["zones"]:
        a, c = max(y(z["hi"]) - 15, 0), min(y(z["lo"]) + 15, BOT + 12)
        b += k.rect(20, a, 1040, c - a, ROW, 12)
    s = (hi - lo) / 46
    vp = [sum((q[5] or 0) * max(0.0, min(q[2], lo + (i + 1) * s) - max(q[3], lo + i * s)) / max(q[2] - q[3], 1e-9) for q in m["vol"]) for i in range(46)]
    big = max(vp) or 1
    for i, v in enumerate(vp):
        if v:
            b += k.rect(X1 + 4 - 120 * v / big, y(lo + (i + 1) * s) + 0.5, 120 * v / big, (BOT - TOP) / 46 - 1, VOL)

    def line(vals: Sequence[float | None], c: str, w: float, dash: bool = False) -> str:
        out, run = "", []
        for i, v in enumerate([*vals, None]):
            if v is not None and i < n and lo <= v <= hi:
                run.append((x(i), y(v)))
            else:
                out += k.path(run, c, w, dash) if len(run) > 1 else ""
                run = []
        return out

    b += line(m["sma"][200], LINE[200], 3, True) + line(m["sma"][50], LINE[50], 4) + line(m["sma"][20], LINE[20], 4)
    if m["vwap"]:
        b += line(m["vwap"]["series"], LINE["vwap"], 4)
    w = min(max(0.6 * st, 3), 12)
    for i, q in enumerate(bars):
        c = k.CALM if q[4] >= q[1] else k.HOT
        top, bot = y(max(q[1], q[4])), y(min(q[1], q[4]))
        b += k.seg(x(i), y(q[2]), x(i), y(q[3]), c, 2) + k.rect(x(i) - w / 2, top, w, max(bot - top, 2), c)
    b += k.path([(OX if m["options"] else X0, y(px)), (X1 + 6, y(px))], k.INK, 2, True)

    if m["options"]:
        if m["move"]:
            a, z = min(px + m["move"], hi), max(px - m["move"], lo)
            b += k.rect(OX - 12, y(a), 36, y(z) - y(a), k.BAND, 6)
        fl = m["flip"]
        if fl:
            q = min(max(fl, lo), hi)
            b += k.rect(OX, TOP, 12, y(q) - TOP, k.CALM) + k.rect(OX, y(q), 12, BOT - y(q), k.HOT)
        else:
            b += k.rect(OX, TOP, 12, BOT - TOP, GREY)
        mids = [y((o["lo"] + o["hi"]) / 2) for o in m["options"]]
        for o, my, ly in zip(m["options"], mids, tidy(mids, 36, 12, BOT), strict=True):
            v = (o["lo"] + o["hi"]) / 2
            c = k.INK if not fl else k.CALM if v > fl + 1e-9 else k.HOT
            t = short(o, d)
            b += k.rect(OX - 6, my - 2, 24, 4, k.INK) + k.seg(OX - 14, my, OX - 28, ly, k.MUT, 2)
            b += (f'<text x="{OX - 34}" y="{ly + 9:.0f}" font-size="26" text-anchor="end" fill="{k.INK}" font-weight="500">{_name(o["names"], 21 - len(t))} '
                  f'<tspan fill="{c}" font-weight="800">{t}</tspan></text>')
        b += k.dot(OX + 6, y(px), 13, k.GOLD, k.PAPER, 4)
    else:
        b += k.txt(56, 330, "No listed", 28, k.MUT, 600) + k.txt(56, 366, "options", 28, k.MUT, 600)

    paint = {"20-day": LINE[20], "50-day": LINE[50], "200-day": LINE[200], "VWAP": LINE["vwap"]}
    up = [o for o in m["off"] if o["up"]]
    dn = [o for o in m["off"] if not o["up"]]
    for i, o in enumerate(up):
        b += k.txt(X1 + 30, TOP + 10 + 32 * i, f"↑ {num(o['v'], d)} {o['name']}", 24, paint[o["name"]], 700)
    for i, o in enumerate(dn):
        b += k.txt(X1 + 30, BOT + 6 - 32 * i, f"↓ {num(o['v'], d)} {o['name']}", 24, paint[o["name"]], 700)
    mids = [y((c["lo"] + c["hi"]) / 2) for c in m["chart"]]
    for o, my, ly in zip(m["chart"], mids, tidy(mids, 34, 12 + 34 * len(up), BOT - 34 * len(dn)), strict=True):
        c = next((paint[q] for q in o["names"] if q in paint), GREY)
        t = short(o, d)
        b += k.seg(X1 + 8, my, X1 + 24, ly, c, 3)
        b += f'<text x="{X1 + 30}" y="{ly + 9:.0f}" font-size="24" fill="{k.INK}" font-weight="500"><tspan fill="{c}" font-weight="800">{t}</tspan> {_name(o["names"], 14 - len(t))}</text>'
    b += k.dot(x(n - 1), y(px), 8, k.GOLD, k.PAPER, 3)
    for i in sorted({0, n // 3, 2 * n // 3, n - 1}):
        b += k.txt(x(i), H - 10, _d(date.fromisoformat(str(bars[i][0])[:10])), 24, k.MUT, 500, "middle")
    return k.svg(1080, H, b, f"{m['sym']}: options levels, price and chart levels on one scale")


def tiles(m: Mapping) -> str:
    d, h = digits(m), m["hedge"]
    one = ({"up": "calm", "down": "hot"}.get(m["trend"], "mixed"), "Trend", {"up": "Up", "down": "Down"}.get(m["trend"], "Mixed"), m["why"])
    if not h or h["share"] is None:
        two = ("mixed", "Dealer hedging", "No read", "No options data for this one")
    else:
        q = 100 * h["share"]
        p = "Under 0.1%" if q < 0.1 else f"{q:.1f}%" if q < 10 else f"{q:.0f}%"
        two = ({"small": "mixed"}.get(h["state"], h["state"]), "Dealer hedging",
               {"small": "Too small", "calm": "Slows moves", "hot": "Speeds moves"}[h["state"]], f"{p} of a day’s volume")
    e = f"Next earnings: {_d(m['earnings'])}" if m["earnings"] else "No earnings date stored"
    if m["move"]:
        v = m["move"]
        soon = bool(m["earnings"] and m["earnings"] <= m["front"])
        three = ("hot" if soon else "calm", f"Priced-in move to {_d(m['front'])}", f"±${v:,.2f} ({100 * v / m['price']:.1f}%)", e)
    else:
        three = ("mixed", "Normal day", f"±${m['atr']:,.2f} ({100 * m['atr'] / m['price']:.1f}%)", e)
    u, x = m["under"], m["next"]
    if u and x:
        four = ("hot", f"If {num(u['lo'], d)} breaks", f"{num(x['hi'], d)} next", f"That is the {_say(x['names'][0])}")
    elif u:
        four = ("hot", f"If {num(u['lo'], d)} breaks", "No level near", "Nothing marked under it")
    else:
        four = ("mixed", "Under the price", "No level near", "Nothing marked under it")

    def box(t: tuple[str, str, str, str]) -> str:
        c, f = TONE[t[0]]
        size = 52 if len(t[2]) <= 15 else 44
        return (f'<div style="background: {f}; border-top: 8px solid {c}; padding: 12px 22px 14px; height: 138px; box-sizing: content-box">'
                f'<div style="font-size: 28px; line-height: 1.2; font-weight: 700; color: {k.INK}">{t[1]}</div>'
                f'<div style="font-size: {size}px; line-height: 60px; font-weight: 800; letter-spacing: -1px; white-space: nowrap; color: {c}">{t[2]}</div>'
                f'<div style="font-size: 27px; line-height: 1.25; margin-top: 4px; white-space: nowrap; color: {k.INK}">{html.escape(t[3])}</div></div>')

    return f'<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0 56px">{"".join(box(t) for t in (one, two, three, four))}</div>'


def _say(n: str) -> str:
    """A level's name inside a sentence."""
    if n[:3] in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec") or n.startswith(("VWAP", "Fib")):
        return n + (" line" if n.startswith("Fib") else "")
    return {"Gap end": "far end of an open gap", "Gap top": "top of an open gap", "Busiest": "busiest price, 3 months"}.get(
        n, f"{n} average" if n.endswith("-day") else n[:1].lower() + n[1:])


def page(m: Mapping[str, Any], when: str) -> str:
    src = "Shaded rows = options and chart agree. " if m["zones"] else ""
    src += "Grey bars = volume, 3 months. "
    if m["options"]:
        src += f"Options: {'expiry ' + _d(m['window']) if m['window'] else 'next 21 days'}, dealer side assumed. "
    if m["vwap"]:
        src += f"VWAP = average price paid since {_d(m['vwap']['day'])}."
    head = f"{m['sym']} map · {when} · ${m['price']:,.2f}"
    h = f'''<div style="{k.ROOT}">
<div style="background: {k.HEAD}; padding: 14px 56px; font-size: 28px; line-height: 34px; font-weight: 700; color: {k.GOLD}">{html.escape(head)}</div>
<div id="body" style="padding: 14px 0 0; display: flex; flex-direction: column; gap: 6px"><div style="margin: 0 56px">{k.h1(headline(m))}</div>
<div style="position: relative; height: 32px; font-size: 26px; line-height: 32px; font-weight: 800; color: {k.GOLD}"><span style="position: absolute; right: {1080 - OX + 34}px">OPTIONS</span><span style="position: absolute; left: {X0}px; width: {X1 - X0}px; text-align: center">PRICE + TREND</span><span style="position: absolute; left: {X1 + 30}px">CHART</span></div>{graph(m)}
{tiles(m)}</div>
<div id="foot" style="margin-top: auto; padding: 6px 56px 10px; font-size: 24px; line-height: 1.25; color: {k.MUT}">{src}</div></div>'''
    # tabular figures make a plain hyphen as wide as a digit
    h = re.sub(r">([^<]+)<", lambda t: ">" + re.sub(r"(?<=\w)-(?=[a-z])", "&#8209;", t[1]) + "<", h)
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(m["sym"])} map</title><style>{k.font_css()}body{{margin:0;background:{k.PAPER}}}</style></head><body>{h}</body></html>'
