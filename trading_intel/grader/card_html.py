"""Trade grader - the phone card (2026-12-02). Finished HTML: every number, row and chart is written by Python
(inline SVG), so Telegram's script-free phone preview shows the whole page (phone rule, 2026-11-14).

render(ctx, graded, ranked=None) -> html string
  graded   the trade to show in full (service.grade output)
  ranked   finder output: adds the "best trades" table above the card
"""
from __future__ import annotations

import html
from typing import Any

from trading_intel.grader import card_svg as cs
from trading_intel.grader.finder import FAMILY_WHY
from trading_intel.grader.service import Context, summary

CSS = """
:root{--bg:#fff;--fg:#151515;--mut:#4a4a4a;--line:#d9d9d9;--card:#f4f3ef;--va:rgba(55,138,221,.09);
--pk:rgba(216,90,48,.13);--grid:#e4e4e4}
@media (prefers-color-scheme:dark){:root{--bg:#141414;--fg:#f2f2f2;--mut:#c8c8c8;--line:#3a3a3a;--card:#202020;
--va:rgba(55,138,221,.16);--pk:rgba(216,90,48,.2);--grid:#2e2e2e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.45 -apple-system,
Segoe UI,Roboto,sans-serif}main{max-width:430px;margin:0 auto;padding:12px}
h1{font-size:22px;margin:4px 0}h2{font-size:19px;margin:22px 0 6px}.mut{color:var(--mut)}
.top{display:grid;grid-template-columns:76px minmax(0,1fr);gap:12px;align-items:center}
.badge{width:76px;height:76px;border-radius:14px;display:flex;flex-direction:column;align-items:center;
justify-content:center;font-weight:600}.badge b{font-size:34px;line-height:1}.badge span{font-size:15px}
.gA,.gB{background:#d8f0e6;color:#085041}.gC{background:#faeeda;color:#633806}.gD,.gF{background:#fcebeb;
color:#791f1f}
.box{background:var(--card);border-radius:12px;padding:12px;margin:10px 0}
.kv span{display:block;font-size:15px;color:var(--mut);margin-top:8px}.kv b{display:block}
.part{margin:8px 0}.part .row{display:grid;grid-template-columns:minmax(0,1fr) 34px;gap:8px;font-weight:600}
.bar{height:10px;border-radius:5px;background:var(--line);margin:4px 0}.bar i{display:block;height:10px;
border-radius:5px}.why{font-size:15px;color:var(--mut)}
table{width:100%;border-collapse:collapse;font-size:15px}td,th{padding:6px 4px;border-bottom:1px solid
var(--line);text-align:left;vertical-align:top}th{font-weight:600}
svg text.lab,svg text.lvl,svg text.ax,svg text.val,svg text.now,svg text.sub,svg text.ttl{fill:var(--fg)}
svg .ttl{font-size:17px;font-weight:600}svg .sub{font-size:15px;font-weight:600}svg .ax{font-size:14px;
fill:var(--mut)}svg .lvl{font-size:15px;paint-order:stroke;stroke:var(--bg);stroke-width:4px;
stroke-linejoin:round}svg .val,svg .now{font-size:15px;font-weight:600}svg .grid{stroke:var(--grid)}
svg .axis{stroke:var(--mut);stroke-width:1}svg .spot{stroke:var(--fg);stroke-dasharray:2 3}
svg .va{fill:var(--va)}svg .pk{fill:var(--pk)}svg .vp{fill:#85B7EB}
.key{font-size:15px;color:var(--mut)}.foot{font-size:14px;color:var(--mut);margin-top:20px}
"""


def _e(s: object) -> str:
    return html.escape(str(s), quote=True)


def _usd(x: float) -> str:
    return ("\u2212" if x < 0 else "") + "$" + format(abs(round(x)), ",")


def _rank(p: float) -> str:
    """Percentile rank (0-1) in words: 0.02 -> 'lower than 98%', 0.9 -> 'higher than 90%'."""
    return f"lower than {(1 - p) * 100:.0f}%" if p < 0.5 else f"higher than {p * 100:.0f}%"


