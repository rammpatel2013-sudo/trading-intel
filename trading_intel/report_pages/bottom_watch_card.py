"""SPX bottom watch cards (2026-12-19) - two 1080x1350 phone cards for the Discord "signal" post.

Card 1 (status): headline, state badge, the three steps (WATCH / WAIT / BUY) with dates, SPX chart of the last 32
sessions (fires = amber dots, buy = teal arrow, 200-day dashed), the 200-day warning when SPX is under it.
Card 2 (how to read): the four checks at the last fire in plain words with their numbers, the rule, the record.
Layout = the Gamma Lab tile grammar (claude/card-visual-grammar-20261114.md): one headline sentence, colour = state
only (amber watch / teal buy / rust warning), big text, no scripts (readable as a picture). Pure HTML builders +
an optional Playwright rasterizer (the image's Chromium, same as scripts/two_books_card.py).
"""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

import html
from pathlib import Path
from typing import Any

AMBER, TEAL, RUST, INK, DIM, CARD = "#f2a93b", "#2bb6a3", "#c0574a", "#e8ecf3", "#8b95a8", "#182033"
CSS = f"""*{{box-sizing:border-box;margin:0}}body{{background:#0f1420;width:1080px;height:1350px;position:relative;
font-family:Inter,Segoe UI,Helvetica,Arial,sans-serif;color:{INK};padding:56px 60px}}
.k{{font-size:26px;letter-spacing:3px;color:{DIM};text-transform:uppercase}}.h{{font-size:56px;font-weight:800;line-height:1.1;margin:14px 0 12px}}
.sub{{font-size:31px;color:#c9d1de;line-height:1.35}}.pill{{display:inline-block;padding:10px 22px;border-radius:40px;font-size:28px;font-weight:700}}
.steps{{display:flex;gap:16px;margin:28px 0 20px}}.st{{flex:1;border-radius:18px;padding:18px 20px;background:{CARD};border-top:8px solid #3a4560}}
.st b{{font-size:30px;display:block}}.st span{{font-size:25px;color:#c9d1de;line-height:1.35;display:block;margin-top:6px}}
.warn{{background:#2a1714;border-left:10px solid {RUST};border-radius:14px;padding:20px 26px;font-size:29px;line-height:1.35;margin-top:18px}}
.row{{display:flex;align-items:center;gap:22px;padding:15px 0;border-bottom:1px solid #263047}}.row .t{{flex:1;font-size:31px;line-height:1.3}}
.row .t i{{display:block;font-style:normal;color:{DIM};font-size:25px}}.row .v{{font-size:31px;font-weight:700;text-align:right}}
.box{{background:{CARD};border-radius:18px;padding:22px 28px;margin-top:20px}}.big{{font-size:44px;font-weight:800}}
.foot{{position:absolute;bottom:30px;left:60px;right:60px;font-size:21px;color:#6f7a8f}}"""


def _md(iso: str | None) -> str:
    return "?" if not iso else f"{int(iso[5:7])}/{iso[8:10]}"


def _n(x: float | None, fmt: str = ",.0f") -> str:
    return "?" if x is None else format(x, fmt)


def _page(inner: str) -> str:
    return f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body>{inner}</body></html>'


