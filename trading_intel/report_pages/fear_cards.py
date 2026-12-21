"""Weekly correlation + fear cards (2026-12-20): cards 1, 2, 3, 5, 6, 7 and the ``pages`` list. Card 4 = fear_map,
cards 8-11 and the alert card = fear_cards_b. Numbers: vol/fear_facts. Words: vol/fear_words. Look: fear_kit.
"""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from typing import Any

from trading_intel.report_pages import fear_kit as k
from trading_intel.report_pages import fear_map
from trading_intel.vol import fear_words as fw


def score_boxes(p: dict[str, Any]) -> str:
    b = ""
    for i, s in enumerate(p["scores"]):
        x, n = 6 + i * 97, s["score"]
        for j in range(5):
            b += k.rect(x, 230 - j * 42, 82, 36, (k.HOT if n >= 3 else k.DIMHOT) if j < n else k.HEAD, 4)
        d = fw.d_(s["day"])
        b += k.txt(x + 41, 44, n, 34, k.HOT if n >= 3 else k.CALM if n == 0 else k.INK, 800, "middle")
        b += k.txt(x + 41, 300, d if i in (0, len(p["scores"]) - 1) or d.endswith(" 1") else d.split()[1], 25, k.MUT, 600, "middle")
    return k.svg(k.W, 312, b, "Stress score for the last ten closes")


def stand(p: dict[str, Any]) -> tuple[str, str, int]:
    n, on, st = p["now"], p["on"], p["streak"]["last"]
    head, so = fw.stand(p)
    r9 = "Above 1.00 = panic" if on["r9"] else f"Low, helped by {p['holiday']['name']}" if p["holiday"] else f"Usual {p['band']['r9']['mid']:.2f}. Panic is 1.00+"
    gap = (f"Above 0 for {st['n']} closes" if on["gap"] else
           f"Below 0 again after {st['n']} closes above" if st["since_end"] <= 5 and st["n"] >= 3 else "Below 0 = calm")
    return (k.h1(head) + k.para("Five warning signs: two from VIX, three from correlation. Each box = one sign on.") + score_boxes(p)
            + k.grid(2, k.tile(fw.num(n["VIX"]), "VIX: 30-day fear", fw.vix_note(p), on["r30"]),
                     k.tile(f"{n['share'] * 100:.0f}%", "SPX vs average stock swings", f"Usual {p['band']['share']['mid'] * 100:.0f}%. Stress is 55%+", on["share"]),
                     k.tile(f"{n['r9']:.2f}", "9-day fear ÷ 3-month fear", r9, on["r9"]),
                     k.tile(fw.num(n["gap"]), "1-month minus 3-month corr.", gap, on["gap"]))
            + k.take("So what:", so),
            f"Cboe closes. Odds since 2014 ({p['odds']['five']['n']} days at 5, {p['odds']['zero']['n']} at 0).", 22)


def five(p: dict[str, Any]) -> tuple[str, str, int]:
    head, items, so = fw.five(p)
    rows = "".join(
        f'<div style="display: flex; gap: 26px; align-items: flex-start"><div style="flex: none; width: 72px; height: 72px; border-radius: 36px; background: {k.HOT if hot else k.CALM}; color: {k.ON}; font-size: 42px; line-height: 72px; font-weight: 800; text-align: center">{i}</div>'
        f'<div><div style="font-size: 39px; line-height: 1.2; font-weight: 800; color: {k.INK}">{a}</div><div style="font-size: 33px; line-height: 1.34; color: {k.MUT}; margin-top: 6px">{t}</div></div></div>'
        for i, (a, t, hot) in enumerate(items, 1))
    return k.h1(head) + rows + k.take("So what:", so), "Cboe closes; NYSE calendar. Real pace = last 20 days, scaled to a year.", 42


# ---------------------------------------------------------------- 3 the three numbers
LOWPIC = "".join(k.arrow(*t, k.CALM) for t in ((12, 58, 28, -32), (62, 24, 30, 34), (112, 60, 40, -8), (180, 18, -6, 44), (194, 66, 30, -36)))
HIGHPIC = "".join(k.arrow(12 + i * 44, 18, 28, 44, k.HOT) for i in range(5))


