"""AI setup scan - phone page (2026-12-03). One column, picture first, inline SVG (no chart libs)."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
from typing import Any

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#0b1512);--ink:light-dark(#0f1d19,#eef5f1);--mut:light-dark(#4d5e58,#a9bdb5);--card:light-dark(#f2f7f4,#13201c);--g:light-dark(#0f8a57,#5fd39a);--co:light-dark(#d9452f,#ff7a66);--am:light-dark(#b97a00,#f2b134)}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.45 Inter,system-ui,sans-serif}
h1,h2{font-family:"Inter Tight",Inter,sans-serif;line-height:1.1;margin:0}h2{font-size:21px;margin:0 0 4px}
.band{padding:20px 16px}.wrap{max-width:600px;margin:0 auto}.cap{color:var(--mut);font-size:14px;margin:0 0 10px}
.hero{background:#00463c;color:#e6f5c8}.hero h1{color:#fff;font-size:28px;margin:4px 0 0}.kick{font-size:13px;opacity:.8}
.tiles{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:16px}.tiles div{background:rgba(255,255,255,.08);border-radius:10px;padding:10px 12px}
.tiles b{display:block;font:700 30px "Inter Tight",Inter,sans-serif;color:#fff;line-height:1.05}.tiles span{font-size:13px;opacity:.85}
svg{display:block;width:100%;height:auto;overflow:visible}svg text{font:12px Inter,sans-serif;fill:var(--mut)}svg text.k{fill:var(--ink);font-weight:600}
.chip{display:inline-block;padding:4px 9px;margin:3px 4px 3px 0;border-radius:99px;font-size:14px;font-weight:600;background:var(--card)}
.card{background:var(--card);border-radius:12px;padding:12px 14px;margin:10px 0}.foot{font-size:12px;color:var(--mut)}
"""


def _f(x: float | None, d: int = 2) -> str:
    return "-" if x is None else f"{x:,.{d}f}"


def _setup_cards(rows: list[Mapping[str, Any]]) -> str:
    out = []
    for r in rows:
        e = r["eval"]
        out.append(
            f'<div class="card"><b style="font:700 22px Inter Tight,Inter">{escape(r["symbol"])}</b> '
            f'<span class="cap">{escape(r["segment"])} · ${_f(e["close"])}</span>'
            f'<div style="margin-top:6px">{"".join(f"<span class=chip>{escape(s)}</span>" for s in e["support"])}</div>'
            f'<div class="cap" style="margin:6px 0 0">{e["off_high"]:.1f}% off 10-day high · 4H RSI {_f(e["rsi4h"], 0)}'
            f' · dark {_f(r["w1"])} ({_f(r["base"])}× own) · options {_f(r["bull"], 0)}% bull</div>'
            f'<div style="margin-top:6px;font-weight:600">Next: grade_trade a call spread or put sale + call spread.</div></div>'
        )
    return "".join(out)


def _watch_svg(rows: list[Mapping[str, Any]], maxd: float = 12.0) -> str:
    g = []
    for i, r in enumerate(rows):
        e, z = r["eval"], r["eval"]["zone"]
        y = i * 58
        w = min(abs(z["dist"]), maxd) / maxd * 200
        up = (e.get("sma50_slope") or 0) > 0
        g.append(f'<text class="k" x="0" y="{y + 16}" style="font-size:15px">{escape(r["symbol"])}</text>'
                 f'<text x="0" y="{y + 33}">${_f(e["close"])}</text>'
                 f'<rect x="80" y="{y + 4}" width="200" height="16" rx="3" fill="var(--card)"/>'
                 f'<rect x="80" y="{y + 4}" width="{w:.0f}" height="16" rx="3" fill="var(--am)"/>'
                 f'<text class="k" x="{86 + w:.0f}" y="{y + 17}">{z["dist"]:.1f}%</text>'
                 f'<text x="80" y="{y + 36}">{escape(z["type"])} ${_f(z["lo"])}–{_f(z["hi"])}</text>'
                 f'<text x="360" y="{y + 36}" text-anchor="end" style="fill:{"var(--g)" if up else "var(--co)"}">'
                 f'50d {"↑" if up else "↓"}</text>')
    return f'<svg viewBox="0 0 360 {max(1, len(rows)) * 58}">{"".join(g)}</svg>'


def build_html(p: Mapping[str, Any]) -> str:
    setups, watch, out = p["setups"], p["watch"], p["out"]
    n_short = len(setups) + len(watch) + len(p.get("no_zone") or [])
    head = (f"{len(setups)} setup{'s' if len(setups) != 1 else ''} today" if setups
            else "No setup today")
    tiles = [(str(n_short), "pass dark + options + own base"), (str(len(setups)), "pulled back into support")]
    tiles += [(w["symbol"], f'{"closest" if i == 0 else "next"}: {w["eval"]["zone"]["dist"]:.1f}% to zone')
              for i, w in enumerate(watch[:2])]
    parts = [
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>AI setups {escape(p["day"])}</title><style>{CSS}</style></head><body>',
        f'<section class="band hero"><div class="wrap"><div class="kick">AI complex setup scan · data through '
        f'{escape(p["day"])} close</div><h1>{head}. {len(watch)} on watch.</h1><div class="tiles">'
        + "".join(f"<div><b>{escape(a)}</b><span>{escape(b)}</span></div>" for a, b in tiles)
        + "</div></div></section>",
    ]
    if setups:
        parts.append(f'<section class="band"><div class="wrap"><h2>Setups</h2><p class="cap">All four checks pass.'
                     f'</p>{_setup_cards(setups)}</div></section>')
    if watch:
        parts.append('<section class="band"><div class="wrap"><h2>Watch: drop needed to reach the buy zone</h2>'
                     '<p class="cap">Shorter bar = closer. Zone = support a pullback must reach.</p>'
                     f'{_watch_svg(watch)}</div></section>')
    if out:
        parts.append('<section class="band" style="padding-top:0"><div class="wrap"><h2>Out today</h2>'
                     + "".join(f'<span class="chip">{escape(o["symbol"])} <span style="font-weight:400;'
                               f'color:var(--mut)">· {escape(o["why"])}</span></span>' for o in out)
                     + "</div></section>")
    parts.append('<section class="band" style="padding-top:0"><div class="wrap"><p class="foot">Rule v1 (frozen '
                 '2026-12-03): shortlist = dark 1W&gt;1, 2W&gt;1, rising, own base ≥1.2×, options &gt;50% bull on ≥1,000 '
                 'contracts. Setup = ≥4% off 10-day high + 4H RSI ≤45, at VWAP / Fib 38–62 / put wall, day gain &lt;5%. '
                 'No back-test yet - every setup and watch name is paper-tracked. Research only.</p></div></section>'
                 '</body></html>')
    return "".join(parts)
