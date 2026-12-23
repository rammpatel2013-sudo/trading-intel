"""Phone cards from vol/vix_points.py (2026-12-22): 1 where each VIX point came from, 2 what to watch from here, 3 key
levels with the vol that is normal there (only when there are enough sessions to know what normal is).

Mithil 12/22: "see this is how easy to explain this way" (two curves with arrows), "gamma girl style card of what happen
and what to watch going forward", "I like this card", her colour scheme (for his own use; no name or logo). Layout rules:
claude/house-card-style-20261220.md. Green = VIX lower / calm, rust = VIX higher / fear, always with a word beside it.
"""
# ruff: noqa: E501  (inline HTML / SVG templates)
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from trading_intel.report_pages import fear_kit as k

PAGE, NAVY, MUTED, LINE, BOX = "#FCFBF6", "#14233C", "#4B5563", "#D9D5CA", "#F0EEE6"
GREEN, MINT, RUST, BLUSH, SEA = "#17795A", "#E6F0EA", "#B4481E", "#F7E7DE", "#8FD3BC"
W = k.W


def _md(iso: str) -> str:
    return f"{date.fromisoformat(iso):%b} {date.fromisoformat(iso).day}"


def _n(x: float) -> str:
    """+1.8 / −5.0 / 0.0"""
    r = round(x, 1)
    return "0.0" if r == 0 else f"{'+' if r > 0 else '−'}{abs(r):.1f}"


def _c(x: float) -> str:
    return MUTED if round(x, 1) == 0 else (RUST if x > 0 else GREEN)


def _whole(x: float) -> str:
    return f"{abs(x):.0f}" if abs(x) >= 0.95 else f"{abs(x):.1f}"


def _pts(x: float) -> str:
    return f"{_whole(x)} point{'' if _whole(x) == '1' else 's'}"


def tenths(parts: list[float], total: float) -> list[float]:
    """Rounded parts that still add up to the rounded total (the biggest part takes the rounding)."""
    out = [round(p, 1) for p in parts]
    big = max(range(len(parts)), key=lambda i: abs(parts[i]))
    out[big] = round(out[big] + round(total, 1) - sum(out), 1)
    return out


# ---------------------------------------------------------------- words
def in_line(v: dict[str, float] | None) -> bool:
    return v is not None and abs(v["extra"]) <= v["miss"]


def verdict(v: dict[str, float]) -> str:
    """One plain line: the same-strike change against what this SPX move normally does."""
    if in_line(v):
        return "Same-strike vol moved about as much as it normally does with SPX: no surprise."
    return ("Vol ended higher than this SPX move explains: protection is being kept or bought." if v["extra"] > 0
            else "Vol ended lower than this SPX move explains: protection is being sold.")


def headline(s: dict[str, Any]) -> tuple[str, str, str]:
    """(coloured words, plain words, read-it-as line) for one split."""
    t, p = s["total"], s["price"]
    real = t - p
    way, calm = ("fell", "calmer") if t < 0 else ("rose", "scarier")
    if abs(t) < 1:
        if abs(p) < 0.75:
            return "VIX barely moved", " this week.", "a quiet week. Neither price nor fear moved VIX much."
        return ("VIX barely moved,", " but two forces fought.",
                f"SPX's move alone was worth {_n(p)} points. Fear {'rose' if real > 0 else 'fell'} by about {_whole(real)} and hid it.")
    if p * t <= 0:
        return (f"Fear {way}", " more than VIX shows.",
                f"price alone pushed VIX the other way ({_n(p)}). Real fear {way} by about {_pts(real)}.")
    if real * t <= 0:
        return ("All of it", " was just price.", f"no {'relief' if t < 0 else 'new fear'} in the options. VIX {way} only because SPX moved.")
    share = p / t
    if _whole(p) == _whole(t):
        return ("Almost all of it", " was just price.", f"fear hardly moved ({_n(real)}). VIX {way} because SPX moved.")
    if _whole(real) == _whole(t):
        return ("Almost all of it", " was real relief." if t < 0 else " was real fear.", f"price did little ({_n(p)}). Options themselves got {'cheaper' if t < 0 else 'pricier'}.")
    lead = f"{_whole(p)} of the {_whole(t)} points" if share >= 0.5 else f"{_whole(real)} of the {_whole(t)} points"
    tail = (" were just price." if share >= 0.5 else (" were real relief." if t < 0 else " were real fear."))
    line = f"fear really {way} by about {_pts(real)}, not {_whole(t)}."
    if share >= 0.4:
        line += f" VIX looks {calm} than options are."
    return lead, tail, line


