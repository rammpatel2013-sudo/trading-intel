"""Weekly correlation + fear cards, second half (2026-12-20): 8 protection, 9 selloff, 10 history, 11 watch, alert."""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from trading_intel.report_pages import fear_kit as k
from trading_intel.vol import fear_words as fw


def protect(p: dict[str, Any]) -> tuple[str, str, int]:
    head, so = fw.protect(p)
    a, o = p["skew"]["now"], p["skew"]["old"]
    top = max(max(a[x], o[x]) for x in ("crash", "put", "atm", "call"))
    u, b = min(15.4, 400 / top), ""
    for i, (nm, sub, key, c) in enumerate((("Crash insurance", "far below the price (10Δ put)", "crash", k.HOT), ("Normal insurance", "just below the price (25Δ put)", "put", k.HOT),
                                           ("At today’s price", "no direction", "atm", k.INK), ("Upside bets", "above the price (25Δ call)", "call", k.CALM))):
        y, n, w = 8 + i * 104, a[key], o[key]
        b += k.txt(0, y + 32, nm, 31, k.INK, 800) + k.txt(0, y + 66, sub, 25, k.MUT)
        b += k.rect(420, y + 8, w * u, 60, k.HEAD, 4) + k.rect(420, y + 8, n * u, 60, c, 4)
        if w * u > n * u + 4:
            b += k.txt(420 + n * u - 14, y + 49, fw.num(n), 34, k.ON, 800, "end")
            b += k.txt(420 + w * u + 12, y + 48, fw.num(w), 28, k.MUT, 700)
        else:
            b += k.seg(420 + w * u, y + 2, 420 + w * u, y + 74, k.PAPER, 4) + k.txt(434, y + 49, fw.num(n), 34, k.ON, 800)
            b += k.txt(420 + n * u + 12, y + 48, f"was {fw.num(w)}", 28, k.MUT, 700)
    prev = fw.d_(p["prev"])
    by = date.fromisoformat(p["day"]) + timedelta(days=30)
    return (k.h1(head) + k.para(f"Price of 30-day SPX options, in vol points. Colour = {fw.d_(p['day'])}. Dark end or dark line = {prev}.")
            + k.svg(k.W, 418, b, "Implied vol of four SPX option types, now against the week before")
            + k.grid(2, k.tile(f"{a['ratio']:.2f}×", "crash insurance vs a normal option", f"{prev}: {o['ratio']:.2f}×", a["ratio"] > o["ratio"] + 0.02),
                     k.tile(f"{a['p10']:.0f}%", "priced chance of SPX 10% lower", f"By {fw.d_(by.isoformat())}. {prev}: {o['p10']:.0f}%. For 5% lower: {a['p5']:.0f}%, was {o['p5']:.0f}%", a["p10"] > o["p10"] + 1))
            + k.take("So what:", so), "Our SPX closing option prices. Chance = our estimate from put prices.", 22)


