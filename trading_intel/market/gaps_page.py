"""Gap intel page (created 2026-11-28, build-queue 0o) -> scripts/cvxmap/data/gaps.html
(http://192.168.1.211:8899/gaps.html). Two lists (gapping up / down), one card per name. Phone first, no script."""

from __future__ import annotations

import html

GREEN, RED, GREY, ORANGE = "#2e9e4f", "#d64541", "#8a8f98", "#e08a1e"


def _usd(x: float | None) -> str:
    if x is None:
        return "-"
    a = abs(x)
    s = f"{a / 1e6:.1f}M" if a >= 1e6 else f"{a / 1e3:.0f}K"
    return ("-" if x < 0 else "+") + "$" + s


def card(r: dict) -> str:
    col = GREEN if r["gap_pct"] > 0 else RED
    tags = []
    if r.get("earnings"):
        tags.append(f"<span class='tag' style='background:{ORANGE}'>earnings {html.escape(r['earnings'])}</span>")
    if r.get("big"):
        tags.append(f"<span class='tag' style='background:{col}'>big for this name</span>")
    for t in r.get("themes") or []:
        tags.append(f"<span class='tag' style='background:{GREY}'>{html.escape(t)}</span>")
    tape = "-"
    if r.get("tape_net_delta") is not None:
        agree = {True: " (same way as the gap)", False: " (against the gap)", None: ""}[r.get("tape_agrees")]
        cs = "" if r.get("tape_call_share") is None else f", calls {r['tape_call_share']:.0f}% of premium"
        tape = f"{_usd(r['tape_net_delta'])} $ delta{cs}{agree}"
    atr = "-" if r.get("gap_atr") is None else f"{r['gap_atr']:+.1f} ATR"
    pmv = "-" if r.get("pm_vol_pct_adv") is None else f"{r['pm_vol_pct_adv']:.1f}% of avg day"
    wall = f"<div class='muted'>{html.escape(r['wall'])}</div>" if r.get("wall") else ""
    return (f"<div class='card'><div class='top'><b>{html.escape(r['symbol'])}</b> "
            f"<b style='color:{col}'>{r['gap_pct']:+.1f}%</b> <span class='muted'>{atr} · {r['prior_close']:g} → "
            f"{r['last']:g}</span></div><div class='tags'>{''.join(tags)}</div>"
            f"<div class='row'>Pre-market volume {r['pm_volume']:,} ({pmv})</div>"
            f"<div class='row'>Option tape last session: {tape}</div>{wall}</div>")


def render(res: dict) -> str:
    def block(title: str, rows: list[dict]) -> str:
        body = "".join(card(r) for r in rows) or "<p class='muted'>None above the floor.</p>"
        return f"<h2>{title} ({len(rows)})</h2>{body}"

    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Gaps {res.get('day')}</title>
<style>body{{font:15px/1.4 system-ui,sans-serif;margin:12px;max-width:760px;color:#222}}h1{{font-size:20px;margin:0 0 4px}}
h2{{font-size:17px;margin:14px 0 4px}}.muted{{color:{GREY};font-size:13px}}.card{{border:1px solid #e3e5e8;
border-radius:8px;padding:9px;margin:7px 0}}.top{{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}}
.tags{{margin:4px 0}}.tag{{color:#fff;border-radius:10px;padding:1px 8px;font-size:12px;margin-right:4px}}
.row{{font-size:14px}}</style></head><body>
<h1>Morning gaps · {res.get('day')}</h1>
<p class="muted">Last extended-hours price vs the {res.get('prior_session')} close, as of {res.get('asof') or '-'} ET.
ATR = the name's normal daily range (14 days); 1+ ATR is a big gap for that name. {res.get('priced', 0)} of
{res.get('scanned', 0)} names priced ({res.get('no_premarket', 0)} had no pre-market trades). Descriptor only.</p>
{block("Gapping up", res.get("up") or [])}
{block("Gapping down", res.get("down") or [])}
</body></html>"""
