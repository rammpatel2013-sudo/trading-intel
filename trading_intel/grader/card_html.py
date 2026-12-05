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

# Chart classes used by grader/card_svg.py, scoped to .gch so they live alongside the shared kit (2026-12-04).
SVG_CSS = """
.gch{--fg:#151515;--mut:#4a4a4a;--grid:#e4e4e4;--va:rgba(55,138,221,.09);--pk:rgba(216,90,48,.13);--bg:#fbfaf7;
background:#fbfaf7;color:#151515;border-radius:8px;padding:4px;margin:4px 0}
.gch svg{overflow:hidden}.gch svg text{font:12px -apple-system,Segoe UI,Roboto,Arial,sans-serif}
.gch svg text.lab,.gch svg text.lvl,.gch svg text.ax,.gch svg text.val,.gch svg text.now,.gch svg text.sub,
.gch svg text.ttl{fill:var(--fg)}.gch svg .ttl{font-size:14px;font-weight:700}.gch svg .sub{font-size:12px;
font-weight:600}.gch svg .ax{font-size:11px;fill:var(--mut)}.gch svg .lvl{font-size:12px;paint-order:stroke;
stroke:var(--bg);stroke-width:4px;stroke-linejoin:round}.gch svg .val,.gch svg .now{font-size:12px;font-weight:600}
.gch svg .grid{stroke:var(--grid)}.gch svg .axis{stroke:var(--mut);stroke-width:1}.gch svg .spot{stroke:var(--fg);
stroke-dasharray:2 3}.gch svg .va{fill:var(--va)}.gch svg .pk{fill:var(--pk)}.gch svg .vp{fill:#85B7EB}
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
    from trading_intel import report_style as rs

    kind = "Debit (you pay)" if g["debit"] else "Credit (you collect)"
    flat, down, up = g["odds"]["flat"], g["odds"]["down"], g["odds"]["up"]
    rows = [
        ("Trade", f"{g['name']} · {g['expiry']}"),
        (kind, f"{_pts(abs(g['entry']))} a share ({g['entry_src']})"),
        ("Break-even", " / ".join(f"{b:g}" for b in g["breakevens"]) or "-"),
        ("Take profit", f"{_pts(abs(g['exit_take']))} ({'+' if g['debit'] else ''}50%)"),
        ("Stop", _pts(abs(g["exit_stop"]))),
        ("Size", f"{g['lots']} lots · stop costs {_usd(g['dollars_at_risk'])} · target pays "
                 f"{_usd(g['dollars_target'])}"),
        ("No-stop worst", "NO LIMIT" if g["undefined_risk"] else _usd(g["max_loss"] * 100 * g["lots"])),
        ("Avg per lot", f"{_usd(flat['avg_pl_dollars'])} (simulated, with these exits)"),
    ]
    tiles = (f'<div class="minis">'
             f'<div class="mini"><div class="t">Most it can make, 1 lot</div><div class="v" style="color:var(--g)">'
             f'{_e(_usd(g["max_gain"] * 100))}</div></div>'
             f'<div class="mini"><div class="t">Most it can lose, 1 lot</div><div class="v" style="color:var(--r)">'
             f'{"NO LIMIT" if g["undefined_risk"] else _e(_usd(g["max_loss"] * 100))}</div></div></div>')
    odds = rs.hbars([("Flat", flat["target_first"] * 100, "g" if flat["target_first"] >= .5 else "a",
                      f'{flat["target_first"]*100:.0f}%'),
                     ("Drifts down", down["target_first"] * 100, "g" if down["target_first"] >= .5 else "a",
                      f'{down["target_first"]*100:.0f}%'),
                     ("Drifts up", up["target_first"] * 100, "g" if up["target_first"] >= .5 else "a",
                      f'{up["target_first"]*100:.0f}%')], ref=50, ref_label="50%", lab_w=80)
    return tiles + '<p class="cap" style="margin:8px 0 2px">Hits target before stop</p>' + odds + rs.kv(rows)


def _parts(g: dict[str, Any]) -> str:
    from trading_intel import report_style as rs

    bars = rs.hbars([(f'{p["name"]} ({p["weight"]})', float(p["score"]),
                      "g" if p["score"] >= 7 else "a" if p["score"] >= 5 else "r", f'{p["score"]:g}')
                     for p in g["parts"]], lab_w=130)
    why = rs.rows(("•", "n", str(p["name"]), str(p["why"])) for p in g["parts"])
    return bars + rs.details("Why each part scored that", why)


def _ranking(ranked: list[dict[str, Any]]) -> str:
    from trading_intel import report_style as rs

    lc = {"A": "g", "B": "g", "C": "a"}
    rws = rs.rows((f'{g["letter"]}', lc.get(g["letter"], "r"), f'{g["name"]} · {g["total"]:.0f}',
                   f'{g["family"]} · cost {_pts(g["entry"])} · target first '
                   f'{g["odds"]["flat"]["target_first"]*100:.0f}% · avg {_usd(g["odds"]["flat"]["avg_pl_dollars"])}'
                   f'/lot · {g["lots"] or "-"} lots') for g in ranked)
    fams = rs.rows(("•", "n", str(k), str(v)) for k, v in FAMILY_WHY.items())
    return rs.section("Best trades, ranked", "Cost below zero = you collect a credit. Trades whose simulated "
                      "average is a loss are listed after the rest.", rws + rs.details("What each family is", fams))


def _charts(ctx: Context, g: dict[str, Any]) -> str:
    from trading_intel import report_style as rs

    lv, prof, s = ctx.levels, ctx.profile, ctx.mi.spot
    va = (prof.val, prof.vah) if prof else None
    first, rest = [], []
    spec = [("4h", 40, "4-hour"), ("d", 70, "Daily"), ("w", 52, "Weekly")]
    for i, (k, n, name) in enumerate([x for x in spec if x[0] in ctx.frames]):
        full = i == 0
        svg = (cs.ladder(ctx.frames[k], lv, n=n, spot=s, title=f"{name} · lean {_sg(ctx.by_tf[k])}",
                         full=full, vp=(prof.bins, prof.vol) if (prof and full) else None,
                         gamma=(ctx.mi.gamma_grid, ctx.mi.gamma_vals) if full else None,
                         payoff=(g["payoff"]["grid"], g["payoff"]["pl"]) if full else None,
                         pocket=ctx.pocket if full else None, value_area=va if full else None,
                         height=430 if full else 330) + cs.osc(ctx.frames[k], n=n, full=full))
        (first if full else rest).append(f'<div class="gch">{svg}</div>')
    key = ("Orange EMA8 · blue EMA21 · grey dashed SMA50 · blue band = value area · orange band = thin volume, price "
           "can move fast · purple = dealer gamma (right of its line calms moves) · green = trade P/L at expiry.")
    body = f"<style>{SVG_CSS}</style>" + "".join(first) + rs.details("Other time frames", "".join(rest))
    return rs.section("The price picture", key, body)


def render(ctx: Context, g: dict[str, Any], ranked: list[dict[str, Any]] | None = None) -> str:
    """2026-12-04: the standard report look (trading_intel/report_style.py)."""
    from trading_intel import report_style as rs

    sm = summary(ctx)
    lean = sm["lean"]["blended"]
    lean_w = "leaning up" if lean > 0.15 else "leaning down" if lean < -0.15 else "no clear lean"
    iv, rv = sm["iv_atm"], ((sm["rv20"] or 0) + (sm["rv60"] or 0)) / (2 if sm["rv60"] else 1)
    gex = sm["net_gex"]
    tone = {"A": ("Grade A", "g"), "B": ("Grade B", "g"), "C": ("Grade C", "a")}.get(g["letter"],
                                                                                    (f'Grade {g["letter"]}', "r"))
    tiles = [(f'{g["letter"]} {g["total"]:.0f}', "grade / 100"), (f'{sm["spot"]:g}', "price"),
             (f'{sm["days"]}d', f'to {sm["expiry"]}'), (f'{iv*100:.0f}/{rv*100:.0f}', "IV / realised %")]
    hero = rs.hero(f'{sm["symbol"]} · {sm["asof"]} ET', f'{sm["symbol"]} {g["name"]}', tiles, tone)
    reads = [("▲" if lean > 0.15 else "▼" if lean < -0.15 else "•", "g" if lean > 0.15 else "r" if lean < -0.15
              else "n", f"Price {lean_w}", f"4H {_sg(sm['lean'].get('4h', 0))} · daily {_sg(sm['lean']['d'])} · "
              f"weekly {_sg(sm['lean']['w'])}"),
             ("•", "g" if iv < rv else "a", f"Options look {'cheap' if iv < rv else 'rich'}",
              f"price {iv*100:.0f}% yearly moves; the stock moves {rv*100:.0f}%")]
    if gex is not None:
        reads.append(("•", "r" if gex < 0 else "g", "Dealer gamma " + ("negative - moves can speed up" if gex < 0
                      else "positive - moves tend to calm"),
                      f"{_rank(sm['net_gex_pct'])} of the last 120 days" if sm["net_gex_pct"] is not None else ""))
    if sm["earnings"]:
        reads.append(("!", "a", f"Earnings on {sm['earnings']}", "inside this trade"))
    secs = [rs.section("The read", "", rs.rows(reads))]
    if ranked:
        secs.append(_ranking(ranked))
    secs += [rs.section("Top pick" if ranked else "The trade", "", _trade_box(g)),
             rs.section("Why this grade", "Each part scored 0-10; green 7+, amber 5-7, red below 5.", _parts(g)),
             _charts(ctx, g)]
    foot = ("Grades describe the setup; they are not a signal or advice. Simulated odds use the stock's own realised "
            "moves with fat tails; prices from the latest chain snapshot. Sources: "
            + _e("; ".join(f"{k}: {v}" for k, v in sm["sources"].items())))
    return rs.page(f'{sm["symbol"]} trade grade', hero, secs, foot)