def causes(p: dict[str, Any]) -> list[tuple[str, str, float, float | None]]:
    """(name, small line, week points, one-day points)."""
    s, o = p["week"], p["one"]
    ret = (p["spot"] / p["base_spot"] - 1) * 100
    lv, pu, ca = s["level"], s["puts"], s["calls"]
    rows = [(f"SPX price {'rose' if ret > 0 else 'fell'} {abs(ret):.1f}%", "1 → 2 · same curve, new spot on it", "price"),
            ("All options got cheaper" if lv < 0 else "All options got pricier", f"2 → 3 · normal {_n(p['week_vs']['normal'])}, extra {_n(round(lv, 1) - round(p['week_vs']['normal'], 1))}" if p.get("week_vs") else f"2 → 3 · {'lower' if lv < 0 else 'higher'} at every strike", "level"),
            (("Crash insurance held up" if lv < 0 else "Crash insurance bought") if pu > 0 else "Crash insurance got cheaper",
             "far puts vs the rest · " + ("fear stayed" if pu > 0 and lv < 0 else "extra fear" if pu > 0 else "extra relief"), "puts"),
            ("Upside calls " + ("held up" if ca > 0 and lv < 0 else "bid" if ca > 0 else "lagged"), "far calls vs the rest", "calls")]
    if abs(pu) < 0.15:
        rows[2] = ("Crash insurance in line", "far puts moved with the rest", "puts")
    if abs(ca) < 0.15:
        rows[3] = ("Upside calls in line", "far calls moved with the rest", "calls")
    if abs(s["other"]) >= 0.15:
        rows.append(("Timing", "options stop 4:00, VIX 4:15", "other"))
    keys = [r[2] for r in rows]
    wk = tenths([s[x] for x in keys], s["total"])
    day = tenths([o[x] for x in keys], sum(o[x] for x in keys)) if o else [None] * len(keys)
    return [(a, b, w, d) for (a, b, _), w, d in zip(rows, wk, day, strict=True)]