def _sg(x: float) -> str:
    return f"{x:+.1f}".replace("-0.0", "+0.0")


def _pts(x: float) -> str:
    return f"{x:,.2f}"


def _bar_color(s: float) -> str:
    return "#1D9E75" if s >= 7 else "#BA7517" if s >= 5 else "#D85A30"


def _trade_box(g: dict[str, Any]) -> str:
    kind = "Debit (you pay)" if g["debit"] else "Credit (you collect)"
    flat, down, up = g["odds"]["flat"], g["odds"]["down"], g["odds"]["up"]
    rows = [
        ("Trade", f"{g['name']} · {g['expiry']}"),
        (kind, f"{_pts(abs(g['entry']))} a share ({g['entry_src']})"),
        ("Most it can make, 1 lot", _usd(g["max_gain"] * 100)),
        ("Most it can lose, 1 lot", "NO LIMIT" if g["undefined_risk"] else _usd(g["max_loss"] * 100)),
        ("Break-even at expiry", " / ".join(f"{b:g}" for b in g["breakevens"]) or "-"),
        ("Take profit at", f"{_pts(abs(g['exit_take']))} ({'+' if g['debit'] else ''}50%)"),
        ("Stop at", _pts(abs(g["exit_stop"]))),
        ("Size for your loss budget", f"{g['lots']} lots · stop costs {_usd(g['dollars_at_risk'])} · "
                                      f"target pays {_usd(g['dollars_target'])}"),
        ("Worst case if the stop is not taken", "NO LIMIT" if g["undefined_risk"] else
         _usd(g["max_loss"] * 100 * g["lots"])),
        ("Hits target before stop", f"{flat['target_first']*100:.0f}% flat · {down['target_first']*100:.0f}% "
                                    f"if it drifts down · {up['target_first']*100:.0f}% if it drifts up"),
        ("Average result per lot", f"{_usd(flat['avg_pl_dollars'])} (simulated, with these exits)"),
    ]
    body = "".join(f"<span>{_e(k)}</span><b>{_e(v)}</b>" for k, v in rows)
    return f'<div class="box"><div class="kv">{body}</div></div>'


def _parts(g: dict[str, Any]) -> str:
    out = []
    for p in g["parts"]:
        out.append(f'<div class="part"><div class="row"><span>{_e(p["name"])} <span class="mut">'
                   f'({p["weight"]})</span></span><span>{p["score"]:g}</span></div>'
                   f'<div class="bar"><i style="width:{p["score"]*10:.0f}%;background:{_bar_color(p["score"])}">'
                   f'</i></div><div class="why">{_e(p["why"])}</div></div>')
    return "".join(out)


def _ranking(ranked: list[dict[str, Any]]) -> str:
    rows = "".join(
        f"<tr><td><b>{g['letter']}</b> {g['total']:.0f}</td><td>{_e(g['name'])}<br><span class=\"mut\">"
        f"{_e(g['family'])} · avg {_usd(g['odds']['flat']['avg_pl_dollars'])}/lot</span></td>"
        f"<td>{_pts(g['entry'])}</td><td>{g['odds']['flat']['target_first']*100:.0f}%</td>"
        f"<td>{g['lots'] or '-'}</td></tr>"
        for g in ranked)
    fams = "".join(f"<li><b>{_e(k)}</b>: {_e(v)}</li>" for k, v in FAMILY_WHY.items())
    return (f"<h2>Best trades, ranked</h2><table><tr><th>Grade</th><th>Trade</th><th>Cost</th>"
            f"<th>Target first</th><th>Lots</th></tr>{rows}</table>"
            f'<ul class="key">{fams}<li>Cost below zero = you collect a credit.</li><li>Trades whose simulated average is a loss are listed after the rest.</li></ul>')


