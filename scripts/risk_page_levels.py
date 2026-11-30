"""risk_page_levels.py - created 2026-11-22. Two Risk-page cards from levels_page.assemble(compass.json, stagetab.json):
  adbb    "Is market breadth washed out?"  S&P 1500 A-D line vs its 20-week bands (breadth group)
  levels  "Big volume and price shelves"   SPY busy zone + names with one of their biggest volume days (appetite)
Full detail on levels.html (scripts/levels_page.py). Static SVG + HTML only. Display only (rule 4).
"""
from __future__ import annotations

from risk_page_html import esc

GRN, RED, AX, INK, BLU = "#2F7D4F", "#B23A2E", "#6B7079", "#1F2328", "#3D63C9"
LEVELS_CSS = (".lvr{font-size:18px;font-weight:700;margin:2px 0 4px} .lvt{width:100%;border-collapse:collapse;font-size:13px}"
              ".lvt td{padding:2px 4px;border-bottom:1px solid #EEF0F2;text-align:right;font-variant-numeric:tabular-nums}"
              ".lvt td:first-child{text-align:left;font-weight:700} .lvl{margin-top:6px;font-size:13px}")


def _spark(b: dict, W: int = 420, H: int = 120) -> str:
    wk = b.get("weeks") or {}
    ad, lo, hi = (wk.get(k) or [] for k in ("ad", "lo", "hi"))
    ad, lo, hi = ad[-104:], lo[-104:], hi[-104:]
    n = len(ad)
    vals = [v for s in (ad, lo, hi) for v in s if v is not None]
    if n < 10 or not vals:
        return ""
    a0, a1 = min(vals), max(vals)
    X = lambda i: 4 + (W - 8) * i / (n - 1)  # noqa: E731
    Y = lambda v: 6 + (H - 12) * (1 - (v - a0) / ((a1 - a0) or 1))  # noqa: E731

    def line(s, col, w):
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(s) if v is not None)
        return f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="{w}"/>' if pts else ""
    return (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="A-D line, 2 years">{line(hi, BLU, 1)}{line(lo, BLU, 1)}'
            f'{line(ad, INK, 2)}</svg>')


def adbb_body(o: dict) -> str:
    b = o.get("breadth") or {}
    read = b.get("read") or "not enough history"
    col = GRN if read.startswith("washed") else RED if read.startswith("stretched") else AX
    ev = [e for e in b.get("events") or [] if e["kind"] == "below"]
    last = ev[-1] if ev else None
    tail = "" if not last else f' Last washed-out week before: {esc(last["date"])}' + (
        f', SPY {100 * last["fwd"]["8"]:+.1f}% 8 weeks later.' if (last.get("fwd") or {}).get("8") is not None else ".")
    return (f'<div class="lvr" style="color:{col}">{esc(read)}</div>{_spark(b)}'
            f'<div class="lvl">A-D line {b.get("ad", "–")} vs lower band {b.get("lower", "–")}.'
            f'{" " + esc(b["divergence"]) + "." if b.get("divergence") else ""}{tail} '
            f'<a href="levels.html">chart, past signals</a></div>')


def levels_body(o: dict, n: int = 6) -> str:
    spy = next((x for x in o.get("index") or [] if x["symbol"] == "SPY"), None)
    head = ""
    if spy and spy.get("m3"):
        m = spy["m3"]
        head = (f'<div class="lvl">SPY {spy.get("close")} · 3-month busy zone {m["val"]}–{m["vah"]}, busiest {m["poc"]} · '
                f'today&rsquo;s volume rank #{(spy.get("dv") or {}).get("rank", "–")}</div>')
    rows = "".join(f'<tr><td>{esc(r["symbol"])}</td><td>#{r["rank"]}</td><td>${(r.get("dv") or 0) / 1e9:.1f}B</td>'
                   f'<td style="color:{GRN if (r.get("ret1") or 0) > 0 else RED}">{100 * (r.get("ret1") or 0):+.1f}%</td></tr>'
                   for r in (o.get("unusual") or [])[:n])
    tbl = f'<table class="lvt">{rows}</table>' if rows else '<div class="lvl">No record volume days today.</div>'
    return (f'{head}<div class="lvl">{o.get("n_unusual", 0)} names had one of their 10 biggest dollar-volume days:</div>'
            f'{tbl}<div class="lvl"><a href="levels.html">all shelves and names</a></div>')
