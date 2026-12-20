"""SPX surface read cards (2026-12-20) - four 1080x1350 phone cards for the Discord "volatility" post.

1 headline + 4 tiles (SPX, crash insurance, at today's price, upside calls) + one verdict badge
2 where the money moved: both days' smiles with the change shaded + per-strike change bars + headline-vs-real box
3 what it means: happened / behind it / why it matters / signal? + three watch rows (up / side / down)
4 next month's change bars + the last 5 sessions for the front month
Layout = Gamma Lab tile grammar (claude/card-visual-grammar-20261114.md; Mithil 12/19 rule "gamma girl like visual and
tile"): one headline sentence, big numbers, red = pricier / teal = cheaper, text >= 26 px, no scripts. Pure HTML builders;
PNGs through the same Playwright rasterizer as the bottom watch cards.
"""
# ruff: noqa: E501  (inline HTML / SVG templates)
from __future__ import annotations

import html
from pathlib import Path
from typing import Any

BG, PN, TX, MU, RU, TE, AM, YL = "#0a0f1e", "#131b31", "#f4f6fb", "#b9c3dc", "#ff6a3d", "#2fd4c0", "#ffc23d", "#ffe066"
CSS = f"""*{{box-sizing:border-box;margin:0;padding:0}}body{{width:1080px;height:1350px;background:{BG};color:{TX};font-family:Inter,Segoe UI,Helvetica,Arial,sans-serif;padding:54px 56px;display:flex;flex-direction:column;gap:26px}}
.top{{display:flex;justify-content:space-between;align-items:center;font-size:30px;font-weight:700;letter-spacing:3px;color:{AM}}}.top span:last-child{{color:{MU};letter-spacing:1px;font-weight:600}}
h1{{font-size:68px;line-height:1.08;font-weight:800}}h2{{font-size:46px;font-weight:800}}.sub{{font-size:32px;color:{MU};font-weight:600;line-height:1.3}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:24px}}.tile{{background:{PN};border-radius:26px;padding:28px 32px;border-left:12px solid var(--c)}}
.tile .l{{font-size:31px;font-weight:700;color:{MU}}}.tile .v{{font-size:88px;font-weight:800;color:var(--c);line-height:1.05;margin:8px 0}}.tile .s{{font-size:31px;font-weight:600}}
.badge{{background:{AM};color:#1a1200;border-radius:22px;padding:24px 32px;font-size:42px;font-weight:800;line-height:1.2}}
.box{{background:{PN};border-radius:22px;padding:22px 30px;font-size:34px;font-weight:800;line-height:1.25;border-left:12px solid {AM}}}
.foot{{margin-top:auto;font-size:25px;color:{MU};line-height:1.35}}.panel{{background:{PN};border-radius:24px;padding:12px 0}}
.row{{background:{PN};border-radius:20px;padding:15px 26px;display:flex;gap:24px;align-items:flex-start}}.ic{{font-size:44px;font-weight:800;min-width:56px;text-align:center;line-height:1.1}}
.rt{{font-size:31px;line-height:1.24;font-weight:600}}.rt b{{font-weight:800}}
table{{width:100%;border-collapse:separate;border-spacing:0 12px;font-size:33px}}th{{font-size:27px;color:{MU};text-align:right;padding:0 18px}}th:first-child{{text-align:left}}
td{{background:{PN};padding:20px 18px;font-weight:700;text-align:right}}td:first-child{{border-radius:18px 0 0 18px;text-align:left}}td:last-child{{border-radius:0 18px 18px 0}}"""
WATCH_ICON = {"up": ("▲", TE), "side": ("◆", AM), "down": ("▼", RU)}


def _e(s: Any) -> str:
    return html.escape(str(s))


def _md(iso: str) -> str:
    return f"{int(iso[5:7])}/{int(iso[8:10])}"


def _mon(iso: str) -> str:
    return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][int(iso[5:7]) - 1] + f"-{int(iso[8:10])}"


def _v(x: float | None, fmt: str = "+.1f") -> str:
    if x is None:
        return "n/a"
    out = format(x, fmt)
    if out.lstrip("+-") == format(0.0, fmt).lstrip("+-"):
        out = out.lstrip("+-")              # never "-0.0"
    return out.replace("-", "−")


def _col(x: float | None) -> str:
    return MU if x is None or abs(x) < 0.3 else (RU if x > 0 else TE)


def _page(inner: str) -> str:
    return f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body>{inner}</body></html>'