def strip(w: int, b: dict[str, Any], hot: bool, mark: tuple[str, float] | None) -> str:
    """Two-year range, the middle half as a band, today's dot and one earlier high."""
    X = lambda v: 20 + (v - b["lo"]) / (b["hi"] - b["lo"]) * (w - 40)  # noqa: E731
    c = k.HOT if hot else k.CALM
    s = k.rect(8, 42, w - 16, 16, k.PAPER, 8, f'stroke="{k.BAND}" stroke-width="2"') + k.rect(X(b["q1"]), 42, X(b["q3"]) - X(b["q1"]), 16, k.BAND)
    nx = min(max(X(b["now"]), 30), w - 30)
    if mark and abs(X(mark[1]) - nx) > k.wide(mark[0]) / 2 + 45:
        mx = min(max(X(mark[1]), k.wide(mark[0]) / 2), w - k.wide(mark[0]) / 2)
        s += k.dot(X(mark[1]), 50, 11, k.PAPER, k.HOT, 5) + k.txt(mx, 24, mark[0], 26, k.HOT, 700, "middle")
    s += k.dot(X(b["now"]), 50, 16, c) + k.txt(nx, 24, "Now", 26, c, 800, "middle")
    s += k.txt(8, 90, f"low {b['lo']:.0f}", 24, k.MUT) + k.txt(w - 8, 90, f"high {b['hi']:.0f}", 24, k.MUT, 500, "end")
    return k.svg(w, 98, s, "Today against the two-year range")


def big_tile(name: str, tag: str, b: dict[str, Any], st: str, note: str, hot: bool) -> str:
    c, f = (k.HOT, k.ROSE) if hot else (k.CALM, k.SKY)
    return (f'<div style="background: {f}; border-top: 8px solid {c}; padding: 18px 24px 20px; display: flex; flex-direction: column; gap: 8px">'
            f'<div style="font-size: 28px; line-height: 1.25; font-weight: 700; color: {k.INK}">{name} <span style="font-weight: 500; color: {k.MUT}">{tag}</span></div>'
            f'<div style="font-size: 76px; line-height: 1; font-weight: 800; letter-spacing: -2px; color: {c}">{fw.num(b["now"])}</div>{st}'
            f'<div style="font-size: 28px; line-height: 1.3; color: {k.INK}">{note}</div></div>')


def three(p: dict[str, Any]) -> tuple[str, str, int]:
    bd, top = p["band"], p["top"]

    def mk(key: str) -> tuple[str, float]:
        return f"{fw.d_(top['day'])}: {top[key]:.0f}", top[key]

    def pic(x: str, a: str, t: str) -> str:
        return (f'<div style="display: flex; align-items: center; gap: 18px">{k.svg(230, 84, x, t)}'
                f'<div style="font-size: 28px; line-height: 1.2; color: {k.INK}"><b>{a}</b><br>{t}</div></div>')

    def bars(hs: tuple[int, ...], c: str, a: str, t: str) -> str:
        s = k.seg(0, 60, 250, 60, k.INK) + "".join(k.rect(8 + i * 41, 60 - h if h > 0 else 60, 28, abs(h), c, 3) for i, h in enumerate(hs))
        return f'<div>{k.svg(250, 120, s, t)}<div style="font-size: 28px; line-height: 1.2; color: {k.INK}"><b>{a}</b>: {t}</div></div>'
    hot = {x: bd[x]["zone"] == "high" for x in ("COR1M", "COR3M", "DSPX")}
    return (k.h1(fw.three(p)) + k.h2("Correlation", "Do stocks move as one? (0 to 100)")
            + k.grid(2, pic(LOWPIC, "Low", "each on its own"), pic(HIGHPIC, "High", "all move as one"))
            + k.grid(2, big_tile("Next month", "COR1M", bd["COR1M"], strip(426, bd["COR1M"], hot["COR1M"], mk("COR1M")), f"<b>Fear right now.</b> {fw.versus(p, 'COR1M')}", hot["COR1M"]),
                     big_tile("Next 3 months", "COR3M", bd["COR3M"], strip(426, bd["COR3M"], hot["COR3M"], mk("COR3M")), f"<b>Will it last?</b> {fw.versus(p, 'COR3M')}", hot["COR3M"]))
            + k.h2("Dispersion", "How far apart do stocks land?")
            + f'<div style="display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 20px"><div style="display: flex; flex-direction: column; justify-content: space-between; gap: 10px; padding: 6px 0">{bars((12, -10, 14, -12, 9, -13), k.CALM, "Low", "small gaps")}{bars((52, -44, 30, -56, 46, -34), k.HOT, "High", "big winners and big losers")}</div>'
            + big_tile("Next month", "DSPX", bd["DSPX"], strip(600, bd["DSPX"], hot["DSPX"], mk("DSPX")),
                       f"{fw.versus(p, 'DSPX')}. A typical big stock is priced to land <b>about {bd['DSPX']['now'] / 12 ** 0.5:.0f}% from the index</b> in a month", hot["DSPX"]) + "</div>",
            "Cboe closes. Blue band = where it sits half the time, last 2 years.", 20)


