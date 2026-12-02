"""Trade grader - inline SVG charts for the phone card (2026-12-02). Python writes every mark; no scripts.

ladder()  price chart on one price axis: candles + EMA8 / EMA21 / SMA50, the level lines, and (full=True)
          side columns for volume by price, dealer gamma by price and the trade's P/L at expiry
osc()     RSI 14 and MACD 12/26/9 strips under a ladder, aligned to its candles
"""
from __future__ import annotations

import html

import numpy as np
import pandas as pd

W = 390
UP, DN = "#1D9E75", "#D85A30"
MA = (("ema8", "#BA7517", ""), ("ema21", "#378ADD", ""), ("sma50", "#8a8880", "5 4"))
LEVEL_STYLE = {
    "call_wall": ("#E24B4A", "Call wall", True), "put_wall": ("#1D9E75", "Put wall", True),
    "flip": ("#BA7517", "Gamma flip", True), "vpoc": ("#378ADD", "Volume POC", False),
    "fib382": ("#888780", "Fib .382", False), "fib500": ("#888780", "Fib .5", False),
    "fib618": ("#888780", "Fib .618", False), "avwap": ("#7F77DD", "AVWAP", False),
}


def _e(s: object) -> str:
    return html.escape(str(s), quote=True)


def _t(x: float, y: float, s: object, anchor: str = "start", cls: str = "lab") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" class="{cls}">{_e(s)}</text>'


