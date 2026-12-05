"""Inline SVG charts for the auction page - created 2026-12-05. No scripts: Telegram's phone preview draws them as is.
Colours come from CSS variables in page.py (--b value, --o unfinished, --g options / long, --r short, --mut grid)."""

from __future__ import annotations

import html
from collections.abc import Sequence
from datetime import datetime, timedelta

esc = html.escape
KCOL = {"value": "var(--b)", "options": "var(--g)", "unfilled": "var(--o)", "reference": "var(--n)",
        "last": "var(--ink)"}


def _y(p: float, lo: float, hi: float, top: float, h: float) -> float:
    return top + (hi - p) / (hi - lo) * h if hi > lo else top + h / 2


def _hourly(bars: Sequence[dict]) -> list[dict]:
    """15-minute bars -> hourly candles (fewer marks on a phone)."""
    out: dict[datetime, dict] = {}
    for b in bars:
        k = b["ts"].replace(minute=0)
        x = out.get(k)
        if x is None:
            out[k] = {"ts": k, "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"],
                      "volume": b["volume"] or 0}
        else:
            x["high"], x["low"] = max(x["high"], b["high"]), min(x["low"], b["low"])
            x["close"], x["volume"] = b["close"], x["volume"] + (b["volume"] or 0)
    return [out[k] for k in sorted(out)]


