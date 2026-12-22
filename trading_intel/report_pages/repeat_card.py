"""Repeat-trader card (2026-12-22): one row per trader, one dot per day, dot size = lots. House style "Night".

Blue = a usual day, coral = tonight's news. Plain names come from the pattern itself until Mithil names it.
"""
# ruff: noqa: E501  (inline HTML / SVG templates)
from __future__ import annotations

import html
from datetime import date
from pathlib import Path
from typing import Any

from trading_intel.positions import repeat_patterns as RP
from trading_intel.report_pages import fear_kit as K

ROWS, COLUMNS = 8, 25
SHAPE = {"vertical": "spread", "iron": "iron condor", "iron_x": "iron spread", "fly": "butterfly", "ratio": "uneven spread",
         "calendar": "calendar", "diagonal": "diagonal", "roll": "spread roll", "straddle": "straddle", "condor": "condor",
         "call_put": "call and put pair", "collar": "3-leg collar", "ratio_cp": "uneven call and put", "multi": "many-leg trade"}


def when(td: float) -> str:
    if td <= 1:
        return "Next-day"
    if td <= 3:
        return f"{td:.0f}-day"
    if td < 8:
        return "1-week"
    if td < 13:
        return "2-week"
    if td < 18:
        return "3-week"
    return f"{max(1, round(td / 21))}-month"


def plain(slug: str, res: dict[str, Any], own: bool = True, short: bool = False) -> str:
    """'Next-day put spread, 100 wide, about 4% below'."""
    if own and res.get("names", {}).get(slug):
        return res["names"][slug]
    ev = res["patterns"][slug]
    c, e = RP.centre(ev), ev[0]
    cp = {"C": "call", "P": "put"}.get(e["cp"], "")
    shape = (cp + "s") if e["kind"] == "single" else " ".join(x for x in (cp, SHAPE.get(e["kind"], "many-leg trade")) if x)
    shape = f"uneven {cp} spread" if e["kind"] == "ratio" else shape
    wide = f", {round(c['width'] / 5) * 5:.0f} wide" if c["width"] and e["cp"] != "X" else ""
    away = "" if abs(c["otm"]) < 0.5 else f", about {abs(c['otm']):.0f}% " + ({"C": "above", "P": "below"}.get(e["cp"], "away"))
    out = f"{when(c['td'])} {shape}{wide}{away}"
    return out.replace(", ", " ", 1).replace("about ", "") if short and wide else out.replace("about ", "") if short else out


def day_lots(slug: str, res: dict[str, Any]) -> dict[date, int]:
    out: dict[date, int] = {}
    for e in res["patterns"][slug]:
        out[e["date"]] = out.get(e["date"], 0) + e["lots"]
    return out


def clock(m: int) -> str:
    return f"{(m // 60 - 1) % 12 + 1}:{m % 60:02d} {'am' if m < 720 else 'pm'}"


def facts(slug: str, res: dict[str, Any], short: bool = False) -> str:
    """'24 of 25 days, usually 4,300 a day'."""
    lots, sessions = day_lots(slug, res), res["sessions"]
    span = [s for s in sessions[-COLUMNS:] if s >= min(lots)]
    n = len([d for d in lots if d in set(span)])
    how = RP.cadence(sorted(lots), sessions)
    tag = f"{how}, " if how in ("weekly", "monthly", "quarterly") else ""
    v = sorted(lots.values())
    if short:
        return f"{n} of {len(span)} days, {round(v[len(v) // 2], -2):,} a day"
    return f"{tag}{n} of {len(span)} days, usually {round(v[len(v) // 2], -2):,} a day"


def describe(slug: str, res: dict[str, Any]) -> str:
    """The sentence stored in flow_players.description."""
    t = RP.usual_time(res["patterns"][slug])
    out = f"{plain(slug, res, own=False)}. {facts(slug, res)}."
    if t:
        out += f" Usually {clock(t[0])} to {clock(t[1])}."
    for p in res["pairs"]:
        if slug in (p["a"], p["b"]):
            other = p["b"] if slug == p["a"] else p["a"]
            out += f" Trades within minutes of: {plain(other, res, own=False)} ({p['days']} days)."
    return out + " Buy or sell not known from the tape."


def order(res: dict[str, Any]) -> list[str]:
    """Tonight's news first, then by days seen lately."""
    news, last = {a["slug"] for a in res["alerts"] if a["kind"] != "new"}, set(res["sessions"][-COLUMNS:])
    return sorted(res["patterns"], key=lambda s: (s not in news, -len({d for d in day_lots(s, res) if d in last}), s))


def line(a: dict[str, Any], res: dict[str, Any]) -> str:
    who = plain(a["slug"], res)
    if a["kind"] == "new":
        return f"**New:** {who}. {facts(a['slug'], res)}. `{a['slug']}`"
    if a["kind"] == "roll":
        return (f"**Rolled:** {who} moved its short strike {a['from']:,.0f} → {a['to']:,.0f}, {a['lots']:,} lots at "
                f"{a['at']:%H:%M}. It had opened {a['opened_lots']:,} on {a['opened']:%m/%d}.")
    if a["kind"] == "size":
        return f"**Much bigger than usual:** {who}, {a['lots']:,} lots against {a['usual']:,}."
    return f"**Stopped:** {who}. It traded almost every day, last on {a['last']:%m/%d}."