def ladder(fr: pd.DataFrame, levels: dict[str, float], *, n: int, spot: float, title: str, full: bool,
           vp: tuple[np.ndarray, np.ndarray] | None = None, gamma: tuple[list, list] | None = None,
           payoff: tuple[list, list] | None = None, pocket: tuple[float, float] | None = None,
           value_area: tuple[float, float] | None = None, height: int = 430) -> str:
    d = fr.tail(n)
    lo, hi = float(d["l"].min()), float(d["h"].max())
    if full:
        near = [v for v in levels.values() if abs(v / spot - 1) < 0.08]
        lo, hi = min([lo, *near]), max([hi, *near])
    pad = (hi - lo) * 0.05
    lo, hi = lo - pad, hi + pad
    top, bot = 26, height - 8
    y = lambda p: bot - (p - lo) / (hi - lo) * (bot - top)  # noqa: E731
    x0, x1 = 46, (218 if full else W - 6)
    v0, v1, gz, g1, fm, f1 = 222, 254, 268, 312, 330, W - 6
    o = [f'<svg viewBox="0 0 {W} {height}" width="100%" role="img" aria-label="{_e(title)}">']
    o.append(_t(4, 16, title, cls="ttl"))
    if full:
        for lab, xc in (("Vol", (v0 + v1) / 2), ("Gamma", (gz + g1) / 2 + 4), ("P/L", (fm + f1) / 2)):
            o.append(_t(xc, 16, lab, "middle", "sub"))
    step = next(s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500) if (hi - lo) / s <= 8)
    for p in np.arange(np.ceil(lo / step) * step, hi, step):
        o.append(f'<line x1="{x0}" x2="{W-4}" y1="{y(p):.1f}" y2="{y(p):.1f}" class="grid"/>')
        o.append(_t(x0 - 4, y(p) + 5, f"{p:g}", "end", "ax"))
    for (a, b), cls in ((value_area or (None, None), "va"), (pocket or (None, None), "pk")):
        if a is not None and b > lo and a < hi:
            o.append(f'<rect x="{x0}" y="{y(min(b, hi)):.1f}" width="{W-4-x0}" '
                     f'height="{y(max(a, lo)) - y(min(b, hi)):.1f}" class="{cls}"/>')
    shown = {k: v for k, v in levels.items() if k in LEVEL_STYLE and lo < v < hi}
    for k, v in shown.items():
        col, _, solid = LEVEL_STYLE[k]
        dash = "" if solid else ' stroke-dasharray="4 3"'
        o.append(f'<line x1="{x0}" x2="{(g1 if full else x1):.0f}" y1="{y(v):.1f}" y2="{y(v):.1f}" '
                 f'stroke="{col}" stroke-width="{1.8 if solid else 1.2}"{dash}/>')
    cw = (x1 - x0) / max(len(d), 1)
    for i, r in enumerate(d.itertuples()):
        cx = x0 + cw * (i + 0.5)
        col = UP if r.c >= r.o else DN
        o.append(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{y(r.h):.1f}" y2="{y(r.l):.1f}" stroke="{col}"/>')
        yt, yb = y(max(r.c, r.o)), y(min(r.c, r.o))
        o.append(f'<rect x="{cx - cw * 0.36:.1f}" y="{yt:.1f}" width="{cw * 0.72:.1f}" '
                 f'height="{max(yb - yt, 1):.1f}" fill="{col}"/>')
    for k, col, dash in MA:
        pts = [f"{x0 + cw * (i + 0.5):.1f},{y(v):.1f}" for i, v in enumerate(d[k]) if pd.notna(v) and lo < v < hi]
        if len(pts) > 1:
            da = f' stroke-dasharray="{dash}"' if dash else ""
            o.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="2"{da}/>')
    o.append(f'<line x1="{x0}" x2="{W-4}" y1="{y(spot):.1f}" y2="{y(spot):.1f}" class="spot"/>')
    o.append(_t(x0 - 4, y(spot) + 5, f"{spot:.0f}", "end", "now"))
    used: list[float] = []
    for k in sorted(shown, key=lambda k: not LEVEL_STYLE[k][2]):
        yy = y(shown[k]) - 3
        if any(abs(yy - u) < 15 for u in used):
            if not LEVEL_STYLE[k][2]:
                continue
            while any(abs(yy - u) < 15 for u in used):
                yy += 15
        used.append(yy)
        o.append(_t(x0 + 2, yy, f"{LEVEL_STYLE[k][1]} {shown[k]:g}", cls="lvl"))
    if full and vp is not None:
        edges, vol = vp
        step_b = float(edges[1] - edges[0]) if len(edges) > 1 else 1.0
        vmax = float(vol.max()) or 1.0
        for e, v in zip(edges, vol, strict=False):
            if lo < e < hi and v > 0:
                o.append(f'<rect x="{v0}" y="{y(e + step_b):.1f}" width="{(v1 - v0) * v / vmax:.1f}" '
                         f'height="{max(y(e) - y(e + step_b) - 0.4, 0.4):.1f}" class="vp"/>')
    if full and gamma and gamma[0]:
        gs, gv = np.asarray(gamma[0], float), np.asarray(gamma[1], float)
        gmax = float(np.abs(gv).max()) or 1.0
        gzc = gz + (g1 - gz) * 0.25
        o.append(f'<line x1="{gzc:.1f}" x2="{gzc:.1f}" y1="{top}" y2="{bot}" class="axis"/>')
        pts = [f"{gzc + (g1 - gzc) * v / gmax:.1f},{y(s):.1f}" for s, v in zip(gs, gv, strict=False) if lo < s < hi]
        if pts:
            o.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="#7F77DD" stroke-width="2"/>')
    if full and payoff:
        grid, pl = np.asarray(payoff[0], float), np.asarray(payoff[1], float)
        m = (grid > lo) & (grid < hi)
        if m.any():
            span = max(float(np.abs(pl[m]).max()), 1e-6)
            fz = fm + (f1 - fm) * 0.35
            o.append(f'<line x1="{fz:.1f}" x2="{fz:.1f}" y1="{top}" y2="{bot}" class="axis"/>')
            pts = [f"{fz + (f1 - fz - 2) * min(max(v / span, -1.5), 1):.1f},{y(s):.1f}"
                   for s, v in zip(grid[m], pl[m], strict=False)]
            o.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="#0F6E56" stroke-width="2.4"/>')
    o.append("</svg>")
    return "".join(o)


def osc(fr: pd.DataFrame, *, n: int, full: bool) -> str:
    d = fr.tail(n)
    x0, x1 = 46, (218 if full else W - 6)
    cw = (x1 - x0) / max(len(d), 1)
    xs = [x0 + cw * (i + 0.5) for i in range(len(d))]
    o = [f'<svg viewBox="0 0 {W} 150" width="100%" role="img" aria-label="RSI and MACD">']
    ry = lambda v: 62 - v / 100 * 52  # noqa: E731
    o.append(_t(4, 16, "RSI", cls="sub"))
    for v in (30, 50, 70):
        o.append(f'<line x1="{x0}" x2="{x1}" y1="{ry(v):.1f}" y2="{ry(v):.1f}" class="grid"/>')
    o.append(_t(x0 - 4, ry(70) + 5, "70", "end", "ax") + _t(x0 - 4, ry(30) + 5, "30", "end", "ax"))
    pts = [f"{x:.1f},{ry(v):.1f}" for x, v in zip(xs, d["rsi"], strict=False) if pd.notna(v)]
    if pts:
        o.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="#7F77DD" stroke-width="2"/>')
        last = d["rsi"].dropna().iloc[-1]
        o.append(_t(x1 + 6, ry(last) + 5, f"{last:.0f}", cls="val"))
    vals = pd.concat([d["macd"], d["sig"], d["hist"]]).dropna()
    mm = float(vals.abs().max()) if len(vals) else 1.0
    my = lambda v: 112 - v / (mm or 1) * 30  # noqa: E731
    o.append(_t(4, 84, "MACD", cls="sub"))
    o.append(f'<line x1="{x0}" x2="{x1}" y1="{my(0):.1f}" y2="{my(0):.1f}" class="grid"/>')
    for x, h in zip(xs, d["hist"], strict=False):
        if pd.notna(h):
            yy = min(my(h), my(0))
            o.append(f'<rect x="{x - cw * 0.35:.1f}" y="{yy:.1f}" width="{cw * 0.7:.1f}" '
                     f'height="{max(abs(my(h) - my(0)), 0.5):.1f}" fill="{UP if h >= 0 else DN}" opacity="0.6"/>')
    for k, col in (("macd", "#378ADD"), ("sig", "#BA7517")):
        pts = [f"{x:.1f},{my(v):.1f}" for x, v in zip(xs, d[k], strict=False) if pd.notna(v)]
        if pts:
            o.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="1.8"/>')
    h_last = d["hist"].dropna()
    if len(h_last):
        o.append(_t(x1 + 6, my(h_last.iloc[-1]) + 5, f"{h_last.iloc[-1]:+.2f}", cls="val"))
    o.append(_t(x0, 146, str(d.index[0])[:10], cls="ax") + _t(x1, 146, str(d.index[-1])[:10], "end", "ax"))
    o.append("</svg>")
    return "".join(o)
