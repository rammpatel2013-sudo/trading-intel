"""report_style.py - created 2026-12-04. ONE look for every report sent to Telegram (Mithil 12/04: "do for all.
standard format"). Style = the 12/03 v2 dark-pool / dealer-read pages he called better + the "How safe to trade?" page:
a green verdict band with number tiles on top, then sections where a chart carries the story and ONE plain line
explains it, details folded away. Phone first (390 px, no sideways scroll), light + dark, big text, and every number
and chart written into the HTML (inline SVG) - Telegram's phone preview runs no scripts and loads no web fonts.

Use:
    from trading_intel import report_style as rs
    rs.page("Daily brief", rs.hero("Fri 12/04 - before the open", "Dealers short gamma", [("7,371", "SPX")]),
            [rs.section("Levels", "One line on what it means.", rs.ladder(...))], foot="Data: ...")
Colours: g = good / calm / up, r = trouble / down, a = caution, n = no data, b = calls, o = puts.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Sequence

esc = html.escape

CSS = """
:root{--bg:#fff;--ink:#0f1d19;--mut:#45544f;--rule:#d9e2de;--card:#f2f7f4;--g:#0f8a57;--r:#d9452f;--a:#b97a00;
--n:#7d8a86;--b:#2f6fb3;--o:#d96f1e;--p:#7c5cff;--hero:#00463c;--heroink:#e6f5c8}
@media(prefers-color-scheme:dark){:root{--bg:#0b1512;--ink:#eef5f1;--mut:#b4c6be;--rule:#25342f;--card:#13201c;
--g:#5fd39a;--r:#ff7a66;--a:#f2b134;--n:#8f9c97;--b:#7fb4ff;--o:#ffa060;--p:#a594ff;--hero:#06372f}}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,
"Helvetica Neue",Arial,sans-serif}
h1,h2{margin:0;line-height:1.15;font-weight:800;letter-spacing:-.01em}
h2{font-size:17px;margin:0 0 2px}
.band{padding:12px 14px}.wrap{max-width:640px;margin:0 auto}
.cap{color:var(--mut);font-size:13px;margin:0 0 6px}
.hero{background:var(--hero);color:var(--heroink)}.hero h1{color:#fff;font-size:20px;margin:2px 0 0}
.kick{font-size:12px;opacity:.85}
.tone{display:inline-block;margin-top:6px;padding:2px 9px;border-radius:99px;font-weight:700;font-size:12px}
.tone.g{background:#5fd39a;color:#06281f}.tone.r{background:#ff7a66;color:#3a0b04}.tone.a{background:#f2b134;color:#2e2000}
.tone.n{background:#8f9c97;color:#111}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:10px}
.tiles div{background:rgba(255,255,255,.09);border-radius:8px;padding:6px 7px}
.tiles b{display:block;font-size:18px;font-weight:800;color:#fff;line-height:1.15}
.tiles span{display:block;font-size:11px;line-height:1.25;opacity:.9}
.sec{border-top:1px solid var(--rule)}
svg{display:block;width:100%;height:auto;overflow:visible}
svg.c text{font:11px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;fill:var(--mut)}
svg.c text.k{fill:var(--ink);font-weight:700}
.chip{display:inline-block;padding:2px 8px;margin:2px 4px 2px 0;border-radius:99px;font-size:12px;font-weight:600;
background:var(--card);border:2px solid var(--rule)}
.chip.g{border-color:var(--g)}.chip.r{border-color:var(--r)}.chip.a{border-color:var(--a)}
.card{background:var(--card);border-radius:8px;padding:6px 10px;margin:4px 0}
.row{display:flex;gap:8px;align-items:baseline}.row .ic{font-size:14px;font-weight:800;min-width:1em}
.ic.g{color:var(--g)}.ic.r{color:var(--r)}.ic.a{color:var(--a)}.ic.n{color:var(--n)}
.row b{font-size:14px;margin-right:6px}.row .t{color:var(--mut);font-size:13px}
details{margin:6px 0}summary{font-weight:700;cursor:pointer;padding:3px 0;font-size:14px}
details .card{font-size:13px}
.foot{font-size:11px;color:var(--mut);padding:14px 16px 26px}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:6px;vertical-align:middle}
.kv{display:grid;grid-template-columns:92px minmax(0,1fr);gap:2px 8px;font-size:13px}
.kv>span{color:var(--mut);font-weight:600}.kv b{font-weight:700}
.stack{display:flex;height:22px;border-radius:5px;overflow:hidden;font-size:12px;font-weight:700;color:#fff;margin:4px 0}
.stack div{display:flex;align-items:center;justify-content:center;min-width:0}
.mapbox{background:#fbfaf7;border-radius:8px;padding:6px}.mapbox svg{overflow:hidden}
.minis{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.mini{background:var(--card);border-radius:8px;padding:5px 8px 3px}.mini .t{font-size:11px;color:var(--mut);font-weight:700}
.mini .v{font-size:16px;font-weight:800;line-height:1.2}.mini .v small{font-size:11px;font-weight:700;margin-left:4px}
.legend{font-size:11px;color:var(--mut);margin:2px 0 4px}.legend i{display:inline-block;width:10px;height:3px;vertical-align:3px;margin:0 4px 0 8px}
.dot.g{background:var(--g)}.dot.r{background:var(--r)}.dot.a{background:var(--a)}.dot.n{background:var(--n)}
"""
COL = {"g": "var(--g)", "r": "var(--r)", "a": "var(--a)", "n": "var(--n)", "b": "var(--b)", "o": "var(--o)", "p": "var(--p)",
       "m": "var(--mut)", "i": "var(--ink)"}
W = 360  # chart width in SVG units (scales to the phone width)


def num(x: float | None, d: int = 0, sign: bool = False) -> str:
    if x is None:
        return "–"
    s = f"{x:+,.{d}f}" if sign else f"{x:,.{d}f}"
    return s.replace("-", "−")


def big(x: float | None) -> str:
    """Three significant digits: 1,234,567 -> 1.23M; 45,600 -> 45.6k; 961,640,000 -> 962M."""
    if x is None:
        return "–"
    a = abs(x)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k"), (1.0, "")):
        if a >= div or div == 1.0:
            v = a / div
            s = f"{v:.0f}" if v >= 100 or not suf else f"{v:.1f}" if v >= 10 else f"{v:.2f}"
            return ("−" if x < 0 else "") + s + suf
    return ""


def page(title: str, hero_html: str, sections: Iterable[str], foot: str = "") -> str:
    body = "".join(s for s in sections if s)
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{esc(title)}</title><style>{CSS}</style></head>'
            f'<body>{hero_html}{body}<div class="foot"><div class="wrap">{foot}</div></div></body></html>')


def hero(kicker: str, title: str, tiles: Sequence[tuple[str, str]] = (), tone: tuple[str, str] | None = None) -> str:
    """Verdict band: kicker line, one-line verdict, optional tone pill (text, g/r/a/n), 2-column number tiles."""
    pill = f'<div class="tone {tone[1]}">{esc(tone[0])}</div>' if tone else ""
    t = "".join(f"<div><b>{esc(v)}</b><span>{esc(lab)}</span></div>" for v, lab in tiles)
    return (f'<section class="band hero"><div class="wrap"><div class="kick">{esc(kicker)}</div><h1>{esc(title)}</h1>'
            f'{pill}{f"<div class=tiles>{t}</div>" if t else ""}</div></section>')


def section(title: str, caption: str, body: str) -> str:
    if not body:
        return ""
    cap = f'<p class="cap">{esc(caption)}</p>' if caption else ""
    return f'<section class="band sec"><div class="wrap"><h2>{esc(title)}</h2>{cap}{body}</div></section>'


def chips(items: Iterable[tuple[str, str]]) -> str:
    return "".join(f'<span class="chip {c}">{esc(t)}</span>' for t, c in items)


def rows(items: Iterable[tuple[str, str, str, str]]) -> str:
    """Icon rows: (icon, colour, bold line, small line) - e.g. ("▲", "g", "Back over 7,385", "moves slow")."""
    return "".join(f'<div class="card row"><span class="ic {c}">{esc(i)}</span><div><b>{esc(a)}</b>'
                   f'{f"<span class=t>{esc(b)}</span>" if b else ""}</div></div>' for i, c, a, b in items)


def details(summary: str, inner: str) -> str:
    return f"<details><summary>{esc(summary)}</summary>{inner}</details>" if inner else ""


def hbars(items: Sequence[tuple[str, float | None, str, str]], ref: float | None = None, ref_label: str = "",
          lab_w: int = 96) -> str:
    """Horizontal bars from 0: (label, value, colour key, value text). ref = dashed vertical line (e.g. 1.0)."""
    vals = [abs(v) for _, v, _, _ in items if v is not None] + ([abs(ref)] if ref else [])
    mx = max(vals) if vals else 1.0
    span = W - lab_w - 8 - 6.2 * max((len(t) for *_, t in items), default=6)  # room for the value text
    out, rh = [], 19
    for i, (lab, v, c, txt) in enumerate(items):
        y = 8 + i * rh
        w = 0 if v is None else max(2.0, abs(v) / mx * span)
        out.append(f'<text class="k" x="0" y="{y + 13}">{esc(lab)}</text>'
                   f'<rect x="{lab_w}" y="{y + 3}" width="{w:.1f}" height="12" rx="2" fill="{COL.get(c, c)}"/>'
                   f'<text x="{lab_w + w + 5:.1f}" y="{y + 13}" class="k">{esc(txt)}</text>')
    h = 12 + len(items) * rh
    if ref:
        x = lab_w + abs(ref) / mx * span
        out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="2" y2="{h}" stroke="var(--ink)" stroke-dasharray="3 3"/>'
                   f'<text x="{x:.1f}" y="0" text-anchor="middle">{esc(ref_label)}</text>')
    return f'<svg class="c" viewBox="0 -12 {W} {h + 12}" role="img">{"".join(out)}</svg>'


def diverge(items: Sequence[tuple[str, float | None, str]], unit: str = "%", lab_w: int = 70, d: int = 1,
            texts: Sequence[str] | None = None) -> str:
    """Bars left (negative, coral) / right (positive, green) of a zero line: (label, value, small note).
    With ``texts`` (one per item) every value text sits right of the zero line, so long texts never run into the
    labels; the zero line moves left to make room."""
    vals = [abs(v) for _, v, _ in items if v is not None] or [1.0]
    mx = max(vals) or 1.0
    out, rh = [], 19
    if texts:
        tw = 6.0 * max((len(t) for t in texts), default=4) + 8
        has_pos = any(v is not None and v > 0 for _, v, _ in items)
        has_neg = any(v is not None and v < 0 for _, v, _ in items)
        room = W - lab_w - tw
        pos_room = room * (0.45 if has_neg else 1.0) if has_pos else 0.0
        mid = W - tw - pos_room
        scale = min(x for x in ((mid - lab_w - 4) if has_neg else None, pos_room if has_pos else None) if x) or 1.0
    else:
        mid = lab_w + (W - lab_w) / 2
        scale = (W - lab_w) / 2 - 46
    for i, (lab, v, note) in enumerate(items):
        y = 4 + i * rh
        out.append(f'<text class="k" x="0" y="{y + 14}">{esc(lab)}</text>')
        if v is None:
            out.append(f'<text x="{mid + 4:.0f}" y="{y + 14}">no data</text>')
            continue
        w = max(2.0, abs(v) / mx * scale)
        x = mid if v >= 0 else mid - w
        col = "var(--g)" if v >= 0 else "var(--r)"
        if texts:
            tx, anc, txt = (mid + w + 4 if v >= 0 else mid + 4), "start", texts[i]
        else:
            tx, anc = (mid + w + 4, "start") if v >= 0 else (mid - w - 4, "end")
            txt = num(v, d, True) + unit
        out.append(f'<rect x="{x:.1f}" y="{y + 3}" width="{w:.1f}" height="12" rx="2" fill="{col}"/>'
                   f'<text class="k" x="{tx:.1f}" y="{y + 14}" text-anchor="{anc}">{esc(txt)}</text>')
        if note:
            out.append(f'<text x="{W}" y="{y + 15}" text-anchor="end">{esc(note)}</text>')
    h = 8 + len(items) * rh
    out.append(f'<line x1="{mid:.1f}" x2="{mid:.1f}" y1="0" y2="{h}" stroke="var(--ink)"/>')
    return f'<svg class="c" viewBox="0 0 {W} {h}" role="img">{"".join(out)}</svg>'


def spark(vals: Sequence[float | None], colour: str = "i", w: int = 110, h: int = 30) -> str:
    pts = [(i, v) for i, v in enumerate(vals) if v is not None]
    if len(pts) < 2:
        return ""
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    rng = (hi - lo) or 1.0
    n = len(vals) - 1 or 1
    p = " ".join(f"{i / n * (w - 4) + 2:.1f},{h - 3 - (v - lo) / rng * (h - 6):.1f}" for i, v in pts)
    return (f'<svg class="c" viewBox="0 0 {w} {h}" style="width:{w}px;display:inline-block;vertical-align:middle">'
            f'<polyline points="{p}" fill="none" stroke="{COL.get(colour, colour)}" stroke-width="2"/></svg>')


def ladder(levels: Sequence[tuple[float, str, str]], spot: float, bands: Sequence[tuple[float, float, str, str]] = (),
           pad: float = 0.15) -> str:
    """Vertical price ladder, high at the top. levels: (price, label, colour); bands: (lo, hi, colour, label) shaded.
    Labels are spread so they never overlap; a thin leader joins each label to its price."""
    prices = [p for p, _, _ in levels] + [spot] + [x for b in bands for x in b[:2]]
    lo, hi = min(prices), max(prices)
    rng = (hi - lo) or 1.0
    lo, hi = lo - rng * pad, hi + rng * pad
    hh = 210
    y = lambda p: 10 + (hi - p) / (hi - lo) * (hh - 20)
    ax = 150
    out = [f'<line x1="{ax}" x2="{ax}" y1="6" y2="{hh - 6}" stroke="var(--rule)" stroke-width="3"/>']
    for b_lo, b_hi, c, _lab in bands:
        y1, y2 = y(b_hi), y(b_lo)
        out.append(f'<rect x="{ax - 14}" y="{y1:.1f}" width="28" height="{y2 - y1:.1f}" rx="4" fill="{COL.get(c, c)}" '
                   f'opacity=".22"/>')
    items = sorted(levels, key=lambda t: -t[0])
    ys, last = [], -99.0
    for p, _, _ in items:  # spread labels at least 17 units apart
        yy = max(y(p), last + 14)
        ys.append(yy)
        last = yy
    over = ys[-1] - (hh - 8) if ys else 0
    if over > 0:
        ys = [v - over for v in ys]
    for (p, lab, c), ly in zip(items, ys, strict=True):
        py, col = y(p), COL.get(c, c)
        out.append(f'<line x1="{ax - 12}" x2="{ax + 12}" y1="{py:.1f}" y2="{py:.1f}" stroke="{col}" stroke-width="3"/>'
                   f'<line x1="{ax + 12}" x2="{ax + 24}" y1="{py:.1f}" y2="{ly:.1f}" stroke="{col}" stroke-width="1"/>'
                   f'<text class="k" x="{ax + 28}" y="{ly + 4:.1f}">{num(p)}</text>'
                   f'<text x="{ax + 76}" y="{ly + 4:.1f}">{esc(lab)}</text>')
    sy = y(spot)
    out.append(f'<circle cx="{ax}" cy="{sy:.1f}" r="7" fill="var(--ink)"/>'
               f'<text class="k" x="{ax - 22}" y="{sy + 5:.1f}" text-anchor="end">price {num(spot)}</text>')
    for i, (b_lo, b_hi, c, lab) in enumerate(bands):  # legend under the chart, never on top of the price label
        ly = hh + 8 + i * 20
        out.append(f'<rect x="0" y="{ly - 11}" width="22" height="14" rx="3" fill="{COL.get(c, c)}" opacity=".3"/>'
                   f'<text x="30" y="{ly}">{esc(lab)} {num(b_lo)} – {num(b_hi)}</text>')
    return f'<svg class="c" viewBox="0 0 {W} {hh + 8 + len(bands) * 20}" role="img">{"".join(out)}</svg>'


def range_bars(items: Sequence[tuple[str, float, float, float, str]]) -> str:
    """One horizontal range per row with the price dot: (label, low, high, price, note)."""
    out, rh, x0, x1 = [], 32, 70, W - 6
    for i, (lab, lo, hi, p, note) in enumerate(items):
        y = 6 + i * rh
        f = 0.5 if hi == lo else min(1.0, max(0.0, (p - lo) / (hi - lo)))
        px = x0 + f * (x1 - x0)
        col = "var(--a)" if f < 1 / 3 or f > 2 / 3 else "var(--g)"
        out.append(f'<text class="k" x="0" y="{y + 15}">{esc(lab)}</text>'
                   f'<rect x="{x0}" y="{y + 6}" width="{x1 - x0}" height="8" rx="4" fill="var(--rule)"/>'
                   f'<circle cx="{px:.1f}" cy="{y + 10}" r="6" fill="{col}"/>'
                   f'<text x="{x0}" y="{y + 26}">{num(lo)}</text><text x="{x1}" y="{y + 26}" text-anchor="end">'
                   f'{num(hi)}</text><text x="{(x0 + x1) / 2:.0f}" y="{y + 26}" text-anchor="middle">{esc(note)}</text>')
    return f'<svg class="c" viewBox="0 0 {W} {6 + len(items) * rh}" role="img">{"".join(out)}</svg>'


def columns(items: Sequence[tuple[str, float | None, str]], fmt: int = 1, unit: str = "") -> str:
    """Small vertical columns from a shared base: (label, value, colour)."""
    vals = [v for _, v, _ in items if v is not None] or [1.0]
    mx = max(vals) or 1.0
    n = len(items)
    cw = min(70, (W - 10) / max(n, 1) - 12)
    out = []
    for i, (lab, v, c) in enumerate(items):
        x = 6 + i * (cw + 12)
        h = 0 if v is None else max(2.0, v / mx * 50)
        out.append(f'<rect x="{x:.1f}" y="{70 - h:.1f}" width="{cw:.1f}" height="{h:.1f}" rx="4" fill="{COL.get(c, c)}"/>'
                   f'<text class="k" x="{x + cw / 2:.1f}" y="{65 - h:.1f}" text-anchor="middle">{num(v, fmt)}{unit}</text>'
                   f'<text x="{x + cw / 2:.1f}" y="84" text-anchor="middle">{esc(lab)}</text>')
    return f'<svg class="c" viewBox="0 0 {W} 88" role="img">{"".join(out)}</svg>'


def trend_rows(items: Sequence[tuple[str, Sequence[float | None], str, str]]) -> str:
    """One compact line per name: (label, series, value text, colour) - label, sparkline, value; dot = latest."""
    rh, out = 24, []
    x0 = max(60.0, 6.6 * max((len(lab) for lab, *_ in items), default=4) + 8)
    sw = W - x0 - 72
    for i, (lab, vals, txt, c) in enumerate(items):
        y = i * rh
        pts = [(j, v) for j, v in enumerate(vals) if v is not None]
        out.append(f'<text class="k" x="0" y="{y + 15}">{esc(lab)}</text>')
        if len(pts) >= 2:
            lo, hi = min(v for _, v in pts), max(v for _, v in pts)
            rng, n = (hi - lo) or 1.0, (len(vals) - 1) or 1
            xy = [(x0 + j / n * sw, y + 19 - (v - lo) / rng * 15) for j, v in pts]
            p = " ".join(f"{a:.1f},{b:.1f}" for a, b in xy)
            out.append(f'<polyline points="{p}" fill="none" stroke="var(--ink)" stroke-width="1.6"/>'
                       f'<circle cx="{xy[-1][0]:.1f}" cy="{xy[-1][1]:.1f}" r="2.8" fill="{COL.get(c, c)}"/>')
        out.append(f'<text class="k" x="{W}" y="{y + 15}" text-anchor="end" style="fill:{COL.get(c, c)}">{esc(txt)}</text>')
    return f'<svg class="c" viewBox="0 0 {W} {len(items) * rh}" role="img">{"".join(out)}</svg>'


def kv(items: Iterable[tuple[str, str]]) -> str:
    """Compact label / value grid. Values are HTML (callers escape their own text)."""
    body = "".join(f"<span>{esc(k)}</span><div>{v}</div>" for k, v in items)
    return f'<div class="kv">{body}</div>' if body else ""


def stack(parts: Sequence[tuple[float, str, str]]) -> str:
    """One 100% bar split into parts: (share %, colour key, text)."""
    return '<div class="stack">' + "".join(
        f'<div style="flex:{max(v, 0.5)} 1 0;background:{COL.get(c, c)}">{esc(t)}</div>' for v, c, t in parts) + "</div>"


def _ticks(lo: float, hi: float, n: int = 3) -> list[float]:
    return [lo + (hi - lo) * k / (n - 1) for k in range(n)]


def lines(series: Sequence[tuple[str, str, Sequence[float | None]]], xs: Sequence[object], *, h: int = 130,
          fmt: str = "{:,.1f}", zero: bool = False, vline: float | None = None, vline_label: str = "spot",
          right: tuple[str, str, Sequence[float | None]] | None = None, xfmt: object = str) -> str:
    """Multi-line chart: series = (label, colour key, ys); label ending "(prior)" is dashed. xs numeric or labels.
    right = a second series on its own scale (thin, faint). vline = numeric x to mark (e.g. spot)."""
    vals = [v for _, _, ys in series for v in ys if v is not None] + ([0.0] if zero else [])
    if len(xs) < 2 or not vals:
        return '<p class="cap">Not enough history yet.</p>'
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or 1.0
    lo, hi = lo - pad, hi + pad
    pl, pr, pt, pb = 40, (40 if right else 6), 6, 16
    num_x = all(isinstance(x, (int, float)) for x in xs)
    x0, x1 = (float(xs[0]), float(xs[-1])) if num_x else (0.0, float(len(xs) - 1))
    span = (x1 - x0) or 1.0
    fx = (lambda i: pl + ((float(xs[i]) if num_x else i) - x0) / span * (W - pl - pr))
    fy = (lambda v, a=lo, b=hi: pt + (b - v) / (b - a) * (h - pt - pb))
    out = []
    for t in _ticks(lo + pad, hi - pad):
        out.append(f'<line x1="{pl}" x2="{W - pr}" y1="{fy(t):.1f}" y2="{fy(t):.1f}" stroke="var(--rule)"/>'
                   f'<text x="{pl - 4}" y="{fy(t) + 4:.1f}" text-anchor="end">{esc(fmt.format(t))}</text>')
    if zero and lo < 0 < hi:
        out.append(f'<line x1="{pl}" x2="{W - pr}" y1="{fy(0):.1f}" y2="{fy(0):.1f}" stroke="var(--mut)" '
                   f'stroke-dasharray="4 3"/>')
    if right:
        rv = [v for v in right[2] if v is not None]
        if rv:
            rlo, rhi = min(rv), max(rv)
            rhi = rhi if rhi > rlo else rlo + 1
            pts = " ".join(f"{fx(i):.1f},{fy(v, rlo, rhi):.1f}" for i, v in enumerate(right[2]) if v is not None)
            out.append(f'<polyline points="{pts}" fill="none" stroke="{COL.get(right[1], right[1])}" '
                       f'stroke-width="1.2" opacity=".55"/>')
            for t in (rlo, rhi):
                out.append(f'<text x="{W - pr + 4}" y="{fy(t, rlo, rhi) + 4:.1f}">{t:,.0f}</text>')
    for lab, c, ys in series:
        pts = [(fx(i), fy(v)) for i, v in enumerate(ys) if v is not None]
        if len(pts) < 2:
            continue
        dash = ' stroke-dasharray="5 4"' if lab.endswith("(prior)") else ""
        out.append(f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}" fill="none" '
                   f'stroke="{COL.get(c, c)}" stroke-width="2"{dash}/>')
        if not dash:
            out.append(f'<circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="3" fill="{COL.get(c, c)}"/>')
    if vline is not None and num_x:
        xv = fx_val = pl + (vline - x0) / span * (W - pl - pr)
        out.append(f'<line x1="{xv:.1f}" x2="{fx_val:.1f}" y1="{pt}" y2="{h - pb}" stroke="var(--ink)" '
                   f'stroke-dasharray="2 3"/><text class="k" x="{xv + 3:.1f}" y="{pt + 9}">{esc(vline_label)}</text>')
    for i in sorted({0, len(xs) // 2, len(xs) - 1}):
        anc = "start" if i == 0 else "end" if i == len(xs) - 1 else "middle"
        out.append(f'<text x="{fx(i):.1f}" y="{h - 3}" text-anchor="{anc}">{esc(str(xfmt(xs[i])))}</text>')
    leg = "".join(f'<i style="background:{COL.get(c, c)}"></i>{esc(lab)}' for lab, c, _ in series)
    if right:
        leg += f'<i style="background:{COL.get(right[1], right[1])};opacity:.55"></i>{esc(right[0])} (right)'
    legend = f'<div class="legend">{leg}</div>' if len(series) > 1 or right else ""
    return f'<svg class="c" viewBox="0 0 {W} {h}" role="img">{"".join(out)}</svg>{legend}'


def mini(title: str, ys: Sequence[float | None], colour: str = "b", value: str = "", chip: tuple[str, str] | None = None,
         ys2: Sequence[float | None] | None = None, xs: Sequence[str] = ()) -> str:
    """One small trend card: title, latest value + arrow (start -> end), optional chip, a 160x46 line."""
    pts = [(i, v) for i, v in enumerate(ys) if v is not None]
    if len(pts) < 2:
        return f'<div class="mini"><div class="t">{esc(title)}</div><div class="v">{esc(value or "–")}</div></div>'
    allv = [v for _, v in pts] + [v for v in (ys2 or []) if v is not None]
    lo, hi = min(allv), max(allv)
    rng = (hi - lo) or 1.0
    n = (len(ys) - 1) or 1
    w, h = 160, 46
    bot = 12 if xs else 4

    def path(seq: Sequence[float | None]) -> str:
        return " ".join(f"{2 + i / n * (w - 6):.1f},{h - bot - (v - lo) / rng * (h - bot - 6):.1f}"
                        for i, v in enumerate(seq) if v is not None)

    up = pts[-1][1] > pts[0][1]
    arrow = ("▲" if up else "▼") if pts[-1][1] != pts[0][1] else "–"
    col = COL.get(colour, colour)
    extra = (f'<polyline points="{path(ys2)}" fill="none" stroke="{col}" stroke-width="1.3" stroke-dasharray="3 3" '
             f'opacity=".7"/>' if ys2 else "")
    last = pts[-1]
    svg = (f'<svg class="c" viewBox="0 0 {w} {h}">{extra}<polyline points="{path(ys)}" fill="none" stroke="{col}" '
           f'stroke-width="2"/><circle cx="{2 + last[0] / n * (w - 6):.1f}" '
           f'cy="{h - bot - (last[1] - lo) / rng * (h - bot - 6):.1f}" r="2.8" fill="{col}"/>'
           + (f'<text x="2" y="{h - 1}" style="font-size:9px">{esc(xs[0])}</text><text x="{w - 2}" y="{h - 1}" '
              f'text-anchor="end" style="font-size:9px">{esc(xs[-1])}</text>' if xs else "") + "</svg>")
    ch = f' <span class="chip {chip[1]}" style="font-size:10px;padding:0 6px">{esc(chip[0])}</span>' if chip else ""
    return (f'<div class="mini"><div class="t">{esc(title)}{ch}</div><div class="v" style="color:{col}">'
            f'{esc(value)}<small>{arrow}</small></div>{svg}</div>')


def minis(cells: Iterable[str]) -> str:
    body = "".join(cells)
    return f'<div class="minis">{body}</div>' if body else ""


def heat(row_labels: Sequence[str], col_labels: Sequence[str], values: Sequence[Sequence[float | None]], *,
         fmt: str = "{:.1f}", mode: str = "level") -> str:
    """Grid of numbers with a colour wash. mode "level" = low pale -> high strong (blue); "change" = green up /
    coral down, strength by size. Fits 7-8 columns on a phone."""
    flat = [v for row in values for v in row if v is not None]
    if not flat:
        return ""
    lo, hi = min(flat), max(flat)
    big_abs = max(abs(v) for v in flat) or 1.0
    lw, rh = 46, 17
    cw = (W - lw) / max(len(col_labels), 1)
    out = [f'<text x="{lw + (j + .5) * cw:.1f}" y="11" text-anchor="middle">{esc(c)}</text>'
           for j, c in enumerate(col_labels)]
    for i, (lab, row) in enumerate(zip(row_labels, values, strict=False)):
        y = 16 + i * rh
        out.append(f'<text class="k" x="0" y="{y + 12}">{esc(lab)}</text>')
        for j, v in enumerate(row):
            if v is None:
                continue
            if mode == "change":
                col, op = ("var(--g)" if v >= 0 else "var(--r)"), 0.15 + 0.75 * min(1.0, abs(v) / big_abs)
            else:
                col, op = "var(--b)", 0.12 + 0.78 * ((v - lo) / ((hi - lo) or 1.0))
            x = lw + j * cw
            out.append(f'<rect x="{x + 1:.1f}" y="{y}" width="{cw - 2:.1f}" height="{rh - 2}" rx="2" fill="{col}" '
                       f'opacity="{op:.2f}"/><text class="k" x="{x + cw / 2:.1f}" y="{y + 12}" text-anchor="middle" '
                       f'style="font-size:10px">{esc(fmt.format(v))}</text>')
    return f'<svg class="c" viewBox="0 0 {W} {18 + len(row_labels) * rh}" role="img">{"".join(out)}</svg>'


def checks(row_labels: Sequence[str], col_labels: Sequence[str], values: Sequence[Sequence[bool | None]],
           totals: Sequence[str] | None = None) -> str:
    """Yes / no grid: ✓ green, ✗ coral, – grey. Optional totals row under it (one text per column)."""
    lw, rh = 172, 22
    cw = (W - lw) / max(len(col_labels), 1)
    out = [f'<text class="k" x="{lw + (j + .5) * cw:.1f}" y="12" text-anchor="middle">{esc(c)}</text>'
           for j, c in enumerate(col_labels)]
    rows = list(zip(row_labels, values, strict=False))
    for i, (lab, row) in enumerate(rows):
        y = 18 + i * rh
        out.append(f'<text x="0" y="{y + 14}" style="font-size:11px">{esc(lab)}</text>')
        for j, v in enumerate(row):
            col, sym = (("var(--n)", "–") if v is None else ("var(--g)", "✓") if v else ("var(--r)", "✗"))
            x = lw + j * cw + cw / 2
            out.append(f'<rect x="{x - 13:.1f}" y="{y + 1}" width="26" height="18" rx="4" fill="{col}" opacity=".9"/>'
                       f'<text x="{x:.1f}" y="{y + 14}" text-anchor="middle" style="fill:#fff;font-weight:800">{sym}</text>')
    h = 20 + len(rows) * rh
    if totals:
        out.append(f'<line x1="0" x2="{W}" y1="{h}" y2="{h}" stroke="var(--rule)"/>'
                   f'<text class="k" x="0" y="{h + 15}">Passed</text>')
        for j, t in enumerate(totals):
            out.append(f'<text class="k" x="{lw + (j + .5) * cw:.1f}" y="{h + 15}" text-anchor="middle">{esc(t)}</text>')
        h += 22
    return f'<svg class="c" viewBox="0 0 {W} {h}" role="img">{"".join(out)}</svg>'