def headline(res: dict[str, Any]) -> str:
    kinds = [a["kind"] for a in res["alerts"]]
    if "roll" in kinds:
        return "A repeat trader {moved its strike} today"
    if "stopped" in kinds:
        return "A daily trader {has stopped}"
    if "size" in kinds:
        return "A repeat trader came {much bigger} today"
    n = len(res["new"])
    if n:
        return f"[{n} new repeat trader{'s' if n > 1 else ''}] in SPX options"
    return f"[{len(res['patterns'])} repeat traders] in SPX options"


def message(res: dict[str, Any]) -> str:
    old = [a for a in res["alerts"] if a["kind"] != "new"]
    new = sorted((a for a in res["alerts"] if a["kind"] == "new"),
                 key=lambda a: -len(day_lots(a["slug"], res)))
    out = [f"**SPX repeat traders, {res['sessions'][-1]:%a %m/%d}**", *(line(a, res) for a in old + new[:5])]
    if len(new) > 5:
        out.append(f"and {len(new) - 5} more new ones (ask Claude for the list)")
    if res["pairs"] and res["new"]:
        p = res["pairs"][0]
        out.append(f"**Trade together:** {plain(p['a'], res)} and {plain(p['b'], res)}, minutes apart on {p['days']} days.")
    if new:
        out.append("Tell Claude a name for any of them and it will stick.")
    return "\n".join(out)


def grid(res: dict[str, Any]) -> str:
    days = res["sessions"][-COLUMNS:]
    x0, step, row = 14.0, (K.W - 28) / COLUMNS, 97
    news = {a["slug"] for a in res["alerts"] if a["kind"] != "new"}
    out = []
    for i, slug in enumerate(order(res)[:ROWS]):
        y, lots = i * row, day_lots(slug, res)
        ref = sorted(lots.values())[len(lots) // 2]
        name, fact = plain(slug, res, short=True), facts(slug, res, short=True)
        while K.wide(name, 28) + K.wide(fact, 24) > K.W - 6 and len(name) > 20:
            name = name[:-2].rstrip(" ,…") + "…"
        out.append(K.txt(0, y + 27, html.escape(name), 28, K.INK, 700))
        out.append(K.txt(K.W, y + 27, html.escape(fact), 24, K.MUT, 500, "end"))
        out.append(K.seg(0, y + 62, K.W, y + 62, K.GRID, 2))
        for j, d in enumerate(days):
            if d not in lots:
                continue
            r = min(18.0, max(6.0, 11 * (lots[d] / ref) ** 0.5))
            out.append(K.dot(x0 + step * (j + 0.5), y + 62, r, K.HOT if slug in news and d == days[-1] else K.CALM, K.PAPER, 2))
    y = min(len(res["patterns"]), ROWS) * row + 22
    for j in {0, len(days) // 2, len(days) - 1}:
        out.append(K.txt(x0 + step * (j + 0.5), y, f"{days[j]:%b} {days[j].day}", 24, K.MUT, 500,
                         "start" if j == 0 else "end" if j == len(days) - 1 else "middle"))
    return K.svg(K.W, y + 10, "".join(out), "Days each repeat trader was seen")


def takeaway(res: dict[str, Any]) -> str:
    r = [a for a in res["alerts"] if a["kind"] == "roll"]
    if r:
        end = [a for a in r if a["slug"] == r[0]["slug"] and a["expiry"] == r[0]["expiry"]][-1]
        side, how = ("call", "buy") if r[0]["cp"] == "C" else ("put", "sell")
        return K.take("Why it matters:", f"when a {side} seller moves {r[0]['from']:,.0f} to {end['to']:,.0f}, dealers usually {how} futures at that moment.")
    if res["pairs"]:
        p = res["pairs"][0]
        return K.take("Trade together:", f"{html.escape(plain(p['a'], res))} and {html.escape(plain(p['b'], res)[0].lower() + plain(p['b'], res)[1:])}, minutes apart on {p['days']} days.")
    return K.take("How to read it:", "a full row is a program that comes back whatever the market does.")


def card_html(res: dict[str, Any]) -> str:
    c = res["check"]
    luck = c["spread"]["chance"] + c["single"]["chance"]
    body = K.h1(headline(res)) + K.para("Each dot is a day it traded. Bigger dot = more lots than its usual day.", 27) + grid(res) + takeaway(res)
    src = f"{len(res['patterns'])} found in {len(res['sessions'])} days of tape; about {luck:.0f} could be chance. Buy or sell not known."
    return K.card("SPX repeat traders", f"{res['sessions'][-1]:%a %b} {res['sessions'][-1].day}", body, src, 1, 1, gap=20)


def write_card(res: dict[str, Any], out_dir: Path) -> list[Path]:
    return K.shoot([(f"repeat_traders_{res['sessions'][-1]}", card_html(res))], out_dir)[0]
