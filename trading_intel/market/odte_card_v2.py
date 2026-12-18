"""odte_card_v2.py - created 2026-12-04. The SPX 0DTE card in the standard report look (trading_intel/report_style.py).

Mithil 12/04: "do for all. standard format" + "no need for too big font, just good visual so it should not take long
to read or see trend". Same numbers as before (trading_intel.market.odte_card.build_odte_card); the to-scale price map
keeps its own grammar (map_svg) inside a light box so it reads the same in dark mode. Order: verdict + numbers ->
the map -> how it closes (one bar) -> if/then -> overnight / since 08:35 -> checks; sources folded. The old page stays
in odte_card_render.render (the daily brief's old body and the tests still use it). Descriptor only (rule 4).
"""

from __future__ import annotations

import html
import re
from datetime import date
from typing import Any

from trading_intel import report_style as rs
from trading_intel.market.odte_card_render import checks_html, map_svg, overnight_rows

_TONE = {"neg": "r", "pos": "g", "mid": "a"}
_VERDICT = {"neg": "Dealers short gamma - moves feed themselves",
            "pos": "Dealers long gamma - moves get damped",
            "mid": "Between the switches - mixed hedging"}


def _small_map(c: dict[str, Any]) -> str:
    """The card's map with its type one notch smaller (labels were placed for 15/14 px, so smaller text still fits)."""
    svg = map_svg(c)
    for big, small in (('font-size="15"', 'font-size="13"'), ('font-size="14"', 'font-size="12"'),
                       ('font-size="13"', 'font-size="12"')):
        svg = svg.replace(big, small)
    return f'<div class="mapbox">{svg}</div>'


def _hero(c: dict[str, Any]) -> str:
    sess = date.fromisoformat(c["session"])
    key = (c.get("regime") or {}).get("key", "mid")
    s, sw, prev = c.get("centre"), c.get("switch_0dte"), c.get("prior_close")
    gap = f"{rs.num(s - sw, 0, True)} pts" if s and sw else ""
    tiles = [(rs.num(s), f"SPX forward · {rs.num((s / prev - 1) * 100, 1, True)}%" if s and prev else "SPX forward"),
             (rs.num(sw), f"0DTE flip · {gap}"),
             (rs.num(c.get("board_switch")), "board flip"),
             (f"±{rs.num(c.get('straddle'))}", "straddle (pts)")]
    pill = (c.get("regime") or {}).get("line", "").split(" · ")[1:2]
    tone = (pill[0].capitalize(), _TONE.get(key, "n")) if pill else None
    return rs.hero(f"SPX 0DTE · {c.get('label') or f'{sess:%a %m/%d}'}", _VERDICT.get(key, ""), tiles, tone)


def _closes(c: dict[str, Any]) -> str:
    tw = c["three_ways"]
    lo, hi = tw["edges"]
    bar = rs.stack([(tw["break"], "r", f"▼ {tw['break']:.0f}%"), (tw["range"], "n", f"◆ {tw['range']:.0f}%"),
                    (tw["pop"], "g", f"▲ {tw['pop']:.0f}%")])
    legend = rs.chips([(f"under {rs.num(lo)}", "r"), (f"{rs.num(lo)} – {rs.num(hi)}", "n"), (f"over {rs.num(hi)}", "g")])
    return rs.section("How it closes", "From option prices (risk-neutral), not a forecast.", bar + legend)


def _if_then(c: dict[str, Any]) -> str:
    pl = c.get("plan") or {}
    if (pl.get("ours") or {}).get("found"):   # 2026-12-17: Today's plan (ours beside Doc's) replaces the box
        from trading_intel.synthesis.day_plan import plan_html

        return plan_html(pl["ours"], pl.get("doc"))
    icon = {"up": ("▲", "g"), "down": ("▼", "r"), "range": ("◆", "n")}
    items = [(*icon.get(x.get("icon"), ("•", "n")), str(x.get("if") or ""), str(x.get("then") or ""))
             for x in c.get("if_then") or []]
    return rs.section("If / then", "", rs.rows(items))


def _changes(c: dict[str, Any]) -> str:
    rows = list(overnight_rows(c))
    names = {"forward": "Price", "straddle": "Straddle ±", "switch_0dte": "0DTE flip", "board_switch": "Board flip",
             "pop": "Pop odds %", "break": "Break odds %"}
    since = [(names.get(k, k), f"{rs.num(a)} → <b>{rs.num(b)}</b>" + (f" ({rs.num(d, 1, True)})" if d is not None else ""))
             for k, (a, b, d) in (c.get("since_morning") or {}).items()]
    body = (rs.kv(since) + ('<div style="height:6px"></div>' if since else "")) + rs.kv(rows)
    return rs.section("What changed", "Since 08:35 (live refresh) and overnight." if since else "Overnight, 08:35 vs 08:35.",
                      body)


def _checks(c: dict[str, Any]) -> str:
    raw = checks_html(c)
    ok = raw.startswith('<div class="ok">')
    text = html.unescape(re.sub(r"<[^>]+>", "", raw)).replace("Check:", "").strip()
    text = text[:1].upper() + text[1:]
    src = "".join(f"<div><b>{html.escape(k.replace('_', ' '))}</b>: {html.escape(str(v))}</div>"
                  for k, v in (c.get("sources") or {}).items())
    body = (f'<div class="card"><span class="dot {"g" if ok else "a"}"></span>{html.escape(text)}</div>'
            + rs.details("Where each number comes from", f'<div class="card">{src}</div>' if src else ""))
    return rs.section("Checks", "", body)


def render_v2(c: dict[str, Any]) -> str:
    """The standalone phone page (Telegram document)."""
    if not c.get("found"):
        return rs.page("SPX 0DTE", rs.hero("SPX 0DTE", "No book for this session yet", ()), [])
    lv = (c.get("levels") or {})
    cap_ = "Line = forward. Spine colour = hedging regime (rust short gamma, amber between, teal long gamma). " \
           "Middle rail = close odds; brackets = 80% / 50% close ranges."
    if lv.get("air_pockets"):
        cap_ += " Dashed box = little open interest (price can travel fast)."
    foot = (f"Dealer side assumed: {html.escape(str(c.get('dealer_sign') or ''))} - a read from open interest, not "
            f"cleared positions. Provisional: rebuilt on the next book. Descriptor, not a signal.")
    return rs.page(f"SPX 0DTE {c['session']}", _hero(c),
                   [rs.section("The map", cap_, _small_map(c)), _closes(c), _if_then(c), _changes(c), _checks(c)],
                   foot)