def selloff(p: dict[str, Any]) -> tuple[str, str, int]:
    head, so = fw.selloff(p)
    g, n = p["band"]["wing"], p["now"]
    X = lambda v: 26 + (v - g["lo"]) / (g["hi"] - g["lo"]) * 916  # noqa: E731
    hot = g["zone"] == "high"
    c = k.HOT if hot else k.CALM
    b = k.rect(10, 70, 948, 30, k.HEAD, 15) + k.rect(X(g["q1"]), 70, X(g["q3"]) - X(g["q1"]), 30, k.BAND) + k.seg(X(g["mid"]), 56, X(g["mid"]), 114, k.INK, 4)
    b += k.txt(X(g["mid"]), 146, f"usual {g['mid']:.0f}", 27, k.INK, 700, "middle")
    pk = [q for q in p["wing"]["peaks"] if q["v"] > g["now"]]
    labels = [(X(g["now"]), f"Now: {g['now']:.0f}", 30), *((X(q["v"]), f"{fw.d_(q['day'])}: {q['v']:.0f}", 27) for q in pk)]
    xs = k.spread(labels, 0, k.W)
    for q, x, lb in zip(pk, xs[1:], labels[1:], strict=True):
        b += k.dot(X(q["v"]), 85, 14, k.PAPER, k.HOT, 6) + k.txt(x, 44, lb[1], 27, k.HOT, 800, "middle")
    b += k.dot(X(g["now"]), 85, 21, c, k.PAPER, 4) + k.txt(xs[0], 44, labels[0][1], 30, c, 800, "middle")
    b += k.txt(10, 146, f"low {g['lo']:.0f}", 25, k.MUT) + k.txt(958, 146, f"high {g['hi']:.0f}", 25, k.MUT, 500, "end")
    down = "".join(k.arrow(12 + i * 44, 18, 28, 44, k.HOT) for i in range(5))
    up = "".join(k.arrow(*t, k.CALM) for t in ((12, 62, 30, -40), (60, 52, 40, -6), (116, 66, 24, -46), (168, 40, 36, 14), (214, 60, 8, -40)))

    def pic(s: str, a: str, t: str) -> str:
        return f'<div style="display: flex; gap: 16px; align-items: center">{k.svg(230, 84, s, t)}<div style="font-size: 28px; line-height: 1.25; color: {k.INK}"><b>{a}</b><br>{t}</div></div>'
    more = 100 - g["pct"]
    say = f"The gap was bigger than this on <b>{more:.0f}% of days</b>" if more >= 50 else f"The gap was smaller than this on <b>{g['pct']:.0f}% of days</b>"
    return (k.h1(head) + k.grid(2, pic(down, "In a selloff", "stocks fall as one"), pic(up, "In a rally", "they rise unevenly"))
            + k.grid(3, k.tile(f"{n['COR90D']:.0f}", "in a selloff", "How tightly stocks are priced to fall together (COR90D)", True),
                     k.tile(f"{n['COR10D']:.0f}", "in a rally", "How tightly they are priced to rise together (COR10D)"),
                     k.tile(f"{n['wing']:.0f}", "the gap", "Bigger gap = more fear of a drop that hits everything", hot))
            + k.svg(k.W, 160, b, "The gap against its two-year range")
            + k.para(f"{say} in the last 2 years. The blue band is where it sits half the time.") + k.take("So what:", so),
            "Cboe closes, 3-month options.", 32)


def history(p: dict[str, Any]) -> tuple[str, str, int]:
    head, so, t1 = fw.history(p)
    s = p["streak"]
    v, base = s["after"], p["odds"]["all"]["dip5"]
    top, low = max([*v, 1]), min([*v, -1])
    u, w = min(10.6, 320 / (top - low)), 960 / len(v)
    z = 30 + top * u
    z = max(z, 130.0)
    b = k.seg(0, z, k.W, z, k.MUT)
    for i, x in enumerate(v):
        b += k.rect(4 + i * w, z - x * u if x > 0 else z + 2, w - 8, abs(x) * u, k.CALM if x > 0 else k.HOT, 3)
    down = s["n"] - s["up"]
    b += k.txt(w + 12, z - low * u + 14, f"{fw.pts(low, 0)}% ({date.fromisoformat(s['worst']):%b %Y})", 27, k.HOT, 800) + k.txt(964, z - top * u - 10, f"{fw.pts(top, 0)}%", 27, k.CALM, 800, "end")
    b += k.txt(410, z - 74, f"{s['up']} times higher", 30, k.CALM, 800) + k.txt(410, z + 106, f"{down} times lower", 30, k.HOT, 800)
    mid = v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2
    r = s["dip5"] / s["n"] * 100
    return (k.h1(head) + k.para("A streak = 1-month correlation stays above 3-month. Each bar is SPX one month after a streak of 8+ closes ended.")
            + k.svg(k.W, max(z - low * u + 26, z + 120), b, "SPX one month after each long streak, sorted from worst to best")
            + k.grid(3, k.tile(*t1), k.tile(f"{s['up']} of {s['n']}", "higher a month later", f"Typical move {fw.pts(mid)}%"),
                     k.tile(f"{s['dip5']} of {s['n']}", "dipped 5%+ on the way", f"{r:.0f}% of the time. Normal is {base:.0f}%", r > base * 1.25))
            + k.take("So what:", so), f"Cboe closes since 2014. {s['n']} cases is a small sample.", 22)