def auction_chart(bars: Sequence[dict], rows: Sequence[dict], comp: dict | None, levels: Sequence[dict],
                  spec_row: float, w: int = 720, h: int = 430) -> str:
    """Hourly candles since the window start (dark band = cash session), each cash session's 70% value area as a
    box with its POC, level lines labelled on the left, and the composite volume profile on the right."""
    hb = _hourly(bars)
    if len(hb) < 2:
        return ""
    lab_w, prof_w, top, bot = 150, 90, 10, 24
    pw, ph = w - lab_w - prof_w - 8, h - top - bot
    lo = min(b["low"] for b in hb)
    hi = max(b["high"] for b in hb)
    pad = (hi - lo) * 0.04
    lo, hi = lo - pad, hi + pad
    n = len(hb)
    xs = {b["ts"]: lab_w + (i + 0.5) / n * pw for i, b in enumerate(hb)}
    cw = max(pw / n * 0.6, 1.0)
    out = [f'<svg class="c" viewBox="0 0 {w} {h}" role="img" aria-label="futures auction chart">']
    days = sorted({b["ts"].date() for b in hb})
    for d in days:
        cash = [b for b in hb if b["ts"].date() == d and 9 <= b["ts"].hour < 16]
        if cash:
            x0, x1 = xs[cash[0]["ts"]] - pw / n / 2, xs[cash[-1]["ts"]] + pw / n / 2
            out.append(f'<rect x="{x0:.1f}" y="{top}" width="{x1 - x0:.1f}" height="{ph}" fill="var(--band)"/>')
    for r in rows:
        t0 = datetime.fromisoformat(r["day"]).replace(hour=9)
        cash = [b for b in hb if t0 <= b["ts"] < t0 + timedelta(hours=7)]
        if not cash:
            continue
        x0, x1 = xs[cash[0]["ts"]] - pw / n / 2, xs[cash[-1]["ts"]] + pw / n / 2
        y0, y1 = _y(r["vah"], lo, hi, top, ph), _y(r["val"], lo, hi, top, ph)
        out.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{max(y1 - y0, 1):.1f}" '
                   f'fill="var(--bs)" stroke="var(--b)" stroke-width="1"/>')
        yp = _y(r["poc"], lo, hi, top, ph)
        out.append(f'<line x1="{x0:.1f}" x2="{x1:.1f}" y1="{yp:.1f}" y2="{yp:.1f}" stroke="var(--b)" stroke-width="2"/>')
    prio = {"unfilled": 0, "value": 1, "reference": 2, "options": 3}
    shown: list[float] = []
    for lv in sorted((x for x in levels if lo <= x["fut"] <= hi and x["kind"] != "last"),
                     key=lambda x: prio.get(x["kind"], 4)):
        y = _y(lv["fut"], lo, hi, top, ph)
        c = KCOL[lv["kind"]]
        out.append(f'<line x1="{lab_w}" x2="{lab_w + pw}" y1="{y:.1f}" y2="{y:.1f}" stroke="{c}" stroke-width="1" '
                   f'stroke-dasharray="{"2 3" if lv["kind"] == "options" else "6 3"}" opacity=".7"/>')
        if all(abs(y - z) >= 11 for z in shown):   # one label per 11 px: the ladder below has every level
            shown.append(y)
            out.append(f'<text x="{lab_w - 4}" y="{y + 4:.1f}" text-anchor="end" style="fill:{c}">'
                       f'{esc(lv["label"][:19])} {lv["fut"]:,.0f}</text>')
    for b in hb:
        x = xs[b["ts"]]
        col = "var(--g)" if b["close"] >= b["open"] else "var(--r)"
        yh, yl = _y(b["high"], lo, hi, top, ph), _y(b["low"], lo, hi, top, ph)
        yo, yc = _y(b["open"], lo, hi, top, ph), _y(b["close"], lo, hi, top, ph)
        out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{yh:.1f}" y2="{yl:.1f}" stroke="{col}" stroke-width="1"/>')
        out.append(f'<rect x="{x - cw / 2:.1f}" y="{min(yo, yc):.1f}" width="{cw:.1f}" '
                   f'height="{max(abs(yc - yo), 0.8):.1f}" fill="{col}"/>')
    last = hb[-1]["close"]
    yl = _y(last, lo, hi, top, ph)
    out.append(f'<circle cx="{xs[hb[-1]["ts"]]:.1f}" cy="{yl:.1f}" r="4" fill="var(--ink)"/>')
    if comp and comp.get("vol"):
        vol, base, row = comp["vol"], comp["base"], comp["row"]
        step = max(1, int(round(len(vol) / 90)))
        agg = [(base + i * row, sum(vol[i:i + step])) for i in range(0, len(vol), step)]
        mx = max(v for _, v in agg) or 1
        x0 = lab_w + pw + 6
        for p, v in agg:
            y0, y1 = _y(p + step * row, lo, hi, top, ph), _y(p, lo, hi, top, ph)
            inva = comp["val"] <= p <= comp["vah"]
            out.append(f'<rect x="{x0}" y="{y0:.1f}" width="{v / mx * (prof_w - 8):.1f}" height="{max(y1 - y0 - .3, .6):.1f}" '
                       f'fill="{"var(--b)" if inva else "var(--n)"}" opacity="{.85 if inva else .45}"/>')
        yp = _y(comp["poc"], lo, hi, top, ph)
        out.append(f'<line x1="{x0}" x2="{w}" y1="{yp:.1f}" y2="{yp:.1f}" stroke="var(--ink)" stroke-width="1.5"/>')
    for d in days[:: max(1, len(days) // 8)]:
        first = next(b for b in hb if b["ts"].date() == d)
        out.append(f'<text x="{xs[first["ts"]]:.1f}" y="{h - 6}" text-anchor="start">{d:%a} {d.day}</text>')
    out.append("</svg>")
    return "".join(out)


def gamma_chart(strikes: dict, spot: float, flips: dict, call_wall: float | None, put_wall: float | None,
                sigma: float | None, w: int = 360, h: int = 430, pct: float = 0.035) -> str:
    """Book-scope dealer gamma by strike ($bn per 1%): long to the right (blue), short to the left (red); flip zone
    shaded, close and +-1 sigma marked. Strikes grouped so a phone shows ~60 rows."""
    pts = sorted((float(k), v["net"]) for k, v in strikes.items() if abs(float(k) - spot) <= pct * spot)
    if len(pts) < 3:
        return ""
    lo, hi = pts[0][0], pts[-1][0]
    nb = 60
    width = max((hi - lo) / nb, 1e-9)
    bins: dict[int, float] = {}
    for k, v in pts:
        i = min(int((k - lo) / width), nb - 1)
        bins[i] = bins.get(i, 0.0) + v
    mx = max(abs(v) for v in bins.values()) or 1.0
    lab_w, top, bot = 52, 8, 26
    pw, ph = w - lab_w - 8, h - top - bot
    cx = lab_w + pw / 2
    out = [f'<svg class="c" viewBox="0 0 {w} {h}" role="img" aria-label="dealer gamma by strike">']
    fl = [v for v in flips.values() if v is not None]
    if fl:
        y0, y1 = _y(max(fl), lo, hi, top, ph), _y(min(fl), lo, hi, top, ph)
        out.append(f'<rect x="{lab_w}" y="{y0:.1f}" width="{pw}" height="{max(y1 - y0, 2):.1f}" fill="var(--gs)"/>')
    bh = ph / nb * 0.8
    for i, v in sorted(bins.items()):
        p = lo + (i + 0.5) * width
        y = _y(p, lo, hi, top, ph) - bh / 2
        ln = abs(v) / mx * (pw / 2 - 2)
        x = cx if v >= 0 else cx - ln
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(ln, .5):.1f}" height="{bh:.1f}" '
                   f'fill="{"var(--b)" if v >= 0 else "var(--r)"}"/>')
    out.append(f'<line x1="{cx}" x2="{cx}" y1="{top}" y2="{top + ph}" stroke="var(--mut)" stroke-width="1"/>')
    marks = [(spot, "close", "var(--ink)")]
    if sigma:
        marks += [(spot + sigma, "+1σ", "var(--mut)"), (spot - sigma, "−1σ", "var(--mut)")]
    if call_wall:
        marks.append((call_wall, "call wall", "var(--b)"))
    if put_wall:
        marks.append((put_wall, "put wall", "var(--r)"))
    shown: list[float] = []
    for p, lab, c in marks:
        if lo <= p <= hi:
            y = _y(p, lo, hi, top, ph)
            out.append(f'<line x1="{lab_w}" x2="{lab_w + pw}" y1="{y:.1f}" y2="{y:.1f}" stroke="{c}" '
                       f'stroke-dasharray="4 3"/>')
            ty = y - 2
            while any(abs(ty - z) < 11 for z in shown):
                ty -= 11
            shown.append(ty)
            out.append(f'<text x="{lab_w + pw}" y="{ty:.1f}" text-anchor="end" style="fill:{c}">{esc(lab)} {p:,.0f}</text>')
    for t in range(6):
        p = lo + t * (hi - lo) / 5
        out.append(f'<text x="{lab_w - 4}" y="{_y(p, lo, hi, top, ph) + 4:.1f}" text-anchor="end">{p:,.0f}</text>')
    out.append(f'<text x="{lab_w}" y="{h - 6}">◀ dealers short</text>'
               f'<text x="{lab_w + pw}" y="{h - 6}" text-anchor="end">dealers long ▶ (max {mx:.2f}$bn)</text></svg>')
    return "".join(out)