def chart_svg(p: dict[str, Any], w: int = 960, h: int = 420) -> str:
    pts = [c for c in p.get("chart") or [] if c.get("close") is not None]
    if len(pts) < 2:
        return ""
    left, right, top, bot = 74, 18, 18, 48
    vals = [c["close"] for c in pts] + ([p["ma200"]] if p.get("ma200") else [])
    lo, hi = min(vals) - 40, max(vals) + 40
    x = lambda i: left + (w - left - right) * i / (len(pts) - 1)  # noqa: E731
    y = lambda v: top + (h - top - bot) * (hi - v) / (hi - lo)  # noqa: E731
    step = 100 if hi - lo < 1200 else 250
    out = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg">']
    v = (int(lo) // step + 1) * step
    while v < hi:
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#2a3346"/>'
                   f'<text x="{left - 10}" y="{y(v) + 8:.1f}" fill="{DIM}" font-size="22" text-anchor="end">{v:,}</text>')
        v += step
    fi = [i for i, c in enumerate(pts) if c.get("fire")]
    bi = [i for i, c in enumerate(pts) if c.get("buy")]
    if fi:
        end = bi[-1] if bi and bi[-1] > fi[0] else len(pts) - 1
        out.append(f'<rect x="{x(fi[0]):.1f}" y="{top}" width="{max(x(end) - x(fi[0]), 4):.1f}" height="{h - top - bot}" fill="{AMBER}" opacity="0.10"/>')
    if p.get("ma200"):
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(p["ma200"]):.1f}" y2="{y(p["ma200"]):.1f}" stroke="{RUST}" stroke-width="3" stroke-dasharray="10 8"/>'
                   f'<text x="{w - right}" y="{y(p["ma200"]) - 10:.1f}" fill="{RUST}" font-size="22" text-anchor="end">200-day {p["ma200"]:,.0f}</text>')
    line = " ".join(f"{x(i):.1f},{y(c['close']):.1f}" for i, c in enumerate(pts))
    out.append(f'<polyline points="{line}" fill="none" stroke="{INK}" stroke-width="4"/>')
    for i in fi:
        out.append(f'<circle cx="{x(i):.1f}" cy="{y(pts[i]["close"]):.1f}" r="11" fill="{AMBER}" stroke="#0f1420" stroke-width="3"/>')
    for i in bi:
        cx, cy = x(i), y(pts[i]["close"])
        out.append(f'<polygon points="{cx - 14:.1f},{cy + 32:.1f} {cx + 14:.1f},{cy + 32:.1f} {cx:.1f},{cy + 8:.1f}" fill="{TEAL}"/>')
    lo_i = min(range(len(pts)), key=lambda i: pts[i]["close"])
    out.append(f'<text x="{x(lo_i) - 18:.1f}" y="{y(pts[lo_i]["close"]) + 8:.1f}" fill="{DIM}" font-size="22" text-anchor="end">low {pts[lo_i]["close"]:,.0f}</text>')
    labs = {0: "start", len(pts) - 1: "end"}
    if fi:
        labs.setdefault(fi[0], "middle")
    for i, anc in labs.items():
        out.append(f'<text x="{x(i):.1f}" y="{h - 12}" fill="{DIM}" font-size="22" text-anchor="{anc}">{_md(pts[i]["day"])}</text>')
    out.append("</svg>")
    return "".join(out)


def _steps(p: dict[str, Any]) -> str:
    fires, e, st = p.get("fires") or [], p.get("entry"), p.get("state")
    def box(col: str, title: str, body: str, on: bool) -> str:
        return (f'<div class="st" style="border-color:{col if on else "#3a4560"};opacity:{1 if on else 0.55}">'
                f'<b>{title}</b><span>{body}</span></div>')
    chart = p.get("chart") or []
    first_close = next((c["close"] for c in chart if fires and c["day"] == fires[0]), None)
    w = box(AMBER, "1 · WATCH", f"Fired {_md(fires[0])}<br>SPX {_n(first_close)}" if fires else "Not fired", bool(fires))
    again = fires[1:]
    t = box(AMBER, "2 · WAIT", f"Fired again {', '.join(_md(f) for f in again)} = still falling" if again
            else "Buy only after price turns up", bool(fires))
    b = box(TEAL, "3 · BUY", f"{_md(e['day'])} close {_n(e['close'])}<br>price turned up" if e
            else "Close above 5-day avg or 3-day high", e is not None or st == "trade")
    return f'<div class="steps">{w}{t}{b}</div>'


def card_status(p: dict[str, Any]) -> str:
    st, e = p.get("state"), p.get("entry")
    pill = {"trade": (f"IN TRADE · day {e['days_in']} · {e['pnl'] * 100:+.1f}%" if e else "IN TRADE", TEAL, "#123a36"),
            "watch": ("WATCHING", AMBER, "#3a2a10"), "wait": ("WAIT · still falling", AMBER, "#3a2a10"),
            "idle": ("NO WATCH", DIM, "#1e2638")}.get(st or "idle", ("", DIM, "#1e2638"))
    warn = (f'<div class="warn">⚠ SPX is <b>below its 200-day</b> ({_n(p.get("ma200"))}). Below it, this tell won about '
            f'half the time (2022). Keep size small.</div>') if p.get("below_200d") and st != "idle" else ""
    nxt = {"trade": "Cut if it fires again. Hold up to 20 days.", "watch": "Buy only after a close above the 5-day average or the 3-day high.",
           "wait": "Don't buy yet. Buy after a close above the 5-day average or the 3-day high.",
           "idle": "Nothing to do until it fires."}.get(st or "idle", "")
    return _page(f'''<div class="k">SPX bottom watch · {_md(p.get("day"))} close</div>
<div class="h">{html.escape(p.get("headline") or "")}</div>
<span class="pill" style="background:{pill[2]};color:{pill[1]}">{pill[0]}</span>
{_steps(p)}{chart_svg(p)}{warn}
<div class="sub" style="margin-top:18px"><b>Next:</b> {nxt}</div>
<div class="foot">● fire &nbsp; ▲ buy &nbsp; shaded = watch · CVForge SPX option closes (own 30-day surface) · SPX / VIX / VVIX closes</div>''')