# ---------------------------------------------------------------- 5 what moved VIX
def moved(p: dict[str, Any]) -> tuple[str, str, int]:
    head, so, t, s = fw.moved(p)
    rows = p["split"]
    left = max([-min(r["together"], 0) - min(r["single"], 0) for r in rows] + [0.0])
    right = max([max(r["together"], 0) + max(r["single"], 0) for r in rows] + [0.0])
    u = min(104.0, (k.W - 240 - 240) / max(left + right, 0.5))
    z, step = 240 + 120 + left * u, min(94, 470 / len(rows))
    b = k.seg(z, 0, z, step * len(rows), k.MUT)
    for i, r in enumerate(rows):
        y = 16 + i * step
        b += k.txt(0, y + 30, fw.d_(r["day"], wd=True), 30, k.INK, 700) + k.txt(0, y + 62, f"SPX {fw.pts(r['ret'] * 100)}%", 26, k.MUT)
        end = {1: z, -1: z}
        for key, (up, dn) in (("together", (k.HOT, k.CALM)), ("single", (k.DIMHOT, k.BAND))):
            v = r[key]
            sd, w = (1 if v > 0 else -1), abs(v) * u
            g = 3 if end[sd] != z else 0
            b += k.rect(end[sd] + g if sd > 0 else end[sd] - w, y + 6, w - g, 54, up if sd > 0 else dn)
            end[sd] += sd * w
        tot = r["vix"]
        c = k.HOT if tot > 0 else k.CALM
        b += k.txt(end[1] + 14, y + 44, fw.pts(tot), 32, c, 800) if tot > 0 else k.txt(end[-1] - 14, y + 44, fw.pts(tot), 32, c, 800, "end")

    def part(v: float, up: str, dn: str, note: str) -> str:
        return k.tile(fw.pts(v), up if v > 0 else dn, note, v > 0)
    tot = t + s
    sh = (f"{t / tot * 100:.0f}% of the {'rise' if tot > 0 else 'drop'}" if abs(tot) >= 1 and t * s > 0 else
          "The two pulled in opposite directions" if t * s < 0 else "A small move")
    return (k.h1(head) + k.para(f"{k.bold('Bright')} = stocks moving together less (or more, in {k.bold('coral', k.HOT)}). <b>Dim</b> = single stocks calming down (or getting jumpier).")
            + k.svg(k.W, step * len(rows) + 10, b, "Daily VIX change split in two parts")
            + k.grid(2, part(t, "stocks moving more as one", "stocks moving less as one", sh),
                     part(s, "jumpier single stocks", "calmer single stocks", f"Average stock fear {fw.num(p['was']['VIXEQ'])} to {fw.num(p['now']['VIXEQ'])}"))
            + k.take("So what:", so), f"Cboe closes. {fw.d_(p['prev'], wd=True)} to {fw.d_(p['day'], wd=True)}, in VIX points.", 22)