def term_chart(points: Sequence[tuple[str, float | None]], w: int = 360, h: int = 120) -> str:
    """The VIX curve (VIX1D -> VIX6M) as dots on a line."""
    pts = [(lab, v) for lab, v in points if v is not None]
    if len(pts) < 2:
        return ""
    lo, hi = min(v for _, v in pts) - 1, max(v for _, v in pts) + 1
    top, ph = 18, h - 40
    out = [f'<svg class="c" viewBox="0 0 {w} {h}" role="img" aria-label="vix curve">']
    xy = [(20 + i / (len(pts) - 1) * (w - 40), _y(v, lo, hi, top, ph)) for i, (_, v) in enumerate(pts)]
    out.append('<polyline points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in xy) +
               '" fill="none" stroke="var(--b)" stroke-width="2"/>')
    for (lab, v), (x, y) in zip(pts, xy):
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="var(--b)"/><text class="k" x="{x:.1f}" '
                   f'y="{y - 7:.1f}" text-anchor="middle">{v:.1f}</text><text x="{x:.1f}" y="{h - 4}" '
                   f'text-anchor="middle">{esc(lab)}</text>')
    out.append("</svg>")
    return "".join(out)


def ivx_chart(term: Sequence[dict], w: int = 360, h: int = 140) -> str:
    """ATM IV by expiry (bars) with the forward vol between neighbouring expiries (dots)."""
    t = [x for x in term if x.get("atm")]
    if len(t) < 2:
        return ""
    vals = [x["atm"] for x in t] + [x["fwd"] for x in t if x.get("fwd")]
    hi = max(vals) * 1.1
    top, ph = 14, h - 38
    bw = (w - 20) / len(t)
    out = [f'<svg class="c" viewBox="0 0 {w} {h}" role="img" aria-label="implied vol by expiry">']
    for i, x in enumerate(t):
        x0 = 10 + i * bw
        y = top + ph - x["atm"] / hi * ph
        out.append(f'<rect x="{x0 + bw * .15:.1f}" y="{y:.1f}" width="{bw * .7:.1f}" height="{top + ph - y:.1f}" '
                   f'fill="var(--b)" opacity=".75"/><text x="{x0 + bw / 2:.1f}" y="{h - 16}" text-anchor="middle">'
                   f'{x["dte"]}d</text>')
        if x.get("fwd"):
            yf = top + ph - x["fwd"] / hi * ph
            out.append(f'<circle cx="{x0 + bw / 2:.1f}" cy="{yf:.1f}" r="3.5" fill="var(--o)"/>')
    out.append(f'<text x="10" y="{h - 3}">bars = ATM vol · dots = forward vol between expiries (max {hi / 1.1:.1f})</text>')
    out.append("</svg>")
    return "".join(out)


