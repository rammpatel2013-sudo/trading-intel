"""'Where the value went' section of the auction page - created 2026-12-11. Inline SVG, no scripts (reads in Telegram's
phone preview). Input = structure.build(...). Phone: one column, no sideways scroll at 390 px.
"""

from __future__ import annotations

import html
from collections.abc import Sequence

esc = html.escape
CSS = """
.vt{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:6px 0}
@media(min-width:700px){.vt{grid-template-columns:repeat(5,minmax(0,1fr))}}
.vt div{border:1px solid var(--rule);border-left:4px solid var(--n);border-radius:8px;padding:6px 8px}
.vt div.hot{border-left-color:var(--r)}.vt div.cool{border-left-color:var(--b)}
.vt i{font-style:normal;font-size:10px;font-weight:800;letter-spacing:.06em;color:var(--mut);display:block}
.vt b{font-size:17px;display:block}.vt span{font-size:11px;color:var(--mut)}
.vgrid{display:grid;grid-template-columns:minmax(0,1fr);gap:8px}@media(min-width:900px){.vgrid{grid-template-columns:2fr 1fr}}
.tff{display:grid;grid-template-columns:repeat(13,minmax(0,1fr));gap:2px;margin:4px 0}
.tff div{height:26px;border-radius:3px;font-size:9px;text-align:center;line-height:26px;color:#fff;overflow:hidden}
.tl{border-top:1px solid var(--rule);padding:5px 0;font-size:13px}.tl em{display:block;font-style:normal;color:var(--mut);font-size:12px}
.nw{display:none}@media(max-width:700px){.nw{display:block}.wd{display:none}}
.su{display:grid;grid-template-columns:70px minmax(0,1fr);gap:1px 8px;font-size:12.5px}.su .L{font-weight:800}
"""


def _f(x: float | None, d: int = 2) -> str:
    if x is None:
        return "–"
    return f"{x:,.{d}f}".rstrip("0").rstrip(".") if d else f"{x:,.0f}"


def _sg(x: float | None, d: int = 1) -> str:
    return "–" if x is None else f"{x:+.{d}f}"


def tiles(s: dict) -> str:
    sw = s.get("swing") or {}
    o = (s.get("options") or {}).get("expiries") or []
    front = o[0] if o else {}
    t = [("Value moved", f"POC {_f(s['poc_prev'])} → {_f(s['poc'])}",
          f"{_sg(s['poc_move'], 0)} pts, #{s['poc_rank']} largest of {len(s['moves'])}", "hot" if s["poc_rank"] and s["poc_rank"] <= 5 else ""),
         ("Value width", f"{_f(s['width'], 0)} pts", f"median {_f(s['width_med'], 0)} since {s['comp']['from'][5:]}",
          "hot" if s["width_med"] and s["width"] > 2 * s["width_med"] else ""),
         ("Zone filled", f"{s['filled']}%" if s.get("filled") is not None else "–",
          f"of {s['comp']['sessions']} sessions' volume in the day's value, in one session", "hot" if (s.get("filled") or 0) >= 50 else ""),
         (f"{sw.get('dir', 'move').title()} given back", f"{sw['given_back']}%" if sw else "–",
          f"{_f(sw.get('from'))} ({sw.get('from_day', '')[5:]}) → {_f(sw.get('to'))} ({sw.get('to_day', '')[5:]})" if sw else "", ""),
         ("Vol at the new POC", f"{_f(front.get('iv_am'))} → {_f(front.get('iv_close'))}" if front else "–",
          f"{front.get('expiry', '')[5:]} at {_f(front.get('strike'), 0)}, morning → close" if front else "no SPX chain", "cool")]
    return '<div class="vt">' + "".join(f'<div class="{c}"><i>{esc(a.upper())}</i><b>{esc(b)}</b><span>{esc(x)}</span></div>'
                                        for a, b, x, c in t) + "</div>"


