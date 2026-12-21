"""Weekly fear card 4 (2026-12-20): correlation against dispersion as a map with numbered stops + a from -> to table.

The stops are the turning points of the last 40 sessions (vol/fear_facts.turning_points). Arrows and labels place
themselves: each one tries a few positions and takes the one that touches the least.
"""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from typing import Any

from trading_intel.report_pages import fear_kit as k
from trading_intel.vol import fear_words as fw

H, L, R, T, B = 548, 58, 966, 36, 480
Box = tuple[float, float, float, float]


def _hit(a: Box, b: Box) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _curve(a: tuple[float, float], b: tuple[float, float], bend: float) -> list[tuple[float, float]]:
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - bend
    return [((1 - t) ** 2 * a[0] + 2 * t * (1 - t) * mx + t * t * b[0], (1 - t) ** 2 * a[1] + 2 * t * (1 - t) * my + t * t * b[1])
            for t in (i / 24 for i in range(25))]


def _apart(at: list[tuple[float, float]], gap: float = 48) -> list[tuple[float, float]]:
    """Nudge stops that sit on top of each other just far enough to see both numbers."""
    q = [list(a) for a in at]
    for _ in range(40):
        for i in range(len(q)):
            for j in range(i + 1, len(q)):
                dx, dy = q[j][0] - q[i][0], q[j][1] - q[i][1]
                n = (dx * dx + dy * dy) ** 0.5
                if n < gap:
                    u, v = (dx / n, dy / n) if n > 1 else (0.0, 1.0)
                    s = (gap - n) / 2 + 0.2
                    q[i], q[j] = [q[i][0] - u * s, q[i][1] - v * s], [q[j][0] + u * s, q[j][1] + v * s]
        q = [[min(max(a, L + 24), R - 24), min(max(b, T + 24), B - 24)] for a, b in q]
    return [(a, b) for a, b in q]


def _label(name: str, at: tuple[float, float], blocked: list[Box], size: int = 28) -> tuple[float, float, Box]:
    """(centre x, baseline y, box) of the least crowded spot around a dot."""
    w = k.wide(name, size) + 6
    best = None
    for rank, (dx, dy) in enumerate(((0, 54), (0, -34), (w / 2 + 30, 10), (-w / 2 - 30, 10), (w / 2 + 14, 48), (-w / 2 - 14, 48),
                                     (w / 2 + 14, -28), (-w / 2 - 14, -28), (0, 80), (0, -62), (w / 2 + 40, 70), (-w / 2 - 40, 70))):
        x, y = at[0] + dx, at[1] + dy
        box = (x - w / 2, y - size * 0.8, x + w / 2, y + size * 0.25)
        out = max(0, L + 2 - box[0]) + max(0, box[2] - R) + max(0, T - box[1]) + max(0, box[3] - B)
        cost = sum(_hit(box, b) for b in blocked) + out * 400 + rank * 4
        if best is None or cost < best[0]:
            best = (cost, x, y, box)
    return best[1], best[2], best[3]  # type: ignore[index]


