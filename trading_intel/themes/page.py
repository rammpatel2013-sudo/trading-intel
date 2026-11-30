"""Theme basket page (created 2026-11-28, build-queue 0n) -> scripts/cvxmap/data/themes.html
(http://192.168.1.211:8899/themes.html). Rotation map (inline SVG, RRG quadrants) + one card per basket.
Phone first, no script. Renders the dict from trading_intel.themes.board.board()."""

from __future__ import annotations

import html

GREEN, RED, GREY, BLUE, ORANGE = "#2e9e4f", "#d64541", "#8a8f98", "#3b6fd8", "#e08a1e"
QCOL = {"leading": GREEN, "weakening": ORANGE, "lagging": RED, "improving": BLUE}


def _pct(x: float | None, sign: bool = True) -> str:
    return "-" if x is None else (f"{x:+.1f}%" if sign else f"{x:.0f}%")


def _usd(x: float | None) -> str:
    if x is None:
        return "-"
    a = abs(x)
    s = f"{a / 1e9:.2f}B" if a >= 1e9 else f"{a / 1e6:.1f}M" if a >= 1e6 else f"{a / 1e3:.0f}K"
    return ("-" if x < 0 else "+") + "$" + s


def _pts(x: float | None) -> str:
    return "-" if x is None else f"{x:+.1f}"


def _col(x: float | None) -> str:
    return GREY if x is None else GREEN if x > 0 else RED if x < 0 else GREY


def rrg_svg(rows: list[dict], w: int = 620, h: int = 360, pad: int = 40) -> str:
    pts = [r for r in rows if r.get("vs20") is not None and r.get("rs_mom") is not None]
    if not pts:
        return "<p class='muted'>Not enough history for the rotation map yet.</p>"
    mx = max(1.0, max(abs(r["vs20"]) for r in pts)) * 1.15
    my = max(0.5, max(abs(r["rs_mom"]) for r in pts)) * 1.15

    def X(v: float) -> float:
        return pad + (v + mx) / (2 * mx) * (w - 2 * pad)

    def Y(v: float) -> float:
        return h - pad - (v + my) / (2 * my) * (h - 2 * pad)

    cx, cy = X(0), Y(0)
    q = [("improving", pad, pad), ("leading", cx, pad), ("lagging", pad, cy), ("weakening", cx, cy)]
    parts = [f"<svg viewBox='0 0 {w} {h}' width='100%' role='img' aria-label='theme rotation map'>"]
    for name, x0, y0 in q:
        parts.append(f"<rect x='{x0:.0f}' y='{y0:.0f}' width='{(cx - pad) if x0 == pad else (w - pad - cx):.0f}' "
                     f"height='{(cy - pad) if y0 == pad else (h - pad - cy):.0f}' fill='{QCOL[name]}' "
                     f"fill-opacity='0.07'/>")
        parts.append(f"<text x='{x0 + 6:.0f}' y='{y0 + 16:.0f}' font-size='12' fill='{QCOL[name]}'>{name}</text>")
    parts.append(f"<line x1='{pad}' y1='{cy:.0f}' x2='{w - pad}' y2='{cy:.0f}' stroke='{GREY}'/>")
    parts.append(f"<line x1='{cx:.0f}' y1='{pad}' x2='{cx:.0f}' y2='{h - pad}' stroke='{GREY}'/>")
    parts.append(f"<text x='{w / 2:.0f}' y='{h - 8}' font-size='12' fill='{GREY}' text-anchor='middle'>"
                 f"20-day return vs SPY (pts) →</text>")
    parts.append(f"<text x='12' y='{h / 2:.0f}' font-size='12' fill='{GREY}' transform='rotate(-90 12 {h / 2:.0f})' "
                 f"text-anchor='middle'>change over 5 days →</text>")
    placed: list[tuple[float, float]] = []   # label boxes already drawn (x, y) - nudge down to avoid overlap
    for r in sorted(pts, key=lambda r: Y(r["rs_mom"])):
        x, y = X(r["vs20"]), Y(r["rs_mom"])
        c = QCOL.get(r.get("quadrant") or "", GREY)
        ly = y + 4
        while any(abs(ly - py) < 15 and abs(x - px) < 110 for px, py in placed):
            ly += 15
        placed.append((x, ly))
        parts.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='6' fill='{c}'/>")
        if abs(ly - (y + 4)) > 1:
            parts.append(f"<line x1='{x:.1f}' y1='{y:.1f}' x2='{x + 8:.1f}' y2='{ly - 4:.1f}' stroke='{GREY}' "
                         f"stroke-width='0.8'/>")
        parts.append(f"<text x='{x + 8:.1f}' y='{ly:.1f}' font-size='13'>{html.escape(r['basket'])}</text>")
    parts.append("</svg>")
    return "".join(parts)