def value_chart(s: dict, w: int = 640, h: int = 300) -> str:
    rows = s["chart_rows"]
    c = s["comp"]
    lv = [s.get("node_lo"), s.get("node_hi"), s.get("thinnest"), c["val"], s.get("last")]
    prices = [r["high"] for r in rows] + [r["low"] for r in rows] + [x for x in lv if x]
    lo, hi = min(prices), max(prices)
    pad = (hi - lo) * 0.04 or 1
    lo, hi = lo - pad, hi + pad
    L, R, T, B = 44, 8, 8, 22
    pw, ph = w - L - R, h - T - B

    def y(p: float) -> float:
        return T + ph * (hi - p) / (hi - lo)

    n = len(rows)
    step = pw / max(n, 1)
    g = [f'<svg class="c" viewBox="0 0 {w} {h}" role="img" aria-label="Daily value on the window structure">']
    yv, yh = y(min(c["vah"], hi)), y(max(c["val"], lo))
    if yh > yv:
        g.append(f'<rect x="{L}" y="{yv:.1f}" width="{pw}" height="{yh - yv:.1f}" fill="var(--bs)"/>')
    for k in range(5):
        p = lo + (hi - lo) * k / 4
        g.append(f'<text x="2" y="{y(p) + 3:.1f}">{p:,.0f}</text>')
    lines = [(s.get("node_hi"), "volume node", "var(--b)", "4 3"), (s.get("node_lo"), "volume node", "var(--b)", "4 3"),
             (s.get("thinnest"), "thinnest", "var(--r)", "1 3"), (c["val"], "window value low", "var(--b)", ""),
             (s.get("last"), "last", "var(--o)", "")]
    for p, lab, col, dash in lines:
        if p is None or not lo <= p <= hi:
            continue
        g.append(f'<line x1="{L}" x2="{w - R}" y1="{y(p):.1f}" y2="{y(p):.1f}" stroke="{col}" stroke-width="1"'
                 + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")
        g.append(f'<text x="{L + 3}" y="{y(p) - 2:.1f}">{esc(lab)} {p:,.0f}</text>')
    for i, r in enumerate(rows):
        x = L + step * (i + 0.5)
        last = i == n - 1
        col = "var(--r)" if last else "var(--n)"
        g.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{y(r["high"]):.1f}" y2="{y(r["low"]):.1f}" stroke="{col}" stroke-width="1" opacity=".5"/>')
        bw = max(step * 0.45, 3)
        g.append(f'<rect x="{x - bw / 2:.1f}" y="{y(r["vah"]):.1f}" width="{bw:.1f}" height="{max(y(r["val"]) - y(r["vah"]), 1):.1f}" '
                 f'fill="{col}" opacity="{0.9 if last else 0.55}" rx="2"/>')
        g.append(f'<line x1="{x - bw / 2:.1f}" x2="{x + bw / 2:.1f}" y1="{y(r["poc"]):.1f}" y2="{y(r["poc"]):.1f}" stroke="var(--card)" stroke-width="2"/>')
        g.append(f'<circle cx="{x:.1f}" cy="{y(r["close"]):.1f}" r="2.2" fill="var(--ink)"/>')
        if i % max(1, n // 5) == 0 or last:
            g.append(f'<text x="{x - 12:.1f}" y="{h - 6}">{r["day"][5:]}</text>')
    g.append("</svg>")
    return "".join(g)


def profile_chart(s: dict, w: int = 300, h: int = 300) -> str:
    p = s["profile"]
    comp, day, base, row = p["comp"], p["day"], p["base"], p["row"]
    if not comp:
        return ""
    rows = s["chart_rows"]
    lo = min([r["low"] for r in rows] + [x for x in (s.get("node_lo"), s.get("last")) if x])
    hi = max([r["high"] for r in rows] + [x for x in (s.get("node_hi"),) if x])
    pad = (hi - lo) * 0.04 or 1
    lo, hi = lo - pad, hi + pad
    T, B, L, R = 8, 22, 4, 4
    ph, pw = h - T - B, w - L - R

    def y(px: float) -> float:
        return T + ph * (hi - px) / (hi - lo)

    agg = max(1, int(round((hi - lo) / row / 90)))       # ~90 bars tall

    def bins(vals: Sequence[float], b0: float) -> list[tuple[float, float]]:
        out: dict[int, float] = {}
        for i, v in enumerate(vals):
            px = b0 + (i + 0.5) * row
            if lo <= px <= hi:
                out[int((px - lo) // (row * agg))] = out.get(int((px - lo) // (row * agg)), 0.0) + v
        return [(lo + (k + 0.5) * row * agg, v) for k, v in sorted(out.items())]

    cb, db = bins(comp, base), bins(day, p["day_base"] or base)
    vmax = max([v for _, v in cb] + [v for _, v in db] + [1])
    bh = max(ph * row * agg / (hi - lo) - 0.6, 0.8)
    g = [f'<svg class="c" viewBox="0 0 {w} {h}" role="img" aria-label="Window volume vs the day alone">']
    for px, v in cb:
        g.append(f'<rect x="{L}" y="{y(px) - bh / 2:.1f}" width="{pw * v / vmax:.1f}" height="{bh:.1f}" fill="var(--n)" opacity=".35"/>')
    for px, v in db:
        g.append(f'<rect x="{L}" y="{y(px) - bh / 2:.1f}" width="{pw * v / vmax:.1f}" height="{bh:.1f}" fill="var(--r)" opacity=".85"/>')
    c = s["comp"]
    used: list[float] = []
    marks = ((c["poc"], "window POC"), (c["val"], "window VAL"), (s["chart_rows"][-1]["vah"], "day VAH"),
             (s["poc"], "day POC"), (s["chart_rows"][-1]["val"], "day VAL"), (s.get("last"), "last"))
    for px, lab in sorted((m for m in marks if m[0] is not None and lo <= m[0] <= hi), key=lambda m: -m[0]):
        g.append(f'<line x1="{L}" x2="{w - R}" y1="{y(px):.1f}" y2="{y(px):.1f}" stroke="var(--mut)" stroke-width=".6" stroke-dasharray="2 3"/>')
        ty = y(px) - 2
        if used and ty - used[-1] < 11:
            ty = used[-1] + 11
        used.append(ty)
        g.append(f'<text x="{w - R - 2}" y="{ty:.1f}" text-anchor="end">{esc(lab)} {px:,.0f}</text>')
    g.append(f'<text x="{L}" y="{h - 6}">grey: {c["sessions"]} sessions · red: the day</text></svg>')
    return "".join(g)


def moves_chart(s: dict, w: int = 1000, h: int = 170) -> str:
    mv = s["moves"]
    if not mv:
        return ""
    m = max(abs(x["move"]) for x in mv) or 1
    L, R, T, B = 34, 6, 12, 18
    pw, ph = w - L - R, h - T - B
    zero = T + ph / 2
    step = pw / len(mv)
    top = sorted(range(len(mv)), key=lambda i: -abs(mv[i]["move"]))[:3]
    g = [f'<svg class="c" viewBox="0 0 {w} {h}" role="img" aria-label="Daily POC move">',
         f'<line x1="{L}" x2="{w - R}" y1="{zero:.1f}" y2="{zero:.1f}" stroke="var(--rule)"/>',
         f'<text x="2" y="{T + 4}">+{m:,.0f}</text><text x="2" y="{T + ph}">−{m:,.0f}</text>']
    for i, x in enumerate(mv):
        v = x["move"]
        bh = ph / 2 * abs(v) / m
        last = i == len(mv) - 1
        g.append(f'<rect x="{L + step * i + 1:.1f}" y="{(zero - bh) if v > 0 else zero:.1f}" width="{max(step - 2, 1):.1f}" '
                 f'height="{max(bh, 0.6):.1f}" fill="{"var(--r)" if last else "var(--n)"}" opacity="{1 if last else .6}"/>')
        if i in top or last:
            yy = zero - bh - 2 if v > 0 else zero + bh + 9
            xx, anc = (w - R, ' text-anchor="end"') if last else (L + step * i, "")
            g.append(f'<text x="{xx:.1f}" y="{yy:.1f}"{anc}>{v:+,.0f}</text>')
        if i % 8 == 0:
            g.append(f'<text x="{L + step * i:.1f}" y="{h - 4}">{x["day"][5:]}</text>')
    g.append("</svg>")
    return "".join(g)


def tff_strip(fac: Sequence[dict]) -> str:
    cells = []
    for f in fac:
        x = f.get("x")
        col = "var(--n)" if x is None else "var(--r)" if x >= 1.5 else "var(--o)" if x >= 1.15 else "var(--b)" if x < 0.7 else "var(--g)"
        cells.append(f'<div style="background:{col}" title="{f["t"]}: {f["vol"]:,} ({_f(x)}x normal)">{f["t"][:5]}</div>')
    return '<div class="tff">' + "".join(cells) + "</div>"


def options_block(o: dict | None, flags: Sequence[str]) -> str:
    if not o and not flags:
        return ""
    out = []
    for e in (o or {}).get("expiries") or []:
        out.append(f'<div class="tl"><b>{e["expiry"][5:]}</b> at {_f(e["strike"], 0)}: {_f(e["iv_week_from"])} last week → '
                   f'{_f(e["iv_am"])} morning → {_f(e["iv_close"])} close. Week {_sg(e["week_lo"])} to {_sg(e["week_hi"])} '
                   f'and the day {_sg(e["day_lo"])} to {_sg(e["day_hi"])} vol pts across ±3%. ATM {_f(e["atm_am"])} → '
                   f'{_f(e["atm_close"])}; 25Δ risk reversal {_f(e["rr_close"])}, butterfly {_f(e["fly_close"])}.</div>')
    if o and o.get("rr_note"):
        out.append(f'<div class="tl">Front 25Δ risk reversal {_f(o["rr_prev"])} → {_f(o["rr_hist"][-1]["rr"])}: '
                   f'{esc(o["rr_note"])} (butterfly {_f(o["rr_hist"][-1]["fly"])}: '
                   + ("the change is in the near puts / at the money, not the wings" if abs(o["rr_hist"][-1]["fly"]) < 0.5 else "wings repriced too") + ").</div>")
    out += [f'<div class="tl">{esc(f)}</div>' for f in flags]
    return "".join(out)


def section(s: dict | None, sym: str) -> str:
    if not s:
        return ""
    c = s["comp"]
    head = (f"Where the value went: the day built value {esc(s['where'])}"
            + (f", between the volume nodes {_f(s['node_lo'], 0)} and {_f(s['node_hi'], 0)} (thinnest {_f(s['thinnest'], 0)})"
               if s.get("node_lo") and s.get("node_hi") else ""))
    tl = "".join(f'<div class="tl"><b>{esc(t["name"])}</b> {esc(t["text"])}<em>TTWD rule: {esc(t["rule"])}</em></div>'
                 for t in s["tells"]) or '<div class="tl">No tail, two-day value turn or POC run today.</div>'
    su = "".join(f'<span class="num{" L" if x.get("last") else ""}">{_f(x["price"])}</span><span>{esc(x["label"])}</span>'
                 for x in s["sets_up"])
    return (f'<section id="value-{sym.lower()}"><h2>Where the value went</h2><p class="head" style="font-size:16px">{head}.</p>'
            + tiles(s)
            + f'<div class="vgrid"><div><div class="sub">Daily value since {s["chart_rows"][0]["day"][5:]} on the '
            f'{c["sessions"]}-session structure (bar = value area, white tick = POC, dot = close, blue band = window value '
            f'{_f(c["val"], 0)}–{_f(c["vah"], 0)}, POC {_f(c["poc"], 0)})</div><div class="wd">{value_chart(s)}</div>'
            f'<div class="nw">{value_chart(s, 380, 300)}</div></div>'
            f'<div><div class="sub">{c["sessions"]} sessions of volume vs the day alone</div>{profile_chart(s)}</div></div>'
            f'<div class="sub">Daily POC move, points</div><div class="wd">{moves_chart(s)}</div>'
            f'<div class="nw">{moves_chart(s, 380, 150)}</div>'
            f'<div class="sub">Trade facilitation: each half hour vs its normal (blue quiet · green normal · orange busy · red 1.5x+)</div>'
            f'{tff_strip(s["facilitation"])}'
            f'<div class="sub">What it sets up (ES prices)</div><div class="su">{su}</div>'
            f'<div class="sub">Auction tells (TailThatWagsDog / Don Jones rules, not tested on our data)</div>{tl}'
            + (f'<div class="sub">What options did with it (SPX)</div>{options_block(s.get("options"), s.get("vol_flags") or [])}'
               if s.get("options") or s.get("vol_flags") else "")
            + f'<p class="cap">Cash sessions 09:30–16:00 from 15-minute bars; window {c["from"]} to {c["to"]}; nodes = peaks of '
            f'a lightly smoothed profile; "zone filled" = the day\'s volume inside its value area ÷ the window\'s volume at '
            f'the same prices. Options = SPX chain snapshots 08:35 and after the close (OTM side per strike). Descriptors, '
            f'not signals.</p></section>')
