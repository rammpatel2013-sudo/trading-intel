"""Cross-asset vol board - the custom charts (2026-12-10): snapshot grid, IV-vs-RV scatter, 1-year IV range strips,
vol cone. Inline SVG in the standard kit's colours (report_style), phone first: one row per name, no wide tables.
Every number is written into the SVG (Telegram's phone preview runs no scripts). Descriptor only (rule 4).
"""

from __future__ import annotations

from collections.abc import Sequence

from trading_intel import report_style as rs

W = rs.W
esc = rs.esc
HI, LO = 75.0, 25.0


def _svg(h: float, body: Sequence[str]) -> str:
    return f'<svg class="c" viewBox="0 0 {W} {h:.0f}" role="img">{"".join(body)}</svg>'


def _pct_fill(p: float | None) -> tuple[str, float]:
    """Cell wash for a percentile: orange at/above 75 (stronger at 90), blue at/below 25 (stronger at 10)."""
    if p is None:
        return "", 0.0
    if p >= HI:
        return "var(--o)", 0.55 if p >= 90 else 0.3
    if p <= LO:
        return "var(--b)", 0.55 if p <= 10 else 0.3
    return "", 0.0


GRID_COLS = (("1M IV", "iv"), ("1wk", "iv_1w"), ("IV %ile", "iv_pct"), ("IV−RV", "ivrv"), ("Gap %ile", "spread_pct"),
             ("Cone", "cone_pos"), ("6M−1M", "term"))


def grid(rows: Sequence[dict], marks: dict[str, dict]) -> str:
    """One line per name: 7 small number cells. Percentile cells washed orange (high) / blue (low)."""
    lw, rh = 62, 21
    cw = (W - lw) / len(GRID_COLS)
    out = [f'<text x="{lw + (j + .5) * cw:.1f}" y="11" text-anchor="middle" style="font-size:10px">{esc(t)}</text>'
           for j, (t, _) in enumerate(GRID_COLS)]
    for i, r in enumerate(rows):
        y = 16 + i * rh
        star = " ✱" if (marks.get(r["sym"]) or {}).get("ok") else ""
        style = ' style="fill:var(--n)"' if r.get("thin") else ""
        out.append(f'<text class="k" x="0" y="{y + 14}"{style}>{esc(r["sym"] + star)}</text>')
        for j, (_, key) in enumerate(GRID_COLS):
            v = r.get(key)
            x = lw + j * cw
            fill, op = "", 0.0
            if key in ("iv_pct", "spread_pct", "cone_pos"):
                fill, op = _pct_fill(v)
                txt = "–" if v is None else f"{v:.0f}"
            elif key == "iv":
                txt = "–" if v is None else f"{v * 100:.1f}"
            elif key == "iv_1w":
                txt = "–" if v is None else f"{v:+.1f}"
                fill, op = (("var(--o)", 0.25) if (v or 0) >= 1 else ("var(--b)", 0.25) if (v or 0) <= -1 else ("", 0))
            else:
                txt = "–" if v is None else f"{v:+.1f}"
            if fill:
                out.append(f'<rect x="{x + 1:.1f}" y="{y + 1}" width="{cw - 2:.1f}" height="{rh - 3}" rx="3" '
                           f'fill="{fill}" opacity="{op}"/>')
            out.append(f'<text class="k" x="{x + cw / 2:.1f}" y="{y + 14}" text-anchor="middle" '
                       f'style="font-size:11px">{esc(txt.replace("-", "−"))}</text>')
    return _svg(18 + len(rows) * rh, out)


def scatter(rows: Sequence[dict]) -> str:
    """1-month implied (x) vs realized (y): above the diagonal = options price less than the market moved."""
    pts = [(r["iv"] * 100, r["rv"] * 100, r) for r in rows if r.get("iv") is not None and r.get("rv") is not None]
    if len(pts) < 3:
        return '<p class="cap">Not enough data.</p>'
    hi = max(max(a, b) for a, b, _ in pts) * 1.08
    pl, pb, pt = 30, 18, 8
    side = W - pl - 8
    h = side + pt + pb
    f = (lambda v: v / hi * side)
    out = [f'<rect x="{pl}" y="{pt}" width="{side}" height="{side}" fill="none" stroke="var(--rule)"/>',
           f'<line x1="{pl}" y1="{pt + side}" x2="{pl + side}" y2="{pt}" stroke="var(--mut)" stroke-dasharray="4 3"/>',
           f'<text x="{pl + 6}" y="{pt + 14}" style="fill:var(--b);font-weight:700">Implied below realized</text>',
           f'<text x="{pl + side - 6}" y="{pt + side - 6}" text-anchor="end" style="fill:var(--o);font-weight:700">'
           f'Implied above realized</text>']
    step = 10 if hi < 60 else 20
    for t in range(0, int(hi) + 1, step):
        out.append(f'<text x="{pl - 4}" y="{pt + side - f(t) + 4:.1f}" text-anchor="end">{t}</text>'
                   f'<text x="{pl + f(t):.1f}" y="{h - 4}" text-anchor="middle">{t}</text>')
    colour = {"US": "var(--b)", "World": "var(--o)", "Cross-asset": "var(--g)"}
    for a, b, r in pts:
        x, y = pl + f(a), pt + side - f(b)
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{colour.get(r["group"], "var(--n)")}"/>'
                   f'<text x="{x + 6:.1f}" y="{y + 4:.1f}" style="font-size:10px">{esc(r["sym"])}</text>')
    leg = ('<div class="legend">x = 1-month implied vol %, y = realized %<i style="background:var(--b)"></i>US'
           '<i style="background:var(--o)"></i>World<i style="background:var(--g)"></i>Cross-asset</div>')
    return _svg(h, out) + leg