def card(r: dict) -> str:
    if not r.get("n"):
        return (f"<div class='card'><b>{html.escape(r['basket'])}</b> <span class='muted'>no bars yet for "
                f"{html.escape(', '.join(r['no_bars']))}</span></div>")
    q = r.get("quadrant") or "-"
    best = r.get("best") or {}
    worst = r.get("worst") or {}
    nb = f"<div class='muted'>no bars yet: {html.escape(', '.join(r['no_bars']))}</div>" if r["no_bars"] else ""
    return (
        f"<div class='card'><div class='top'><b>{html.escape(r['basket'])}</b>"
        f"<span class='tag' style='background:{QCOL.get(q, GREY)}'>{q}</span></div>"
        f"<div class='grid'>"
        f"<div>Today <b style='color:{_col(r.get('ret1'))}'>{_pct(r.get('ret1'))}</b> "
        f"<span class='muted'>vs SPY {_pct(r.get('vs1'))}</span></div>"
        f"<div>5 days <b style='color:{_col(r.get('ret5'))}'>{_pct(r.get('ret5'))}</b> "
        f"<span class='muted'>vs SPY {_pct(r.get('vs5'))}</span></div>"
        f"<div>20 days <b style='color:{_col(r.get('ret20'))}'>{_pct(r.get('ret20'))}</b> "
        f"<span class='muted'>vs SPY {_pct(r.get('vs20'))}</span></div>"
        f"<div>Above 20d / 50d avg <b>{_pct(r.get('above20'), False)}</b> / <b>{_pct(r.get('above50'), False)}</b></div>"
        f"<div>Option $ delta today <b style='color:{_col(r.get('net_delta_1d'))}'>{_usd(r.get('net_delta_1d'))}</b>"
        f" · 5d <b style='color:{_col(r.get('net_delta_5d'))}'>{_usd(r.get('net_delta_5d'))}</b></div>"
        f"<div>Calls share of premium <b>{_pct(r.get('call_share'), False)}</b> · IV30 5d "
        f"<b>{_pts(r.get('d_iv30'))}</b> pts · skew 5d <b>{_pts(r.get('d_skew'))}</b> pts</div>"
        f"</div><div class='muted'>Best {best.get('symbol', '-')} {_pct(best.get('ret1'))} · worst "
        f"{worst.get('symbol', '-')} {_pct(worst.get('ret1'))} · {r['n']} of {len(r['members'])} names: "
        f"{html.escape(' '.join(r['members']))}</div>{nb}</div>"
    )


def render(res: dict) -> str:
    rows = res.get("baskets") or []
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Theme baskets {res.get('day')}</title>
<style>body{{font:15px/1.4 system-ui,sans-serif;margin:12px;max-width:780px;color:#222}}h1{{font-size:20px;margin:0 0 4px}}
.muted{{color:{GREY};font-size:13px}}.card{{border:1px solid #e3e5e8;border-radius:8px;padding:10px;margin:8px 0}}
.top{{display:flex;align-items:center;gap:8px}}.tag{{margin-left:auto;color:#fff;border-radius:12px;padding:1px 9px;
font-size:13px}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:2px 12px;margin:6px 0;font-size:14px}}
@media(max-width:520px){{.grid{{grid-template-columns:1fr}}}}</style></head><body>
<h1>Theme baskets · {res.get('day')}</h1>
<p class="muted">Equal-weight baskets vs SPY. Map: right = beating SPY over 20 days, up = gaining over the last 5.
Option $ delta = signed tape (bought minus sold) on the members, tape day {res.get('flow_day') or '-'}.
Descriptor only. Members: trading_intel/themes/__init__.py.</p>
{rrg_svg(rows)}
{''.join(card(r) for r in rows)}
</body></html>"""