# ---------------------------------------------------------------- 6 the fear line
def line(p: dict[str, Any]) -> tuple[str, str, int]:
    head, so = fw.line(p)
    ln, n = p["line"], len(p["line"]["day"])
    vals = ln["r9"] + ln["r30"]
    lo, hi = min(0.65, min(vals) - 0.04), max(1.4, max(vals) + 0.2)
    X = lambda i: 62 + i * 790 / (n - 1)  # noqa: E731
    Y = lambda v: 20 + (hi - v) / (hi - lo) * 430  # noqa: E731
    b = k.rect(62, 20, 790, Y(1) - 20, k.ROSE) + k.txt(76, 56, "ABOVE 1.00 = PANIC NOW", 26, k.HOT, 800)
    t = 0.6
    while t <= hi:
        if t >= lo and abs(t - 1) > 0.01:
            b += k.txt(50, Y(t) + 9, f"{t:.1f}", 24, k.MUT, 500, "end")
        t += 0.2 if hi - lo < 1.2 else 0.4
    b += k.txt(50, Y(1) + 9, "1.0", 26, k.INK, 800, "end") + k.seg(62, Y(1), 852, Y(1), k.INK, 2, True)
    b += k.path([(X(i), Y(v)) for i, v in enumerate(ln["r30"])], k.INK, 4) + k.path([(X(i), Y(v)) for i, v in enumerate(ln["r9"])], k.CALM, 6)
    at = [ln["day"].index(q["day"]) for q in ln["peaks"]]
    names = [f"{fw.d_(q['day'])}: {q['v']:.2f}" for q in ln["peaks"]]
    for x, nm, q in zip(k.spread([(X(i), s, 27) for i, s in zip(at, names, strict=True)], 62, 852), names, ln["peaks"], strict=True):
        b += k.txt(x, max(Y(q["v"]) - 16, 88), nm, 27, k.HOT, 800, "middle")
    e9, e30 = Y(ln["r9"][-1]), Y(ln["r30"][-1])
    b += k.dot(X(n - 1), e9, 12, k.CALM) + k.dot(X(n - 1), e30, 10, k.INK)
    if abs(e9 - e30) < 34:
        mid = (e9 + e30) / 2
        e9, e30 = (mid + 17, mid - 17) if e9 >= e30 else (mid - 17, mid + 17)
    b += k.txt(872, e9 + 11, f"{ln['r9'][-1]:.2f}", 32, k.CALM, 800) + k.txt(872, e30 + 11, f"{ln['r30'][-1]:.2f}", 32, k.INK, 800)
    for j, a in ((0, "start"), (n // 2, "middle"), (n - 1, "end")):
        b += k.txt(X(j), 484, fw.d_(ln["day"][j]), 25, k.MUT, 600, a)
    h = p["holiday"]
    t2 = (k.tile(f"{p['now']['r9'] + h['drag']:.2f}", f"9-day without {h['name']}", f"Our estimate. The holiday takes off about {h['drag']:.2f}") if h else
          k.tile(f"{p['now']['r30']:.2f}", "30-day fear ÷ 3-month", f"Usual {p['band']['r30']['mid']:.2f}", p["on"]["r30"]))
    hot = ln["above"] >= 10
    return (k.h1(head) + k.para(f"Fear for the next days, divided by fear for the next 3 months. {k.bold('Blue')} = 9-day, <b>white</b> = 30-day.")
            + k.svg(k.W, 494, b, "9-day and 30-day VIX divided by 3-month VIX over the last 40 closes")
            + k.grid(2, k.tile(f"{ln['above']} of {n}", "closes with 9-day above 1.00", "Last 40 closes. " + ("A jumpy stretch" if hot else "A calm stretch" if ln["above"] <= 2 else "Some jumpy days"), hot), t2)
            + k.take("So what:", so), "Cboe closes. Odds since 2014." + (f" Holiday effect: past {h['name']} weeks since 2014." if h else ""), 22)


# ---------------------------------------------------------------- 7 the curve
def curve(p: dict[str, Any]) -> tuple[str, str, int]:
    head, so = fw.curve(p)
    c = p["curve"]
    vals = [r[q] for r in c for q in ("now", "was")]
    r = max(vals) - min(vals)
    lo, hi = min(vals) - max(2.4, 0.2 * r), max(vals) + max(1.8, 0.16 * r)
    X = lambda i: 70 + i * 820 / (len(c) - 1)  # noqa: E731
    Y = lambda v: 30 + (hi - v) / (hi - lo) * 300  # noqa: E731
    step = 4 if hi - lo < 22 else 10
    b = "".join(k.seg(30, Y(v), 968, Y(v)) + k.txt(0, Y(v) + 8, v, 24, k.MUT) for v in range(int(lo // step + 1) * step, int(hi) + 1, step))
    b += k.path([(X(i), Y(r["was"])) for i, r in enumerate(c)], k.MUT, 4, True) + k.path([(X(i), Y(r["now"])) for i, r in enumerate(c)], k.CALM, 6)
    for i, r in enumerate(c):
        up = r["now"] >= r["was"]
        b += k.dot(X(i), Y(r["was"]), 8, k.MUT) + k.dot(X(i), Y(r["now"]), 11, k.CALM)
        if abs(r["now"] - r["was"]) >= 0.3:
            b += k.txt(X(i), Y(r["was"]) + (36 if up else -18), fw.num(r["was"]), 26, k.MUT, 700, "middle")
        b += k.txt(X(i), Y(r["now"]) + (-20 if up else 42), fw.num(r["now"]), 30, k.CALM, 800, "middle") + k.txt(X(i), 376, r["name"], 26, k.INK, 700, "middle")
    fut = ""
    if p["futures"]:
        cells = [("Now", p["now"]["VIX"]), *((f["month"], f["px"]) for f in p["futures"])]
        fut = (f'<div style="font-size: 28px; font-weight: 700; color: {k.INK}; margin-bottom: -10px">VIX futures, {fw.d_(p["day"], wd=True)} settlement</div>'
               f'<div style="background: {k.HEAD}; padding: 14px 10px; display: grid; grid-template-columns: repeat({len(cells)}, minmax(0, 1fr))">'
               + "".join(f'<div style="text-align: center"><div style="font-size: 25px; font-weight: 600; color: {k.MUT}">{a}</div><div style="font-size: 34px; font-weight: 800; color: {k.CALM if i == 0 else k.INK}">{fw.num(v)}</div></div>' for i, (a, v) in enumerate(cells)) + "</div>")
    v, d9 = p["band"]["VVIX"], p["now"]["VIX9D"] - p["was"]["VIX9D"]
    rank = f"Lowest {max(v['pct'], 1):.0f}% of 2 years" if v["pct"] <= 25 else f"Highest {max(100 - v['pct'], 1):.0f}% of 2 years" if v["pct"] >= 75 else "In its normal range"
    return (k.h1(head) + k.para(f"What options charge for swings, from 9 days to 1 year out. {k.bold('Blue')} = {fw.d_(p['day'])}, {k.bold('dashed', k.MUT)} = {fw.d_(p['prev'])}.")
            + k.svg(k.W, 388, b, "VIX by time ahead, now against the week before") + fut
            + k.grid(2, k.tile(fw.pts(d9), "9-day fear, in points", f"{fw.num(p['was']['VIX9D'])} to {fw.num(p['now']['VIX9D'])} in one week", d9 >= 3),
                     k.tile(f"{v['now']:.0f}", "VVIX: how jumpy VIX may be", f"Usual {v['mid']:.0f}. {rank}", v["zone"] == "high"))
            + k.take("So what:", so), "Cboe closes" + (" and futures settlements." if fut else "."), 18)


# ---------------------------------------------------------------- the sets
def pages(p: dict[str, Any], kind: str = "full") -> list[tuple[str, str]]:
    """[(file name, html)] for 'full' (11 cards, 10 without our option prices), 'short' (3) or 'alert' (1)."""
    from trading_intel.report_pages import fear_cards_b as cb

    m = ("How to read them together", lambda q: (fear_map.body(q), "Cboe closes. Dashed lines = 2-year usual. 5%+ drop = how often SPX fell that much within a month (map since 2016, Watch since 2014).", 14))
    one, watch = ("Where we stand", stand), ("What to watch", cb.watch)
    if kind == "alert":
        todo = [("Stress alert", cb.alert)]
    elif kind == "short":
        todo = [one, m, watch]
    else:
        todo = [one, ("Five things to know", five), ("What the three numbers mean", three), m, ("What moved VIX", moved),
                ("The fear line", line), ("The whole fear curve", curve), *([("The price of protection", cb.protect)] if p.get("skew") else []),
                ("Stocks in a selloff", cb.selloff), ("What history says", cb.history), watch]
    when = f"Correlation + fear · {'week to ' if kind == 'full' else ''}{fw.d_(p['day'], wd=True)}{'' if kind == 'full' else ' close'}"
    out = []
    for i, (title, fn) in enumerate(todo, 1):
        body, src, gap = fn(p)
        out.append((f"fear_{kind}_{p['day']}_{i:02d}", k.card(title, when, body, src, i, len(todo), gap)))
    return out