def ranges(rows: Sequence[dict]) -> str:
    """1-year range of 1-month IV per name: grey track low..high, filled dot = today, open dot = a week ago."""
    have = [r for r in rows if r.get("iv") is not None]
    if not have:
        return ""
    lw, rh, x1 = 46, 22, W - 40
    out = []
    for i, r in enumerate(have):
        y = 4 + i * rh
        lo, hi = r.get("iv_lo"), r.get("iv_hi")
        out.append(f'<text class="k" x="0" y="{y + 13}">{esc(r["sym"])}</text>')
        if lo is None or hi is None or hi <= lo:
            out.append(f'<text x="{lw}" y="{y + 13}">{r["iv"] * 100:.1f} · history filling in</text>')
            continue
        fx = (lambda v, a=lo, b=hi: lw + (v - a) / (b - a) * (x1 - lw))
        out.append(f'<rect x="{lw}" y="{y + 6}" width="{x1 - lw}" height="7" rx="3.5" fill="var(--rule)"/>')
        if r.get("iv_wk") is not None and lo <= r["iv_wk"] <= hi:
            out.append(f'<circle cx="{fx(r["iv_wk"]):.1f}" cy="{y + 9.5}" r="4.5" fill="none" stroke="var(--mut)" '
                       f'stroke-width="1.6"/>')
        fill, _ = _pct_fill(r.get("iv_pct"))
        out.append(f'<circle cx="{fx(r["iv"]):.1f}" cy="{y + 9.5}" r="5" fill="{fill or "var(--ink)"}"/>'
                   f'<text class="k" x="{W}" y="{y + 13}" text-anchor="end">{r["iv"] * 100:.0f}'
                   f'<tspan style="font-weight:400"> {lo * 100:.0f}–{hi * 100:.0f}</tspan></text>')
    return (_svg(6 + len(have) * rh, out) + '<div class="legend">filled dot = today · open dot = a week ago · '
            'right: today, then the 1-year low–high</div>')


def cone(rows: Sequence[dict]) -> str:
    """Past year of 1-month realized vol per name (box 25th-75th, whisker low-high, tick median) and today's IV dot:
    orange above the 75th, blue below the 25th, black inside."""
    have = [r for r in rows if r.get("cone") and r.get("iv") is not None]
    if not have:
        return ""
    top = max(max(r["cone"]["hi"], r["iv"]) for r in have) * 100 * 1.05
    lw, rh, x1 = 46, 22, W - 6
    fx = (lambda v: lw + v / top * (x1 - lw))
    out = []
    for t in range(0, int(top) + 1, 20 if top > 60 else 10):
        out.append(f'<line x1="{fx(t):.1f}" x2="{fx(t):.1f}" y1="0" y2="{len(have) * rh + 2}" stroke="var(--rule)"/>'
                   f'<text x="{fx(t):.1f}" y="{len(have) * rh + 14}" text-anchor="middle">{t}</text>')
    for i, r in enumerate(have):
        y = 2 + i * rh
        c = {k: v * 100 for k, v in r["cone"].items()}
        iv = r["iv"] * 100
        col = "var(--o)" if iv > c["p75"] else "var(--b)" if iv < c["p25"] else "var(--ink)"
        out.append(f'<text class="k" x="0" y="{y + 13}">{esc(r["sym"])}</text>'
                   f'<line x1="{fx(c["lo"]):.1f}" x2="{fx(c["hi"]):.1f}" y1="{y + 9}" y2="{y + 9}" stroke="var(--mut)"/>'
                   f'<rect x="{fx(c["p25"]):.1f}" y="{y + 3}" width="{max(fx(c["p75"]) - fx(c["p25"]), 1.5):.1f}" '
                   f'height="12" fill="var(--rule)" stroke="var(--mut)" stroke-width=".6"/>'
                   f'<line x1="{fx(c["med"]):.1f}" x2="{fx(c["med"]):.1f}" y1="{y + 3}" y2="{y + 15}" '
                   f'stroke="var(--ink)" stroke-width="1.4"/>'
                   f'<circle cx="{fx(iv):.1f}" cy="{y + 9}" r="4.5" fill="{col}"/>')
    return (_svg(len(have) * rh + 18, out) + '<div class="legend">grey box = middle half of the past year of '
            '1-month realized vol · line = full range · dot = today\'s 1-month implied (orange above, blue below)</div>')