# ---------------------------------------------------------------- drawing
class _Plot:
    def __init__(self, curves: list[list[tuple[float, float]]], h: int) -> None:
        xs, ys = [x for c in curves for x, _ in c], [y for c in curves for _, y in c]
        self.x0, self.x1, self.h = min(xs), max(xs), h
        pad = max(1.2, 0.22 * (max(ys) - min(ys)))
        self.y0, self.y1 = min(ys) - pad, max(ys) + pad

    def x(self, v: float) -> float:
        return 58 + (v - self.x0) / (self.x1 - self.x0) * (W - 68)

    def y(self, v: float) -> float:
        return self.h - 70 - (v - self.y0) / (self.y1 - self.y0) * (self.h - 84)

    def axes(self) -> str:
        out, step = "", 5 if self.y1 - self.y0 > 9 else 2
        v = (int(self.y0) // step + 1) * step
        while v < self.y1:
            out += k.seg(58, self.y(v), W - 8, self.y(v), LINE) + k.txt(46, self.y(v) + 9, v, 24, MUTED, 500, "end")
            v += step
        gap = next(g for g in (50, 100, 200, 250, 500, 1000) if (self.x1 - self.x0) / g <= 6)
        q = (int(self.x0) // gap + 1) * gap
        while q < self.x1:
            if 90 < self.x(q) < W - 40:
                out += k.txt(self.x(q), self.h - 40, f"{q:,}", 24, MUTED, 500, "middle")
            q += gap
        return out + k.txt(W / 2, self.h - 8, "SPX strike price", 24, MUTED, 500, "middle")

    def line(self, c: list[tuple[float, float]], col: str, dash: bool = False) -> str:
        return k.path([(self.x(a), self.y(b)) for a, b in c], col, 6, dash)


def _mark(x: float, y: float, col: str, s: str) -> str:
    return k.dot(x, y, 19, col, PAGE) + k.txt(x, y + 9, s, 25, "#FFFFFF", 800, "middle")


def _tag(x: float, y: float, s: str, col: str) -> str:
    """A bold label kept inside the picture, with a page-coloured halo so a line under it never cuts the words."""
    half = k.wide(s, 27) / 2 + 4
    return (f'<text x="{min(max(x, 60 + half), W - half):.0f}" y="{y:.0f}" font-size="27" font-weight="800" fill="{col}" text-anchor="middle" '
            f'stroke="{PAGE}" stroke-width="9" paint-order="stroke" stroke-linejoin="round">{s}</text>')


def _along(a: tuple[float, float], b: tuple[float, float], col: str, off: float, trim: float = 34) -> str:
    """Arrow beside the line a -> b, ``off`` px above (minus) or below (plus)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = (dx * dx + dy * dy) ** 0.5
    if n < 2 * trim + 30:
        return ""
    u, v = dx / n, dy / n
    return k.arrow(a[0] + u * trim, a[1] + v * trim + off, dx - 2 * u * trim, dy - 2 * v * trim, col)


def picture(p: dict[str, Any], h: int = 400) -> str:
    c = p["pic"]
    g = _Plot([c["old"], c["new"]], h)
    p1, p2, p3 = ((g.x(a), g.y(b)) for a, b in (c["p1"], c["p2"], c["p3"]))
    lower = c["p3"][1] <= c["p2"][1]                                        # the new curve sits under the old one
    old, new = (RUST, GREEN) if lower else (GREEN, RUST)
    s = g.axes() + g.line(c["old"], old) + g.line(c["new"], new)
    side = -1 if lower else 1                                               # arrow 1 on the open side of the old curve
    s += _along(p1, p2, _c(p["week"]["price"]), side * 30)
    if abs(p3[1] - p2[1]) > 38:                                             # arrow 2 beside the stops, away from arrow 1
        s += k.arrow(p2[0] + (40 if p2[0] >= p1[0] else -40), p2[1], 0, p3[1] - p2[1], new)
    if ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5 > 42 and abs(p3[1] - p2[1]) > 38:
        s += _mark(*p2, old, "2")
    s += _mark(*p1, old, "1") + _mark(*p3, new, "3")
    s += _tag(p1[0], min(p1[1] + (side * 56 if side < 0 else 78), h - 78), f"{_md(p['base'])} · {p['base_spot']:,.0f}", old)
    s += _tag(p3[0], min(p3[1] + (56 if side < 0 else -36), h - 78), f"{_md(p['day'])} · {p['spot']:,.0f}", new)
    return k.svg(W, h, s, f"Two vol curves. SPX went from {p['base_spot']:,.0f} to {p['spot']:,.0f}: stop 1 to 2 is price moving along the old curve, 2 to 3 is the curve itself moving.")


def ledger(p: dict[str, Any]) -> str:
    rows, one = causes(p), p["one"] is not None
    x0, x1 = 440, 730
    run, ends = 0.0, [0.0]
    for r in rows:
        run += r[2]
        ends.append(run)
    lo, hi = min(ends), max(ends)
    X = lambda v: x0 + (v - lo) / max(hi - lo, 0.5) * (x1 - x0)  # noqa: E731,N806
    s = k.txt(850, 24, "Week", 25, MUTED, 600, "end") + (k.txt(W, 24, "Today", 25, MUTED, 600, "end") if one else "")
    step, run = 72, 0.0
    for i, (name, small, w, d) in enumerate(rows):
        y = 34 + i * step
        a, b = sorted((X(run), X(run + w)))
        s += k.txt(0, y + 30, name, 29, NAVY, 700) + k.txt(0, y + 59, small, 24, MUTED)
        s += k.rect(a, y + 15, max(b - a, 5), 36, _c(w), 3) + k.txt(850, y + 45, _n(w), 38, _c(w), 800, "end")
        if d is not None:
            s += k.txt(W, y + 43, _n(d), 29, _c(d), 700, "end")
        run += w
        if i < len(rows) - 1:
            s += k.seg(X(run), y + 51, X(run), y + 15 + step, MUTED, 2, True)
    y = 34 + len(rows) * step + 6
    t = p["week"]["total"]
    s += k.seg(0, y, W, y, LINE) + k.txt(0, y + 42, f"VIX {p['base_vix']:.1f} → {p['vix']:.1f}", 33, NAVY, 800)
    s += k.txt(850, y + 43, _n(t), 41, _c(t), 800, "end")
    if one:
        s += k.txt(W, y + 41, _n(p["one"]["total"]), 31, _c(p["one"]["total"]), 800, "end")
    return k.svg(W, y + 54, s, "VIX points by cause: " + ", ".join(f"{r[0]} {_n(r[2])}" for r in rows) + f", total {_n(t)}")


def _sub(t: str) -> str:
    return f'<div style="font-size: 28px; color: {MUTED}; margin-bottom: -8px">{t}</div>'


def _take(b: str, t: str) -> str:
    return f'<div style="background: {BOX}; border-left: 8px solid {RUST}; padding: 18px 28px; font-size: 31px; line-height: 1.3; color: {NAVY}"><b>{b}</b> {t}</div>'


def _h1(col: str, a: str, b: str) -> str:
    return f'<div style="font-size: 45px; font-weight: 800; letter-spacing: -.8px; line-height: 1.15; color: {NAVY}"><span style="color: {col}">{a}</span>{b}</div>'


def _page(p: dict[str, Any], no: int, title: str, body: str, src: str) -> str:
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title><style>{k.font_css()}*{{box-sizing: border-box}}body{{margin: 0; background: {PAGE}}}</style></head><body>
<div style="width: 1080px; height: 1350px; background: {PAGE}; color: {NAVY}; display: flex; flex-direction: column; {k.FONT}; font-variant-numeric: tabular-nums">
<div style="background: {NAVY}; border-bottom: 6px solid {RUST}; padding: 24px 56px 20px"><div style="font-size: 26px; font-weight: 700; color: {SEA}">VIX explained · {_md(p['base'])} → {_md(p['day'])} close</div>
<div style="font-size: 54px; line-height: 1.15; font-weight: 800; letter-spacing: -1px; color: #FFFFFF; margin-top: 6px">{title}</div></div>
<div id="body" style="padding: 18px 56px 0; display: flex; flex-direction: column; gap: 15px">{body}</div>
<div id="foot" style="margin-top: auto; padding: 10px 56px 18px; display: flex; justify-content: space-between; gap: 24px; font-size: 24px; line-height: 1.3; color: {MUTED}"><span>{src}</span><b style="white-space: nowrap">{no} / {3 if p.get("keys") else 2}</b></div>
</div></body></html>'''


def card_why(p: dict[str, Any]) -> str:
    s = p["week"]
    t = s["total"]
    a, b, line = headline(s)
    if p.get("week_vs"):
        line += " " + verdict(p["week_vs"])
    title = f"Why VIX {'fell' if t < 0 else 'rose'} {_pts(t)}" if abs(t) >= 1 else "Why VIX barely moved"
    body = (_h1(_c(t) if abs(t) >= 1 else NAVY, a, b) + _sub("SPX 30-day vol at each strike") + picture(p, (360 if p.get("week_vs") else 400) if abs(s["other"]) < 0.15 else 340)
            + _sub("Where each VIX point came from") + ledger(p) + _take("Read it as:", line))
    return _page(p, 1, title, body, f"Our SPX closing quotes, every strike. The same quotes rebuild VIX at {p['rebuilt']:.1f} (real {p['vix']:.1f}).")


WHAT = {"up": "Normal up week", "down": "Normal down week", "big": "Big drop, no new fear", "fear": "Big drop, fear returns"}


def picture2(p: dict[str, Any], h: int = 320) -> str:
    c, a = p["pic2"], p["ahead"]
    g = _Plot([c["now"], *([c["fear"]] if c["fear"] else [])], h)
    s = g.axes() + (g.line(c["fear"], RUST, True) if c["fear"] else "") + g.line(c["now"], GREEN)
    at = lambda x: (g.x(x), g.y(c["at"][str(x)]))  # noqa: E731
    now, up, big = at(p["spot"]), at(a["rows"][0]["spx"]), at(a["rows"][2]["spx"])
    s += _along(now, big, RUST, 30) + _along(now, up, GREEN, -28, 24)
    s += k.dot(*now, 13, NAVY, PAGE) + _mark(*up, GREEN, "A") + _mark(*at(a["rows"][1]["spx"]), RUST, "B") + _mark(*big, RUST, "B")
    if c["fear"]:
        y = min(g.y(c["fear_at"]), big[1] - 40)
        s += _mark(big[0], y, RUST, "C")
    s += _tag(now[0], min(now[1] + 58, h - 76), f"Now · {p['spot']:,.0f}", NAVY)
    return k.svg(W, h, s, "Today's vol curve with SPX moved up to A and down to B" + (", and the higher fear curve at C" if c["fear"] else ""))


def card_next(p: dict[str, Any]) -> str:
    a = p["ahead"]
    te = a["tell"]
    fear = a["fear_day"]
    grid = "display: grid; grid-template-columns: 52px 1fr 150px 170px; align-items: center"
    rows = "".join(
        f'<div style="{grid}; background: {MINT if r["what"] == "up" else BLUSH}; padding: 9px 20px; font-size: 29px; margin-bottom: 4px">'
        f'<span style="width: 38px; height: 38px; border-radius: 19px; background: {GREEN if r["what"] == "up" else RUST}; color: #FFFFFF; font-weight: 800; text-align: center; line-height: 38px; font-size: 25px">{r["key"]}</span>'
        f'<span style="font-weight: 600">{WHAT[r["what"]]}</span><span style="text-align: right">{r["spx"]:,.0f}</span>'
        f'<b style="text-align: right; font-size: 34px; color: {GREEN if r["what"] == "up" else RUST}">{r["vix"]:.0f}</b></div>' for r in a["rows"])
    head = (f'<div style="{grid}; padding: 0 20px 6px; font-size: 25px; color: {MUTED}"><span></span><span>If this happens</span>'
            f'<span style="text-align: right">SPX</span><span style="text-align: right">VIX about</span></div>')

    def box(col: str, bg: str, t: str, n: float, u: str) -> str:
        return (f'<div style="background: {bg}; border-top: 8px solid {col}; padding: 12px 22px 16px"><div style="font-size: 28px; font-weight: 700">{t}</div>'
                f'<div style="font-size: 54px; line-height: 1.15; font-weight: 800; letter-spacing: -1px; color: {col}">{n:.1f}</div><div style="font-size: 28px">{u}</div></div>')
    leg = f'Same process. <b style="color: {GREEN}">Solid: today\'s curve.</b>' + (f' <b style="color: {RUST}">Dashed: {_md(fear)} curve.</b>' if fear else "")
    top = (_h1(RUST, "VIX can jump", " on price alone.") if fear else _h1(GREEN, "VIX can drop", " on price alone."))
    body = (top + _sub(leg) + picture2(p) + f"<div>{head}{rows}</div>"
            + f'<div style="font-size: 30px; font-weight: 700; margin-bottom: -6px">The tell: 30-day vol at the {te["strike"]:,.0f} strike</div>'
            + '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 20px">'
            + (box(GREEN, MINT, "Normal once SPX is there", te["normal"], f"today {te['calm']:.1f}")
               + box(RUST, BLUSH, "Real fear above", te["real"], "more than the usual miss") if "normal" in te else
               box(GREEN, MINT, "Just price if it stays near", te["calm"], "today's level")
               + box(RUST, BLUSH, "Real fear if it climbs to", te["fear"], f"its {_md(fear)} level" if fear else "2 points above today")) + "</div>"
            + _take("Watch:", "one strike, not VIX. " + ("A rise to normal is not panic." if "normal" in te else "If it stays flat, it is not panic.")))
    return _page(p, 2, "What to watch from here", body, "Estimates, not a forecast or tested signal. In real selloffs the curve often lifts, so B is near the minimum.")


def picture3(p: dict[str, Any], h: int = 330) -> str:
    """Today's curve, and at each key level the vol that is normal once SPX gets there."""
    ks = p["keys"]
    lo, hi = min(ks[-1]["strike"], p["spot"]), max(ks[0]["strike"], p["spot"])
    pad = 0.06 * (hi - lo)
    now = [q for q in p["pic3"] if lo - pad <= q[0] <= hi + pad]
    want = sorted([(o["strike"], o["normal"]) for o in ks] + [(p["spot"], p["p_atm"])])
    g = _Plot([now, want], h)
    s = g.axes() + g.line(now, GREEN) + g.line(want, RUST, True)
    for o in ks:
        s += k.seg(g.x(o["strike"]), g.y(o["now"]), g.x(o["strike"]), g.y(o["normal"]), MUTED, 3)
        s += k.dot(g.x(o["strike"]), g.y(o["normal"]), 12, RUST, PAGE)
        s += _tag(g.x(o["strike"]), g.y(max(o["normal"], o["now"])) - 24, f"{o['normal']:.1f}", RUST)
    x, y = g.x(p["spot"]), g.y(p["p_atm"])
    s += k.dot(x, y, 13, NAVY, PAGE) + _tag(x, y + 52, f"Now · {p['spot']:,.0f}", NAVY)
    return k.svg(W, h, s, "Vol at each strike today, and the normal vol at each key level once SPX gets there")


def card_keys(p: dict[str, Any]) -> str:
    grid = "display: grid; grid-template-columns: 110px 1fr 110px 165px 175px; align-items: center"
    m = p["usual"]["k_miss"]
    rows, put = "", False
    here = (f'<div style="{grid}; background: {NAVY}; color: #FFFFFF; padding: 8px 20px; font-size: 28px; margin-bottom: 4px"><b>{p["spot"]:,.0f}</b><span>SPX now</span>'
            f'<b style="text-align: right">{p["p_atm"]:.1f}</b><span></span><span></span></div>')
    for o in p["keys"]:
        if not put and o["strike"] < p["spot"]:
            rows, put = rows + here, True
        up = o["strike"] > p["spot"]
        rows += (f'<div style="{grid}; background: {MINT if up else BLUSH}; padding: 10px 20px; font-size: 28px; line-height: 1.2; margin-bottom: 4px"><b>{o["strike"]:,.0f}</b><span>{" + ".join(o["names"])}</span>'
                 f'<span style="text-align: right">{o["now"]:.1f}</span><b style="text-align: right; font-size: 33px; color: {GREEN if up else RUST}">{o["normal"]:.1f}</b>'
                 f'<span style="text-align: right">{o["normal"] + m:.1f}</span></div>')
    rows += "" if put else here
    head = (f'<div style="{grid}; padding: 0 20px 6px; font-size: 24px; color: {MUTED}"><span>SPX</span><span>Why it matters</span><span style="text-align: right">Vol now</span>'
            f'<span style="text-align: right">Normal there</span><span style="text-align: right">Fear if above</span></div>')
    v = p.get("one_vs")
    chk = ""
    if v:
        chk = (f'<div style="border-top: 2px solid {LINE}; padding-top: 12px; font-size: 29px; line-height: 1.32"><b>Today\'s check:</b> same-strike vol moved {_n(p["one"]["level"])}, normal was {_n(v["normal"])}. '
               + ("Inside the usual daily miss, so no signal." if in_line(v) else verdict(v)) + "</div>")
    body = (_h1(NAVY, "Real fear, or just a normal move?", "") + _sub(f'<b style="color: {GREEN}">Solid: vol at each strike today.</b> <b style="color: {RUST}">Dashed: normal once SPX is there.</b>')
            + picture3(p) + f"<div>{head}{rows}</div>" + chk
            + _take("How to use it:", "when SPX reaches a level, compare vol at that strike with the normal number. Well above = real fear. Well below = the drop is not believed."))
    return _page(p, 3, "Key levels to monitor", body, f"30-day vol. Normal = last {p['usual']['n']} daily moves, usual miss {m:.1f} a day. A guide, not a tested signal.")


def write(p: dict[str, Any], out: Path) -> tuple[list[Path], list[str]]:
    pages = [card_why(p), card_next(p), *([card_keys(p)] if p.get("keys") else [])]
    return k.shoot([(f"vix_points_{p['day']}_{i}", h) for i, h in enumerate(pages, 1)], out)


def text(p: dict[str, Any]) -> str:
    """The lines under the picture."""
    s, a = p["week"], p["ahead"]
    x, y, line = headline(s)
    c = causes(p)
    r = {q["what"]: q for q in a["rows"]}
    te = a["tell"]
    v = p.get("week_vs")
    more = [f"**Same strikes:** {_n(s['level'])}, normal for this SPX move {_n(v['normal'])}. {verdict(v)}"] if v else []
    if p.get("keys"):
        more.append("**Key levels (normal vol there):** " + " · ".join(f"{o['strike']:,.0f} = {o['normal']:.1f}" for o in p["keys"]))
    return "\n".join([
        f"**VIX explained · {_md(p['base'])} → {_md(p['day'])}: {p['base_vix']:.1f} → {p['vix']:.1f}**",
        f"**{x}{y}** Read it as: {line}",
        "Points: " + " · ".join(f"{q[0]} {_n(q[2])}" for q in c), *more,
        f"**Next:** SPX {r['up']['spx']:,.0f} = VIX about {r['up']['vix']:.0f}; {r['big']['spx']:,.0f} with no new fear = about {r['big']['vix']:.0f}.",
        f"**Watch:** 30-day vol at {te['strike']:,.0f}. " + (f"Now {te['calm']:.1f}; about {te['normal']:.1f} is normal if SPX gets there, above {te['real']:.1f} = real fear." if "normal" in te else f"Near {te['calm']:.1f} = just price, {te['fear']:.1f} = real fear.") + " A guide, not a tested signal."]).replace("−", "-")