def meters(p: dict[str, Any]) -> str:
    b = ""
    for i, w in enumerate(p["watch"]):
        y, on, x = i * 104, w["on"], k.W * w["p"]
        c, nw = k.HOT if on else k.CALM, fw.level(p, w["k"])
        b += k.txt(0, y + 32, fw.SIGN[w["k"]], 30, k.INK, 700) + k.txt(k.W, y + 32, "ON" if on else f"trips at {fw.trip(w['k'])}", 27, k.HOT, 800 if on else 700, "end")
        b += k.rect(0, y + 48, k.W, 26, k.HEAD, 13) + k.rect(0, y + 48, max(x, 26), 26, c, 13) + k.seg(965, y + 42, 965, y + 80, k.HOT, 6)
        b += k.txt(x - 14, y + 70, nw, 28, k.ON, 800, "end") if w["p"] > 0.8 else k.txt(max(x, 26) + 14, y + 70, nw, 28, k.INK, 800)
    return k.svg(k.W, 506, b, "Five warning signs and how close each is to tripping")


def watch(p: dict[str, Any]) -> tuple[str, str, int]:
    head, so = fw.watch(p)
    wk = "".join(f'<div style="background: {k.HEAD if d["special"] else k.SKY}; padding: 14px 6px; text-align: center"><div style="font-size: 28px; font-weight: 800; color: {k.MUT if d["special"] else k.CALM}">{date.fromisoformat(d["day"]):%a} {int(d["day"][8:])}</div><div style="font-size: 24px; color: {k.INK}">{d["note"]}</div></div>' for d in p["ahead"])
    return (k.h1(head) + k.para("How far each sign has come from its 2-year low to the point where it trips.") + meters(p)
            + f'<div style="font-size: 30px; font-weight: 800; color: {k.INK}; margin-bottom: -8px">The next five weekdays</div>'
            + f'<div style="display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px">{wk}</div>' + k.take("Bottom line:", so),
            "Cboe closes; NYSE calendar." + (f" 9-day fear reads a bit low because of {p['holiday']['name']}." if p["holiday"] else ""), 22)


def alert(p: dict[str, Any]) -> tuple[str, str, int]:
    a, s = p["alert"], p["score"]
    rows = "".join(f'<div style="display: flex; justify-content: space-between; background: {k.ROSE if w["on"] else k.SKY}; padding: 9px 22px; font-size: 30px; color: {k.INK}"><span style="font-weight: 700">{fw.SIGN[w["k"]]}</span>'
                   f'<span><b style="color: {k.HOT if w["on"] else k.CALM}">{fw.level(p, w["k"])}</b> {"ON" if w["on"] else "off"} <span style="color: {k.MUT}">({fw.trip(w["k"])})</span></span></div>' for w in p["watch"])
    past = "".join(f'<tr><td style="padding: 6px 0">{fw.d_(q["day"], p["day"])}</td><td style="text-align: right">{q["score"]} of 5</td><td style="text-align: right; font-weight: 800; color: {k.HOT}">{fw.pts(min(q["dip"], 0))}%</td>'
                   f'<td style="text-align: right; font-weight: 800; color: {k.CALM if q["after"] > 0 else k.HOT}">{fw.pts(q["after"])}%</td></tr>' for q in a["last"][-3:])
    th = "".join(f'<th style="padding-bottom: 6px; text-align: {al}; font-size: 25px; font-weight: 600; color: {k.MUT}">{t}</th>' for t, al in (("Last alerts", "left"), ("Score", "right"), ("Lowest close", "right"), ("A month later", "right")))
    r, base = a["dip5"] / a["n"] * 100, p["odds"]["all"]["dip5"]
    return (k.h1(f"Stress score {{{s} of 5}} after 10 quiet closes.")
            + f'<div style="display: flex; flex-direction: column; gap: 6px">{rows}</div>'
            + k.grid(3, k.tile(f"{a['per_year']:.0f}", "times a year", "How rare this is since 2014", True), k.tile(f"{a['dip5']} of {a['n']}", "dipped 5%+ after", f"{r:.0f}% of the time. Normal is {base:.0f}%", r > base * 1.25),
                     k.tile(f"{a['up']} of {a['n']}", "higher a month later", f"Typical move {fw.pts(a['mid'])}%"))
            + f'<table style="width: 100%; border-collapse: collapse; font-size: 30px; color: {k.INK}"><thead><tr>{th}</tr></thead><tbody>{past}</tbody></table>'
            + k.take("So what:", f"expect bigger moves both ways. A deeper dip first is more common than normal, but most cases were higher a month later. VIX is {fw.num(p['now']['VIX'])}."),
            "Cboe closes since 2014. SPX moves are over the next 20 sessions.", 22)