def picture(p: dict[str, Any]) -> str:
    m, st = p["map"], p["map"]["stops"]
    cs, ds = [s["cor"] for s in st] + [m["mid"][0]], [s["disp"] for s in st] + [m["mid"][1]]
    px, py = 0.15 * max(max(cs) - min(cs), 20), 0.2 * max(max(ds) - min(ds), 9)
    x0, x1, y0, y1 = max(min(cs) - px, 0), max(cs) + px, min(ds) - py, max(ds) + py
    # every corner keeps room for its name, however far the week went
    x0, y0 = min(x0, (m["mid"][0] - 0.24 * x1) / 0.76), min(y0, (m["mid"][1] - 0.2 * y1) / 0.8)
    x1, y1 = max(x1, (m["mid"][0] - 0.24 * x0) / 0.76), max(y1, (m["mid"][1] - 0.2 * y0) / 0.8)
    X = lambda v: L + (v - x0) / (x1 - x0) * (R - L)  # noqa: E731
    Y = lambda v: B - (v - y0) / (y1 - y0) * (B - T)  # noqa: E731
    cx, cy = X(m["mid"][0]), Y(m["mid"][1])
    b = k.rect(cx, T, R - cx, cy - T, k.ROSE) + k.rect(L, cy, cx - L, B - cy, k.SKY)
    b += k.rect(L, T, R - L, B - T, "none", 0, f'stroke="{k.GRID}" stroke-width="2"')
    b += k.seg(cx, T, cx, B, k.MUT, 2, True) + k.seg(L, cy, R, cy, k.MUT, 2, True)
    step = 5 if x1 - x0 <= 32 else 10 if x1 <= 60 else 20
    b += "".join(k.txt(min(X(v), R - 16), B + 30, v, 24, k.MUT, 500, "middle") for v in range(max(int(x0 // step + 1), 1) * step, int(x1) + 1, step))
    ys = 5 if y1 - y0 <= 26 else 10
    b += "".join(k.txt(L - 10, Y(v) + 8, v, 24, k.MUT, 500, "end") for v in range(int(y0 // ys + 1) * ys, int(y1) + 1, ys))
    b += k.txt((L + R) / 2, B + 60, "Correlation, next month (COR1M): higher = moving as one →", 26, k.INK, 600, "middle")
    b += k.txt(0, 24, "↑ Dispersion, next month (DSPX): higher = stocks land further apart", 26, k.INK, 600)

    at = _apart([(X(s["cor"]), Y(s["disp"])) for s in st])
    dots: list[Box] = [(x - 24, y - 24, x + 24, y + 24) for x, y in at]
    blocked = list(dots)
    # corner names first: each takes the emptier of its two corners
    for name, c, x, a, top in (("pickers", k.INK, L + 14, "start", True), ("panic", k.HOT, R - 14, "end", True),
                               ("quiet", k.CALM, L + 14, "start", False), ("wave", k.INK, R - 14, "end", False)):
        t1, t2 = fw.BOX[name], f"5%+ drop: {m['boxes'][name]['dip5']:.0f}%"
        w = max(k.wide(t1, 30), k.wide(t2, 26))
        other = (cx - 10, "end") if a == "start" else (cx + 14, "start")
        spots = [(x, a, T + 36 if top else B - 46), (x, a, cy - 46 if top else cy + 36)]
        if (cx - L if a == "start" else R - cx) > w + 40:
            spots += [(other[0], other[1], T + 36 if top else B - 46), (other[0], other[1], cy - 46 if top else cy + 36)]

        def box(s: tuple[float, str, float], w: float = w) -> Box:
            return (s[0] if s[1] == "start" else s[0] - w, s[2] - 26, s[0] + w if s[1] == "start" else s[0], s[2] + 40)
        sx, sa, sy = min(spots, key=lambda s: sum(_hit(box(s), d) for d in blocked))
        blocked.append(box((sx, sa, sy)))
        b += k.txt(sx, sy, t1, 30, c, 800, sa) + k.txt(sx, sy + 32, t2, 26, k.INK, 500, sa)
    # arrows
    lines = ""
    for i in range(len(at) - 1):
        up = st[i + 1]["cor"] > st[i]["cor"]
        best = None
        for bend in (24, -24, 50, -50, 90, -90, 140, 180, -130):
            pts = _curve(at[i], at[i + 1], bend)
            cost = abs(bend) * 0.3
            for q in pts[3:-3]:
                cost += sum(60 for j, d in enumerate(dots) if j not in (i, i + 1) and d[0] - 8 < q[0] < d[2] + 8 and d[1] - 8 < q[1] < d[3] + 8)
                cost += sum(8 for bx in blocked[len(dots):] if bx[0] < q[0] < bx[2] and bx[1] < q[1] < bx[3])
                cost += 80 if not (L < q[0] < R and T < q[1] < B) else 0
            if best is None or cost < best[0]:
                best = (cost, pts)
        pts = best[1]  # type: ignore[index]
        tip = next((q for q in reversed(pts) if ((q[0] - at[i + 1][0]) ** 2 + (q[1] - at[i + 1][1]) ** 2) ** 0.5 >= 24), pts[0])
        n = ((at[i + 1][0] - tip[0]) ** 2 + (at[i + 1][1] - tip[1]) ** 2) ** 0.5 or 1
        u, v = (at[i + 1][0] - tip[0]) / n, (at[i + 1][1] - tip[1]) / n
        c = k.HOT if up else k.CALM
        body = [q for q in pts[:pts.index(tip) + 1] if ((q[0] - tip[0]) ** 2 + (q[1] - tip[1]) ** 2) ** 0.5 >= 16] or [at[i]]
        lines += k.path([*body, (tip[0] - u * 14, tip[1] - v * 14)], c, 6)
        lines += (f'<path d="M{tip[0]:.1f} {tip[1]:.1f}L{tip[0] - u * 25 - v * 14:.1f} {tip[1] - v * 25 + u * 14:.1f}'
                  f'L{tip[0] - u * 25 + v * 14:.1f} {tip[1] - v * 25 - u * 14:.1f}Z" fill="{c}"></path>')
        blocked += [(q[0] - 7, q[1] - 7, q[0] + 7, q[1] + 7) for q in pts[2:-2]]
    b += lines
    for i, s in enumerate(st):
        b += k.dot(*at[i], 21, _col(st, i)) + k.txt(at[i][0], at[i][1] + 10, i + 1, 28, k.ON, 800, "middle")
    for i, s in enumerate(st):
        x, y, bx = _label(fw.d_(s["day"]), at[i], blocked)
        blocked.append(bx)
        b += k.txt(x, y, fw.d_(s["day"]), 28, _col(st, i), 800, "middle")
    return k.svg(k.W, H, b, "Map of correlation against dispersion with numbered stops, listed in the table below")


def _col(st: list[dict[str, Any]], i: int) -> str:
    return k.INK if i == 0 else k.HOT if st[i]["cor"] > st[i - 1]["cor"] else k.CALM


def table(p: dict[str, Any]) -> str:
    st = p["map"]["stops"]

    def ball(i: int) -> str:
        return (f'<span style="display: inline-block; width: 38px; height: 38px; border-radius: 19px; background: {_col(st, i)}; '
                f'color: {k.ON}; font-size: 25px; line-height: 38px; font-weight: 800; text-align: center">{i + 1}</span>')
    rows = ""
    for i in range(len(st) - 1):
        a, n = st[i], st[i + 1]
        up = n["cor"] > a["cor"]
        c = k.HOT if up else k.CALM
        bg = f"background: {k.ROSE if up else k.SKY}; padding: 7px 14px; border-top: 3px solid {k.PAPER}"

        def td(t: str, col: str = k.INK, w: int = 600, al: str = "right", bg: str = bg) -> str:
            return f'<td style="{bg}; text-align: {al}; font-weight: {w}; color: {col}; white-space: nowrap">{t}</td>'
        when = fw.d_(a["day"]) + " → " + fw.d_(n["day"])
        cor, disp = f"{a['cor']:.0f} → {n['cor']:.0f}", f"{a['disp']:.0f} → {n['disp']:.0f}"
        rows += ("<tr>" + td(f"{ball(i)} → {ball(i + 1)}", al="left") + td(when, al="left") + td(cor, c, 800) + td(disp)
                 + td(fw.pts((n["spx"] / a["spx"] - 1) * 100) + "%", c, 800) + "</tr>")

    def th(t: str, w: int, al: str = "right") -> str:
        return f'<th style="width: {w}%; padding: 0 14px 6px; text-align: {al}; font-size: 25px; font-weight: 600; color: {k.MUT}">{t}</th>'
    return (f'<table style="width: 100%; table-layout: fixed; border-collapse: separate; border-spacing: 0; font-size: 29px; line-height: 1.25; color: {k.INK}">'
            f'<thead><tr>{th("Move", 16, "left")}{th("From → to", 31, "left")}{th("Correlation", 19)}{th("Dispersion", 19)}{th("SPX", 15)}</tr></thead><tbody>{rows}</tbody></table>')


def body(p: dict[str, Any]) -> str:
    head, so = fw.together(p)
    return k.h1(head) + picture(p) + table(p) + k.take("Watch:", so)