def _charts(ctx: Context, g: dict[str, Any]) -> str:
    lv, prof, s = ctx.levels, ctx.profile, ctx.mi.spot
    va = (prof.val, prof.vah) if prof else None
    out = []
    spec = [("4h", 40, "4-hour"), ("d", 70, "Daily"), ("w", 52, "Weekly")]
    for i, (k, n, name) in enumerate([x for x in spec if x[0] in ctx.frames]):
        full = i == 0
        out.append(cs.ladder(ctx.frames[k], lv, n=n, spot=s, title=f"{name} · lean {_sg(ctx.by_tf[k])}",
                             full=full, vp=(prof.bins, prof.vol) if (prof and full) else None,
                             gamma=(ctx.mi.gamma_grid, ctx.mi.gamma_vals) if full else None,
                             payoff=(g["payoff"]["grid"], g["payoff"]["pl"]) if full else None,
                             pocket=ctx.pocket if full else None, value_area=va if full else None,
                             height=430 if full else 330))
        out.append(cs.osc(ctx.frames[k], n=n, full=full))
    key = ('<p class="key">Orange line EMA8 · blue EMA21 · grey dashed SMA50 · blue band = where most volume '
           'traded (value area) · orange band = thin volume, price can move fast · purple = dealer gamma '
           '(right of its line: dealers calm moves; left: they speed moves up) · green = the trade\'s P/L at '
           'expiry (right of its line = profit).</p>')
    return "<h2>The price picture</h2>" + key + "".join(out)


def render(ctx: Context, g: dict[str, Any], ranked: list[dict[str, Any]] | None = None) -> str:
    sm = summary(ctx)
    lean = sm["lean"]["blended"]
    lean_w = "is leaning up" if lean > 0.15 else "is leaning down" if lean < -0.15 else "has no clear lean"
    iv, rv = sm["iv_atm"], ((sm["rv20"] or 0) + (sm["rv60"] or 0)) / (2 if sm["rv60"] else 1)
    head = (f'<div class="top"><div class="badge g{g["letter"]}"><b>{g["letter"]}</b><span>{g["total"]:.0f}/100'
            f'</span></div><div><h1>{_e(sm["symbol"])} {_e(g["name"])}</h1><div class="mut">{_e(sm["asof"])} ET · '
            f'price {sm["spot"]:g} · expiry {_e(sm["expiry"])} ({sm["days"]} days)</div></div></div>')
    gex = sm["net_gex"]
    reads = [
        f"Price {lean_w} (4H {_sg(sm['lean'].get('4h', 0))}, daily {_sg(sm['lean']['d'])}, weekly "
        f"{_sg(sm['lean']['w'])}).",
        f"Options price {iv*100:.0f}% yearly moves; the stock actually moves {rv*100:.0f}% - options look "
        f"{'cheap' if iv < rv else 'rich'}.",
    ]
    if gex is not None:
        reads.append(f"Dealer gamma is {'negative - moves can speed up' if gex < 0 else 'positive - moves tend to calm'}"
                     + (f" ({_rank(sm['net_gex_pct'])} of the last 120 days)." if sm["net_gex_pct"] is not None
                        else "."))
    if sm["earnings"]:
        reads.append(f"Earnings on {sm['earnings']} - inside this trade.")
    top = f'<div class="box">{"".join(f"<div>{_e(r)}</div>" for r in reads)}</div>'
    foot = ('<p class="foot">Grades describe the setup; they are not a signal or advice. Simulated odds use '
            'the stock\'s own realised moves with fat tails; prices from the latest chain snapshot. Sources: '
            + _e("; ".join(f"{k}: {v}" for k, v in sm["sources"].items())) + "</p>")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{_e(sm["symbol"])} trade grade</title>'
            f"<style>{CSS}</style></head><body><main>{head}{top}"
            f"{_ranking(ranked) if ranked else ''}<h2>{'Top pick' if ranked else 'The trade'}</h2>"
            f"{_trade_box(g)}<h2>Why this grade</h2>{_parts(g)}{_charts(ctx, g)}{foot}</main></body></html>")