def move_bar(move: float | None, scale: float, w: int = 90, h: int = 14) -> str:
    """A centred bar for one market's move today (blue up, red down), clipped at ``scale``."""
    if move is None:
        return ""
    ln = min(abs(move) / scale, 1.0) * (w / 2 - 1) if scale else 0
    x = w / 2 if move >= 0 else w / 2 - ln
    return (f'<svg class="c" viewBox="0 0 {w} {h}" style="width:{w}px;display:inline-block;vertical-align:middle">'
            f'<line x1="{w / 2}" x2="{w / 2}" y1="0" y2="{h}" stroke="var(--rule)"/>'
            f'<rect x="{x:.1f}" y="2" width="{max(ln, .8):.1f}" height="{h - 4}" '
            f'fill="{"var(--b)" if move >= 0 else "var(--r)"}"/></svg>')


def range_dot(pct: float | None, w: int = 50, h: int = 14) -> str:
    if pct is None:
        return ""
    x = 3 + pct / 100 * (w - 6)
    return (f'<svg class="c" viewBox="0 0 {w} {h}" style="width:{w}px;display:inline-block;vertical-align:middle">'
            f'<line x1="3" x2="{w - 3}" y1="{h / 2}" y2="{h / 2}" stroke="var(--rule)" stroke-width="2"/>'
            f'<circle cx="{x:.1f}" cy="{h / 2}" r="3.5" fill="var(--ink)"/></svg>')


def spark(vals: Sequence[float | None], w: int = 70, h: int = 18) -> str:
    pts = [(i, v) for i, v in enumerate(vals) if v is not None]
    if len(pts) < 2:
        return ""
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    rng = (hi - lo) or 1.0
    n = len(vals) - 1 or 1
    p = " ".join(f"{i / n * (w - 4) + 2:.1f},{h - 2 - (v - lo) / rng * (h - 4):.1f}" for i, v in pts)
    return (f'<svg class="c" viewBox="0 0 {w} {h}" style="width:{w}px;display:inline-block;vertical-align:middle">'
            f'<polyline points="{p}" fill="none" stroke="var(--mut)" stroke-width="1.4"/></svg>')