def _top(p: dict[str, Any], n: int) -> str:
    return (f'<div class="top"><span>SURFACE READ · No.{n:02d}</span>'
            f'<span>SPX {_mon(p["expiry"])} options · {_md(p["prev_day"])}→{_md(p["day"])}</span></div>')


def _foot(p: dict[str, Any]) -> str:
    return (f'<div class="foot">Source: our SPX close books (Convex 16:00, AM monthly), same strike both days · '
            f'SPX {p["prev_spot"]:,.0f} → {p["spot"]:,.0f} · vol pts = option price in volatility points</div>')


def _tile(label: str, val: str, sub: str, col: str) -> str:
    return f'<div class="tile" style="--c:{col}"><div class="l">{label}</div><div class="v">{val}</div><div class="s">{sub}</div></div>'


def card_headline(p: dict[str, Any]) -> str:
    t, v = p["t"], p["v"]
    w = v["words"]
    rc = TE if p["ret"] >= 0 else RU
    ins_lo, ins_hi = int(round(0.78 * p["prev_spot"] / 25) * 25), int(round(0.90 * p["prev_spot"] / 25) * 25)
    up_lo = int(round(1.05 * p["spot"] / 25) * 25)
    tiles = (_tile("SPX", f"{p['ret'] * 100:+.1f}%".replace("-", "−"), f"{p['prev_spot']:,.0f} → {p['spot']:,.0f}", rc)
             + _tile(f"Crash insurance<br>{ins_lo:,}–{ins_hi:,} puts", _v(t["insurance"]), f"vol pts · {w['insurance']}", _col(t["insurance"]))
             + _tile(f"At today's price<br>{p['spot']:,.0f}", _v(t["at_price"]), f"vol pts · {w['at_price']}", AM)
             + _tile(f"Upside calls<br>{up_lo:,} and up", _v(t["upside"]), f"vol pts · {w['upside']}", _col(t["upside"])))
    lead = f'{_e(v["line1"])}<br>{_e(v["line2"])}'
    return _page(_top(p, 1) + f'<h1>{lead}</h1><div class="sub">{_e(v["behind"])}</div><div class="grid">{tiles}</div>'
                 f'<div class="badge">{_e(v["badge"])}</div>' + _foot(p))


