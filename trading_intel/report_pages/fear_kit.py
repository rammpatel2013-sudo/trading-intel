"""House card kit, colour set B "Night" (2026-12-20): palette, text blocks, small SVG helpers, HTML -> PNG.

The style Mithil picked on 2026-12-20: 1080x1350 phone cards, one headline sentence, blue = calm, coral = stress, one
amber takeaway box, 24 px smallest text, no scripts. Rules: project doc claude/house-card-style-20261220.md. The Inter
font ships next to this file (SIL Open Font License) so the NAS container draws the same cards as the design.
"""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

import base64
import re
from functools import lru_cache
from pathlib import Path

PAPER, HEAD, TITLE, GOLD, BT = "#101820", "#1C2935", "#FFFFFF", "#FFD166", "#101820"
INK, MUT, GRID = "#F2F6FA", "#B4C0CC", "#33424F"
CALM, SKY, BAND = "#5CC2FF", "#14303F", "#2F6E92"
HOT, ROSE, DIMHOT, ON = "#FF7B7B", "#43222A", "#A84B50", "#101820"
FONT = "font-family: Inter, Helvetica, Arial, sans-serif"
W = 968                                                      # inner width: 1080 minus two 56 px margins
ROOT = f"width: 1080px; height: 1350px; box-sizing: border-box; background: {PAPER}; display: flex; flex-direction: column; {FONT}; font-variant-numeric: tabular-nums"


@lru_cache(maxsize=1)
def font_css() -> str:
    try:
        b = base64.b64encode((Path(__file__).parent / "assets" / "inter_cards.woff2").read_bytes()).decode()
    except OSError:
        return ""
    return f"@font-face{{font-family:Inter;font-weight:100 900;src:url(data:font/woff2;base64,{b}) format('woff2')}}"


def mark(t: str) -> str:
    """[calm words] -> blue, {stress words} -> coral."""
    t = re.sub(r"\[([^\]]+)\]", lambda m: f'<span style="color: {CALM}">{m[1]}</span>', t)
    return re.sub(r"\{([^}]+)\}", lambda m: f'<span style="color: {HOT}">{m[1]}</span>', t)


def h1(t: str) -> str:
    return f'<div style="font-size: 44px; line-height: 1.15; font-weight: 800; letter-spacing: -.8px; color: {INK}">{mark(t)}</div>'


def h2(a: str, b: str) -> str:
    return f'<div style="font-size: 34px; line-height: 1.2; font-weight: 800; color: {INK}">{a} <span style="font-weight: 500; color: {MUT}">{b}</span></div>'


def para(t: str, s: int = 29) -> str:
    return f'<div style="font-size: {s}px; line-height: 1.34; color: {INK}">{t}</div>'


def bold(t: str, c: str = CALM) -> str:
    return f'<b style="color: {c}">{t}</b>'


def take(b: str, t: str) -> str:
    return f'<div style="background: {GOLD}; padding: 20px 28px; font-size: 31px; line-height: 1.32; color: {BT}"><b>{b}</b> {t}</div>'


def tile(num: str, title: str, txt: str, hot: bool = False) -> str:
    c, f = (HOT, ROSE) if hot else (CALM, SKY)
    return (f'<div style="background: {f}; border-top: 8px solid {c}; padding: 16px 22px 18px; display: flex; flex-direction: column; gap: 6px">'
            f'<div style="font-size: 60px; line-height: 1.05; font-weight: 800; letter-spacing: -1.5px; color: {c}">{num}</div>'
            f'<div style="font-size: 28px; line-height: 1.22; font-weight: 700; color: {INK}">{title}</div>'
            f'<div style="font-size: 26px; line-height: 1.3; color: {INK}">{txt}</div></div>')


def grid(n: int, *t: str) -> str:
    return f'<div style="display: grid; grid-template-columns: repeat({n}, minmax(0, 1fr)); gap: 18px">{"".join(t)}</div>'


def card(title: str, when: str, body: str, src: str, no: int, total: int, gap: int = 22) -> str:
    """One finished card."""
    of = f'<span style="font-weight: 700; white-space: nowrap">{no} / {total}</span>' if total > 1 else ""
    h = f'''<div style="{ROOT}">
<div style="background: {HEAD}; padding: 30px 56px 28px; display: flex; flex-direction: column; gap: 8px">
<div style="font-size: 26px; font-weight: 700; color: {GOLD}">{when}</div>
<div style="font-size: 54px; line-height: 1.1; font-weight: 800; letter-spacing: -1px; color: {TITLE}">{title}</div></div>
<div id="body" style="padding: 24px 56px 0; display: flex; flex-direction: column; gap: {gap}px">{body}</div>
<div id="foot" style="margin-top: auto; padding: 16px 56px 20px; display: flex; justify-content: space-between; gap: 24px; font-size: 24px; color: {MUT}"><span>{src}</span>{of}</div>
</div>'''
    # tabular figures make a plain hyphen as wide as a digit; the non-breaking one keeps its own width
    h = re.sub(r">([^<]+)<", lambda m: ">" + re.sub(r"(?<=\w)-(?=[a-z])", "&#8209;", m[1]) + "<", h)
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title><style>{font_css()}body{{margin:0;background:{PAPER}}}</style></head><body>{h}</body></html>'


