"""Vol board (spot / skew30 / fixed-strike vol, realized skew, CM term) in the standard look (2026-12-04).

Data = scripts/vol_board_report.collect (CVForge chain + history, banked skew30). Three charts drawn here in the
kit's colours; every number is in the HTML. Descriptor / research only (rule 4).
"""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs

W = rs.W


def _svg(h: int, body: list[str]) -> str:
    return f'<svg class="c" viewBox="0 0 {W} {h}" role="img">{"".join(body)}</svg>'


def _fixed_strike(d: dict[str, Any]) -> str:
    dates, fs = d["dates"], d["fs_iv"]
    n = len(dates)
    if n < 3:
        return '<p class="cap">Not enough contract history.</p>'
    bars = [v - fs[0] for v in fs]
    spot = [v for v in d["spot_cum"]]
    vals = bars + [v for v in spot if v is not None]
    lo, hi = min(vals + [0.0]), max(vals + [0.0])
    pad = max(0.3, (hi - lo) * 0.1)
    lo, hi = lo - pad, hi + pad
    sk = [v for v in d["skew30"] if v is not None]
    slo, shi = (min(sk), max(sk)) if sk else (0.0, 1.0)
    shi = shi if shi > slo else slo + 1
    h, pl, pr, pt, pb = 170, 34, 34, 6, 16
    x = lambda i: pl + i / max(n - 1, 1) * (W - pl - pr)  # noqa: E731
    y = lambda v: pt + (hi - v) / (hi - lo) * (h - pt - pb)  # noqa: E731
    yr = lambda v: pt + (v - slo) / (shi - slo) * (h - pt - pb)  # noqa: E731 - inverted: skew up = line down
    bw = max(2.0, (W - pl - pr) / n * 0.6)
    o = []
    for t in (lo + pad, (lo + hi) / 2, hi - pad):
        o.append(f'<line x1="{pl}" x2="{W - pr}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="var(--rule)"/>'
                 f'<text x="{pl - 4}" y="{y(t) + 4:.1f}" text-anchor="end">{t:+.1f}</text>')
    o.append(f'<line x1="{pl}" x2="{W - pr}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="var(--mut)"/>')
    for i, b in enumerate(bars):
        o.append(f'<rect x="{x(i) - bw / 2:.1f}" y="{min(y(b), y(0)):.1f}" width="{bw:.1f}" '
                 f'height="{max(abs(y(b) - y(0)), 0.8):.1f}" fill="var(--{"g" if b >= 0 else "r"})" opacity=".8"/>')
    pts = [f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(spot) if v is not None]
    if len(pts) > 1:
        o.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="var(--ink)" stroke-width="2"/>')
    spts = [f"{x(i):.1f},{yr(v):.1f}" for i, v in enumerate(d["skew30"]) if v is not None]
    if len(spts) > 1:
        o.append(f'<polyline points="{" ".join(spts)}" fill="none" stroke="var(--p)" stroke-width="2"/>')
        for t in (slo, shi):
            o.append(f'<text x="{W - pr + 3}" y="{yr(t) + 4:.1f}" style="fill:var(--p)">{t:.2f}</text>')
    for i in sorted({0, n // 2, n - 1}):
        o.append(f'<text x="{x(i):.1f}" y="{h - 3}" text-anchor="middle">{dates[i][5:].replace("-", "/")}</text>')
    leg = ('<div class="legend"><i style="background:var(--g)"></i>fixed-strike vol change (pts)'
           '<i style="background:var(--ink)"></i>spot % <i style="background:var(--p)"></i>skew30 (right, inverted)'
           '</div>')
    return _svg(h, o) + leg


def _scatter(d: dict[str, Any]) -> str:
    smile, pts = d["smile"], d["hist_pts"]
    xs = [p[0] for p in smile] + [p[0] for p in pts]
    ys = [p[1] for p in smile] + [p[1] for p in pts]
    if len(xs) < 4:
        return '<p class="cap">Not enough history for the scatter.</p>'
    xlo, xhi, ylo, yhi = min(xs), max(xs), min(ys), max(ys)
    xpad, ypad = (xhi - xlo) * 0.05 or 1, (yhi - ylo) * 0.1 or 1
    xlo, xhi, ylo, yhi = xlo - xpad, xhi + xpad, ylo - ypad, yhi + ypad
    h, pl, pr, pt, pb = 170, 30, 6, 6, 16
    fx = lambda v: pl + (v - xlo) / (xhi - xlo) * (W - pl - pr)  # noqa: E731
    fy = lambda v: pt + (yhi - v) / (yhi - ylo) * (h - pt - pb)  # noqa: E731
    o = []
    for t in (ylo + ypad, (ylo + yhi) / 2, yhi - ypad):
        o.append(f'<line x1="{pl}" x2="{W - pr}" y1="{fy(t):.1f}" y2="{fy(t):.1f}" stroke="var(--rule)"/>'
                 f'<text x="{pl - 4}" y="{fy(t) + 4:.1f}" text-anchor="end">{t:.0f}</text>')
    cols = ["var(--r)", "var(--a)", "var(--n)"]
    for a, b, k in pts:
        o.append(f'<circle cx="{fx(a):.1f}" cy="{fy(b):.1f}" r="2.4" fill="{cols[min(k, 2)]}" opacity=".85"/>')
    if len(smile) > 1:
        o.append('<polyline points="' + " ".join(f"{fx(a):.1f},{fy(b):.1f}" for a, b in sorted(smile))
                 + '" fill="none" stroke="var(--g)" stroke-width="2"/>')
    rsk = d.get("realized")
    if rsk is not None and pts:
        hx = [p[0] for p in pts]
        mx = sum(hx) / len(hx)
        my = sum(p[1] for p in pts) / len(pts)
        f = lambda v: my + rsk * ((v - mx) / mx * 100.0)  # noqa: E731
        o.append(f'<line x1="{fx(min(hx)):.1f}" y1="{fy(f(min(hx))):.1f}" x2="{fx(max(hx)):.1f}" '
                 f'y2="{fy(f(max(hx))):.1f}" stroke="var(--r)" stroke-width="1.6" stroke-dasharray="5 4"/>')
    for t in (xlo + xpad, (xlo + xhi) / 2, xhi - xpad):
        o.append(f'<text x="{fx(t):.1f}" y="{h - 3}" text-anchor="middle">{t:,.0f}</text>')
    leg = ('<div class="legend"><i style="background:var(--g)"></i>smile today<i style="background:var(--r)"></i>'
           'spot vs IV30, last month<i style="background:var(--a)"></i>2 months<i style="background:var(--n)"></i>'
           '3 months · dashed = realized fit</div>')
    return _svg(h, o) + leg


def _term(d: dict[str, Any]) -> str:
    qs, cur = d["qs"], d["cur"]
    have = [t for t in d["tenors"] if qs.get(t) or cur.get(t) is not None]
    if not have:
        return '<p class="cap">No data.</p>'
    vals = [q[k] for t in have if (q := qs.get(t)) for k in ("lo", "hi")] + \
           [cur[t] * 100 for t in have if cur.get(t) is not None]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.12 or 1
    lo, hi = lo - pad, hi + pad
    h, pl, pt, pb = 160, 30, 12, 26
    slot = (W - pl) / len(have)
    fy = lambda v: pt + (hi - v) / (hi - lo) * (h - pt - pb)  # noqa: E731
    o = []
    for t in (lo + pad, (lo + hi) / 2, hi - pad):
        o.append(f'<line x1="{pl}" x2="{W}" y1="{fy(t):.1f}" y2="{fy(t):.1f}" stroke="var(--rule)"/>'
                 f'<text x="{pl - 4}" y="{fy(t) + 4:.1f}" text-anchor="end">{t:.0f}</text>')
    live = []
    for i, t in enumerate(have):
        cx, bw = pl + slot * (i + 0.5), min(34, slot * 0.5)
        q = qs.get(t)
        if q:
            o.append(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{fy(q["hi"]):.1f}" y2="{fy(q["lo"]):.1f}" '
                     f'stroke="var(--p)"/><rect x="{cx - bw / 2:.1f}" y="{fy(q["q3"]):.1f}" width="{bw:.1f}" '
                     f'height="{max(fy(q["q1"]) - fy(q["q3"]), 1):.1f}" fill="var(--p)" opacity=".22" '
                     f'stroke="var(--p)"/><line x1="{cx - bw / 2:.1f}" x2="{cx + bw / 2:.1f}" y1="{fy(q["med"]):.1f}" '
                     f'y2="{fy(q["med"]):.1f}" stroke="var(--p)" stroke-width="1.6"/>')
        if cur.get(t) is not None:
            live.append((cx, cur[t] * 100))
        o.append(f'<text class="k" x="{cx:.1f}" y="{h - 13}" text-anchor="middle">IV{t}</text>'
                 f'<text x="{cx:.1f}" y="{h - 2}" text-anchor="middle">{("n=" + str(q["n"])) if q else "no range"}</text>')
    if len(live) > 1:
        o.append('<polyline points="' + " ".join(f"{a:.1f},{fy(b):.1f}" for a, b in live)
                 + '" fill="none" stroke="var(--b)" stroke-width="2"/>')
    for a, b in live:
        o.append(f'<circle cx="{a:.1f}" cy="{fy(b):.1f}" r="3.2" fill="var(--b)"/>'
                 f'<text class="k" x="{a:.1f}" y="{fy(b) - 6:.1f}" text-anchor="middle">{b:.1f}</text>')
    return _svg(h, o) + ('<div class="legend"><i style="background:var(--b)"></i>today<i style="background:var(--p)">'
                         '</i>trailing range (min / Q1 / median / Q3 / max)</div>')


def render(d: dict[str, Any]) -> str:
    sym = d["symbol"]
    lam_ok = d.get("lam") is not None and d.get("realized_r2") is not None and d["realized_r2"] >= d.get("min_r2", 0.15)
    fs = d["fs_iv"]
    tiles = [(f"{d['spot']:,.2f}", sym),
             (f"{fs[-1]:.1f}" if fs else "–", f"fixed-strike IV · {fs[-1] - fs[0]:+.1f} in window" if fs
              else "fixed-strike IV"),
             (rs.num(d.get("implied"), 3, True), "implied skew % per 1%"),
             (rs.num(d.get("lam"), 2) if lam_ok else "n/a", "lambda (realized ÷ implied)")]
    hero = rs.hero(f"{sym} vol board · {d['ref']} · focus {d['exp']} {d['strike']:g}", d["headline"].capitalize(),
                   tiles)
    kv = rs.kv([("Implied skew", f"<b>{rs.num(d.get('implied'), 3, True)}</b> % IV per 1% (fit R² "
                                 f"{rs.num(d.get('implied_r2'), 2)})"),
                ("Realized skew", f"<b>{rs.num(d.get('realized'), 3, True)}</b> % per 1% (fit R² "
                                  f"{rs.num(d.get('realized_r2'), 2)})"),
                ("Lambda", f"<b>{rs.num(d.get('lam'), 2) if lam_ok else 'n/a'}</b>"
                           + ("" if lam_ok else " (fit too weak to read)"))])
    secs = [rs.section("Read", "", f'<div class="card">{rs.esc(d.get("narrative") or "")}</div>'),
            rs.section(f"Fixed-strike vol · {d['exp']} {d['strike']:g}",
                       "One contract re-marked day by day, vs spot and 30d skew.", _fixed_strike(d)),
            rs.section("Realized vs implied skew", "How hard ATM vol re-marks as spot moves vs what the smile implies.",
                       kv + _scatter(d)),
            rs.section("Term structure vs its range", "Constant-maturity IV today vs the trailing year.", _term(d))]
    foot = (f"IV solved against the put-call-parity forward. History {d.get('span')} from CVForge contract closes; "
            "a horizon not bracketed that day is left out. Descriptor, not a signal.")
    return rs.page(f"{sym} vol board {d['ref']}", hero, secs, foot)