def smile_svg(p: dict[str, Any], w: int = 968, h: int = 410) -> str:
    g = p["t"]["grid"]
    ks = [x["k"] for x in g]
    vals = [x["prev"] for x in g] + [x["cur"] for x in g]
    lo, hi = min(vals) - 1.5, max(vals) + 3.0
    x0, x1, top, bot = 70, w - 18, 46, 56
    kx = lambda k: x0 + (k - ks[0]) / (ks[-1] - ks[0]) * (x1 - x0)  # noqa: E731
    vy = lambda v: top + (hi - v) / (hi - lo) * (h - top - bot)  # noqa: E731
    out = [f'<svg width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg">']
    step = 5 if hi - lo < 40 else 10
    v = (int(lo) // step + 1) * step
    while v < hi:
        out.append(f'<line x1="{x0}" x2="{x1}" y1="{vy(v):.0f}" y2="{vy(v):.0f}" stroke="#2a3557"/>'
                   f'<text x="{x0 - 12}" y="{vy(v) + 9:.0f}" fill="{MU}" font-size="25" text-anchor="end">{v}</text>')
        v += step
    for a, b in zip(g, g[1:], strict=False):
        col = RU if a["chg"] + b["chg"] > 0 else TE
        pts = [(kx(a["k"]), vy(a["prev"])), (kx(b["k"]), vy(b["prev"])), (kx(b["k"]), vy(b["cur"])), (kx(a["k"]), vy(a["cur"]))]
        out.append('<polygon points="' + " ".join(f"{u:.1f},{q:.1f}" for u, q in pts) + f'" fill="{col}" opacity=".6"/>')
    stride = 500 if ks[-1] - ks[0] > 1500 else 250
    k = (int(ks[0]) // stride + 1) * stride
    while k < ks[-1]:
        out.append(f'<text x="{kx(k):.0f}" y="{h - 14}" fill="{MU}" font-size="25" text-anchor="middle">{k:,}</text>')
        k += stride
    line = lambda key: " ".join(f"{kx(x['k']):.1f},{vy(x[key]):.1f}" for x in g)  # noqa: E731
    out.append(f'<polyline points="{line("prev")}" fill="none" stroke="{MU}" stroke-width="4" stroke-dasharray="10 8"/>')
    out.append(f'<polyline points="{line("cur")}" fill="none" stroke="{TX}" stroke-width="6"/>')
    for spot, col, lab, anchor, dx in ((p["prev_spot"], MU, f"{_md(p['prev_day'])} close", "end", -10),
                                       (p["spot"], YL, f"{_md(p['day'])} close", "start", 10)):
        if ks[0] <= spot <= ks[-1]:
            dash = ' stroke-dasharray="6 6"' if col == MU else ""
            out.append(f'<line x1="{kx(spot):.0f}" x2="{kx(spot):.0f}" y1="{top}" y2="{h - bot + 6}" stroke="{col}" stroke-width="3"{dash}/>'
                       f'<text x="{kx(spot) + dx:.0f}" y="{top - 12}" fill="{col}" font-size="27" font-weight="700" text-anchor="{anchor}">{lab}</text>')
    out.append("</svg>")
    return "".join(out)


def bars_svg(t: dict[str, Any], spot: float, w: int = 968, h: int = 250) -> str:
    g = t["grid"][::2] if len(t["grid"]) > 60 else t["grid"]
    ks = [x["k"] for x in g]
    big = max(1.0, max(abs(x["chg"]) for x in g))
    mid, sc = h / 2, (h / 2 - 34) / big
    x0, x1 = 30, w - 30
    kx = lambda k: x0 + (k - ks[0]) / (ks[-1] - ks[0]) * (x1 - x0)  # noqa: E731
    bw = max(3.0, (x1 - x0) / len(g) * 0.7)
    out = [f'<svg width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg"><line x1="{x0}" x2="{x1}" y1="{mid}" y2="{mid}" stroke="{MU}" stroke-width="2"/>']
    for x in g:
        c = x["chg"]
        y, hh = (mid - c * sc, c * sc) if c > 0 else (mid, -c * sc)
        out.append(f'<rect x="{kx(x["k"]) - bw / 2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{max(hh, 1):.1f}" fill="{RU if c > 0 else TE}" rx="2"/>')
    if ks[0] <= spot <= ks[-1]:
        out.append(f'<line x1="{kx(spot):.0f}" x2="{kx(spot):.0f}" y1="6" y2="{h - 6}" stroke="{YL}" stroke-width="3"/>')
    out.append(f'<text x="{x0}" y="32" fill="{RU if t["max"] > 0 else TE}" font-size="28" font-weight="800">{_v(t["max"])} max</text>'
               f'<text x="{x1}" y="32" fill="{TE if t["min"] < 0 else RU}" font-size="28" font-weight="800" text-anchor="end">{_v(t["min"])} min</text>')
    if t.get("turn"):
        out.append(f'<text x="{kx(t["turn"]):.0f}" y="{h - 12}" fill="{MU}" font-size="26" font-weight="700" text-anchor="middle">turn ≈{t["turn"]:,.0f}</text>')
    out.append("</svg>")
    return "".join(out)


def card_chart(p: dict[str, Any]) -> str:
    t = p["t"]
    box = ""
    hd, ap = t.get("headline"), t.get("at_price")
    if hd is not None and ap is not None:
        slide = hd - ap
        box = (f'<div class="box">Option price at the money {"fell" if hd < 0 else "rose"} <span style="color:{AM}">{abs(hd):.1f}</span> pts: '
               f'<span style="color:{AM}">{_v(ap)}</span> is real repricing at the same strike, '
               f'<span style="color:{AM}">{_v(slide)}</span> is just price sliding along the curve.</div>')
    return _page(_top(p, 2) + '<h2>Where the money moved</h2>'
                 f'<div class="sub" style="font-size:29px"><span style="color:{TX}">━ {_md(p["day"])}</span> &nbsp; ╍ {_md(p["prev_day"])} &nbsp; option price (vol) by strike</div>'
                 f'<div class="panel">{smile_svg(p)}</div>'
                 f'<div class="sub" style="font-size:29px;margin-top:-6px">Change per strike (vol pts) · <span style="color:{RU}">red = pricier</span> · <span style="color:{TE}">teal = cheaper</span></div>'
                 f'<div class="panel">{bars_svg(t, p["spot"], h=230)}</div>{box}' + _foot(p))


def _signal_text(p: dict[str, Any]) -> str:
    v, b = p["v"], p.get("bottom")
    if v["wrong_way"]:
        lead = "<b>Signal?</b> Skew moved the wrong way for the day."
        lead += (" Our 12/19 test: a rally options don't trust has <span style='color:#ff6a3d'>no edge</span>."
                 if p["ret"] >= 0 else " On one day this is weak; the 1-week version is the bottom watch.")
    else:
        lead = "<b>Signal?</b> <span style='color:#ff6a3d'>No.</span> Options moved the normal way for the day."
    if b and b.get("state"):
        lead += f" Bottom watch: <b>{_e(b['state']).upper()}</b>."
    return lead


def card_meaning(p: dict[str, Any]) -> str:
    v, t = p["v"], p["t"]
    happened = (f"<b>What happened:</b> SPX {p['ret'] * 100:+.1f}%; insurance {v['words']['insurance']} ({_v(t['insurance'])}), "
                f"upside calls {v['words']['upside']} ({_v(t['upside'])}).").replace("-", "−")
    rows = [("📌", happened), ("🔎", f"<b>Behind it:</b> {_e(v['behind'])}"), ("⚖️", f"<b>Why it matters:</b> {_e(v['matters'])}"),
            ("🚦", _signal_text(p))]
    body = "".join(f'<div class="row"><div class="ic">{i}</div><div class="rt">{x}</div></div>' for i, x in rows)
    watch = "".join(f'<div class="row"><div class="ic" style="color:{WATCH_ICON[k][1]}">{WATCH_ICON[k][0]}</div><div class="rt">{_e(x)}</div></div>'
                    for k, x in v["watch"])
    return _page(_top(p, 3) + f'<h2>What it means</h2>{body}<h2 style="font-size:40px">Watch next session</h2>{watch}' + _foot(p))


def card_trend(p: dict[str, Any]) -> str:
    nx = p.get("next")
    part = ""
    if nx and nx.get("t"):
        part = (f'<h2 style="font-size:40px">Next month · {_mon(nx["expiry"])} ({nx["dte"]} days)</h2>'
                f'<div class="sub" style="font-size:29px">Insurance {_v(nx["t"]["insurance"])} · at price {_v(nx["t"]["at_price"])} · upside {_v(nx["t"]["upside"])}</div>'
                f'<div class="panel">{bars_svg(nx["t"], p["spot"], h=230)}</div>')
    rows = "".join(
        f'<tr><td>{_md(r["day"])}</td><td style="color:{TE if r["ret"] >= 0 else RU}">{_v(r["ret"] * 100)}%</td>'
        f'<td style="color:{_col(r["insurance"])}">{_v(r["insurance"])}</td><td style="color:{_col(r["at_price"])}">{_v(r["at_price"])}</td>'
        f'<td style="color:{_col(r["upside"])}">{_v(r["upside"])}</td></tr>' for r in p.get("trend") or [])
    table = (f'<h2 style="font-size:40px">Last {len(p.get("trend") or [])} sessions · {_mon(p["expiry"])}</h2>'
             f'<table><tr><th>Day</th><th>SPX</th><th>Insurance</th><th>At price</th><th>Upside</th></tr>{rows}</table>') if rows else ""
    return _page(_top(p, 4) + part + table + _foot(p))


def render_cards(p: dict[str, Any]) -> list[str]:
    return [card_headline(p), card_chart(p), card_meaning(p), card_trend(p)]


def write_cards(p: dict[str, Any], out_dir: Path) -> tuple[list[Path], list[Path]]:
    """HTML + PNG (PNG only when Playwright's Chromium is there). Returns (html paths, png paths)."""
    from trading_intel.report_pages.bottom_watch_card import rasterize

    out_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for i, c in enumerate(render_cards(p), 1):
        f = out_dir / f"surface_read_{p['day']}_{i}.html"
        f.write_text(c, encoding="utf-8")
        pages.append(f)
    return pages, rasterize(pages)


def discord_text(p: dict[str, Any]) -> str:
    v, t = p["v"], p["t"]
    lines = [f"**SPX surface read · {_mon(p['expiry'])} options · {_md(p['prev_day'])} → {_md(p['day'])}**",
             f"**What happened:** SPX {p['ret'] * 100:+.1f}% ({p['prev_spot']:,.0f} → {p['spot']:,.0f}). Crash insurance "
             f"{v['words']['insurance']} ({_v(t['insurance'])} vol pts), at today's price {v['words']['at_price']} "
             f"({_v(t['at_price'])}), upside calls {v['words']['upside']} ({_v(t['upside'])}).",
             f"**Behind it:** {v['behind']}", f"**Why it matters:** {v['matters']}",
             f"**Verdict:** {v['badge']}"]
    if p.get("bottom") and p["bottom"].get("state"):
        lines.append(f"**Bottom watch:** {p['bottom']['state']}")
    lines.append(f"**Watch:** {v['watch'][0][1]}")
    return "\n".join(lines).replace("−", "-")