def card_read(p: dict[str, Any]) -> str:
    fc = p.get("fire_checks") or {}
    def ok(c: bool | None) -> str:
        return "" if c is None else (f'<span style="color:{TEAL}">✓</span>' if c else f'<span style="color:{RUST}">✗</span>')
    def num(v: float | None, scale: float, fmt: str) -> str:
        return "?" if v is None else format(v * scale, fmt)
    r5, dv, fs, sk = fc.get("r5"), fc.get("dvix5"), fc.get("fs5"), fc.get("dskew5")
    rec = p.get("record") or {}
    ab, be = rec.get("above") or {}, rec.get("below") or {}
    when = f"Checks at the last fire, <b>{_md(fc.get('day'))}</b>:" if fc else "No fire in the window yet."
    rows = f'''<div class="row"><div class="t">Index down, VIX up<i>normal fear, last 5 days</i></div><div class="v">{num(r5, 100, '+.1f')}% · VIX {num(dv, 1, '+.1f')} {ok(None if r5 is None else True)}</div></div>
<div class="row"><div class="t">Options at the same strikes don't get pricier<i>fixed-strike vol, last 5 days</i></div><div class="v">{num(fs, 100, '+.1f')} pts {ok(None if fs is None else fs <= 0)}</div></div>
<div class="row"><div class="t">Put skew stops rising<i>25-delta put vs at-the-money</i></div><div class="v">{num(sk, 100, '+.1f')} pts {ok(None if sk is None else sk <= 0)}</div></div>
<div class="row"><div class="t">VVIX stops climbing (helps, not required)<i>vol of VIX, 10-day high {_n(fc.get("vvix_hi10"))}</i></div><div class="v">{_n(fc.get("vvix"))} {ok(fc.get("vvix_ok"))}</div></div>''' if fc else ""
    return _page(f'''<div class="k">SPX bottom watch · how to read it</div>
<div class="h">Fear is up, but the options stop agreeing.</div>
<div class="sub">When option prices stop confirming the drop, sellers are running out of steam. {when}</div>
<div style="margin-top:14px">{rows}</div>
<div class="box"><div style="font-size:30px;line-height:1.5"><b style="color:{AMBER}">WATCH</b> on the first fire<br><b style="color:{AMBER}">WAIT</b> while it keeps firing: the drop isn't done<br><b style="color:{TEAL}">BUY</b> on a close above the 5-day average or the 3-day high<br><b style="color:{RUST}">CUT</b> if it fires again after you buy</div></div>
<div class="box"><div class="k" style="font-size:22px">These steps, {rec.get("years", "")} · {rec.get("trades", "?")} trades · 20 days or the cut</div>
<div style="display:flex;gap:34px;margin-top:12px"><div><div class="big" style="color:{TEAL}">{ab.get("avg", 0):+.1f}%</div><div class="sub" style="font-size:24px">SPX above 200-day<br>{ab.get("up", "?")}% won · {ab.get("trades", "?")} trades</div></div>
<div><div class="big" style="color:{RUST}">{be.get("avg", 0):+.1f}%</div><div class="sub" style="font-size:24px">SPX below 200-day<br>{be.get("up", "?")}% won · {be.get("trades", "?")} trades</div></div>
<div><div class="big">{rec.get("base_f20", 0):+.1f}%</div><div class="sub" style="font-size:24px">any 20 days<br>(baseline)</div></div></div>
<div class="sub" style="font-size:24px;margin-top:12px;color:#e0a39a">Worst trade {rec.get("worst", 0):+.1f}% (2022). A gauge, not proof.</div></div>
<div class="foot">Idea: Imran Lakha (fixed-strike vol + skew). Test claude/lakha-fixed-strike-skew-test-20261219.md</div>''')


def render_cards(p: dict[str, Any]) -> list[str]:
    return [card_status(p), card_read(p)]


def write_cards(p: dict[str, Any], out_dir: Path) -> tuple[list[Path], list[Path]]:
    """HTML + PNG (PNG only when Playwright's Chromium is there). Returns (html paths, png paths)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for i, c in enumerate(render_cards(p), 1):
        f = out_dir / f"bottom_watch_{p.get('day', 'na')}_{i}.html"
        f.write_text(c, encoding="utf-8")
        pages.append(f)
    return pages, rasterize(pages)


def rasterize(pages: list[Path]) -> list[Path]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:  # noqa: BLE001 - no browser: the post goes out as text only
        return []
    out: list[Path] = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(args=["--no-sandbox"])
            pg = b.new_page(viewport={"width": 1080, "height": 1350})
            for h in pages:
                png = h.with_suffix(".png")
                pg.goto(h.resolve().as_uri())
                pg.wait_for_timeout(200)
                pg.screenshot(path=str(png))
                out.append(png)
            b.close()
    except Exception as exc:  # noqa: BLE001
        print("rasterize failed:", exc)
        return []
    return out