# ---------------------------------------------------------------- SVG
def txt(x: float, y: float, s: object, sz: int = 26, c: str = INK, w: int = 500, a: str = "start") -> str:
    return f'<text x="{x:.0f}" y="{y:.0f}" font-size="{sz}" fill="{c}" font-weight="{w}" text-anchor="{a}">{s}</text>'


def wide(s: str, sz: int = 26) -> float:
    """Rough drawn width of a label in px (Inter bold)."""
    return sum(0.32 if ch in " .,:;'!il|" else 0.62 for ch in str(s)) * sz


def rect(x: float, y: float, w: float, h: float, f: str, r: float = 0, ex: str = "") -> str:
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{max(h, 0):.1f}" rx="{r}" fill="{f}" {ex}></rect>'


def seg(x: float, y: float, x2: float, y2: float, c: str = GRID, w: float = 2, dash: bool = False) -> str:
    return f'<path d="M{x:.1f} {y:.1f}L{x2:.1f} {y2:.1f}" stroke="{c}" stroke-width="{w}"{" stroke-dasharray=" + chr(34) + "8 7" + chr(34) if dash else ""}></path>'


def dot(x: float, y: float, r: float, f: str, st: str = PAPER, sw: float = 3) -> str:
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{f}" stroke="{st}" stroke-width="{sw}"></circle>'


def path(pts: list[tuple[float, float]], c: str, w: float, dash: bool = False) -> str:
    d = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linejoin="round"{" stroke-dasharray=" + chr(34) + "10 8" + chr(34) if dash else ""}></path>'


def arrow(x: float, y: float, dx: float, dy: float, c: str) -> str:
    n = (dx * dx + dy * dy) ** 0.5
    u, v, x2, y2 = dx / n, dy / n, x + dx, y + dy
    return (f'<path d="M{x:.0f} {y:.0f}L{x2 - u * 10:.1f} {y2 - v * 10:.1f}" stroke="{c}" stroke-width="6" stroke-linecap="round"></path>'
            f'<path d="M{x2:.1f} {y2:.1f}L{x2 - u * 20 - v * 11:.1f} {y2 - v * 20 + u * 11:.1f}L{x2 - u * 20 + v * 11:.1f} {y2 - v * 20 - u * 11:.1f}Z" fill="{c}"></path>')


def svg(w: float, h: float, b: str, label: str) -> str:
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{label}" style="display: block; {FONT}">{b}</svg>'


def spread(items: list[tuple[float, str, int]], lo: float, hi: float) -> list[float]:
    """Centre positions for one row of labels so none overlap: (wanted x, text, size) -> x."""
    order = sorted(range(len(items)), key=lambda i: items[i][0])
    half = [wide(t, s) / 2 + 9 for _, t, s in items]
    x = [min(max(items[i][0], lo + half[i]), hi - half[i]) for i in range(len(items))]
    for _ in range(60):
        moved = False
        for a, b in zip(order, order[1:], strict=False):
            over = x[a] + half[a] - (x[b] - half[b])
            if over > 0.5:
                x[a], x[b], moved = x[a] - over / 2, x[b] + over / 2, True
        for i in order:
            x[i] = min(max(x[i], lo + half[i]), hi - half[i])
        if not moved:
            break
    return x


def shoot(pages: list[tuple[str, str]], out: Path) -> tuple[list[Path], list[str]]:
    """Write <name>.html and <name>.png for each page. A card that runs long is scaled down to fit, and named in the
    second list. ([], [why]) when no browser is available."""
    out.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    pngs: list[Path] = []
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            b = pw.chromium.launch(args=["--no-sandbox"])
            pg = b.new_page(viewport={"width": 1080, "height": 1350})
            for name, html in pages:
                f = out / f"{name}.html"
                f.write_text(html, encoding="utf-8", newline="\n")
                pg.goto(f.resolve().as_uri())
                pg.evaluate("document.fonts.ready")
                room = "() => [document.getElementById('body').getBoundingClientRect().bottom, document.getElementById('foot').getBoundingClientRect().top, document.getElementById('foot').getBoundingClientRect().bottom]"
                bottom, top, end = pg.evaluate(room)
                if end > 1351 or bottom > top + 1:
                    z = 1.0
                    while (end > 1351 or bottom > top + 1) and z > 0.7:
                        z -= 0.02
                        pg.evaluate("z => { document.getElementById('body').style.zoom = z }", z)
                        bottom, top, end = pg.evaluate(room)
                    notes.append(f"{name} ran long: scaled to {z:.2f}")
                png = out / f"{name}.png"
                pg.screenshot(path=str(png))
                pngs.append(png)
            b.close()
    except Exception as exc:  # noqa: BLE001 - no picture must not stop the text post
        return pngs, [*notes, f"no pictures: {type(exc).__name__}: {str(exc)[:160]}"]
    return pngs, notes
