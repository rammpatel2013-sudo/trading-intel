"""Stage cards (2026-12-22, Mithil: index first, then sector, then theme; a stage reminder on the picture; the ten
strength questions in his order). Three 1080 x 1350 pictures in the house style, blue = up, coral = weakening:

1 What is strength 0 to 10?   2 Which way is it moving?   3 Strong or weak, rising or fading?

The words describe, they do not tell him to buy or avoid: on three years of weekly data neither the direction rule
nor the stage said which funds would beat the S&P 500 over the next 4 weeks (commit message, 2026-12-22).
"""
# ruff: noqa: E501  (inline HTML / SVG templates)
from __future__ import annotations

import html
from datetime import date
from pathlib import Path
from typing import Any

from trading_intel.equity import stage_cards as SC
from trading_intel.report_pages import fear_kit as K

STAGES = ((1, "Base", "Going sideways"), (2, "Up", "Rising"), (3, "Top", "Stalling"), (4, "Down", "Falling"))
TONE = {1: K.MUT, 2: K.CALM, 3: K.MUT, 4: K.HOT}
FILL = {1: K.HEAD, 2: K.SKY, 3: K.HEAD, 4: K.ROSE}
WAY = {"up": K.CALM, "down": K.HOT, "steady": K.MUT}
# position in sata.CHECKS_W -> plain question; the order is Mithil's (8, 10, 4, 3, 1, 2, 5, 6, 7, 9)
QUESTIONS = ((8, "Highest weekly close in 13 weeks?"), (10, "Within 15% of its 1-year high?"),
             (4, "10-week average rising?"), (3, "10-week above 30-week average?"), (1, "Price above its 30-week average?"),
             (2, "30-week average rising?"), (5, "Price above its 40-week average?"), (6, "Beating the S&P 500?"),
             (7, "Beating it by more than a month ago?"), (9, "More volume in up weeks than down?"))
GATE = {"green": "Safe-to-buy gate is green.", "amber": "Safe-to-buy gate is amber.", "red": "Safe-to-buy gate is red."}


def e(s: object) -> str:
    return html.escape(str(s))


def day(iso: str | None) -> str:
    if not iso:
        return ""
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}"


def box(n: int, z: int = 34) -> str:
    return (f'<span style="display: inline-flex; flex: none; width: {z}px; height: {z}px; border-radius: 8px; align-items: center; justify-content: center; '
            f'background: {TONE.get(n, K.MUT)}; color: {K.ON}; font-size: {round(z * .68)}px; font-weight: 800">{n or "?"}</span>')


def reminder() -> str:
    ends = {1: (4, 40, 68, 40), 2: (6, 54, 66, 10), 3: (4, 18, 68, 18), 4: (6, 10, 66, 54)}
    out = ""
    for n, name, what in STAGES:
        x, y, x2, y2 = ends[n]
        pic = K.svg(74, 60, K.arrow(x, y, x2 - x, y2 - y, TONE[n]), name)
        out += (f'<div style="background: {FILL[n]}; height: 108px; box-sizing: border-box; padding: 8px 12px; display: flex; flex-direction: column; justify-content: space-between">'
                f'<div style="display: flex; justify-content: space-between; align-items: center"><b style="font-size: 29px; color: {TONE[n] if n in (2, 4) else K.INK}">{n} {name}</b>{pic}</div>'
                f'<span style="font-size: 25px; font-weight: 600; color: {K.INK}">{what}</span></div>')
    return f'<div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px">{out}</div>'


# ---------------------------------------------------------------- card 2
ROW, X0, STEP = 34, 298, 56


def slider(lines: list[SC.Line]) -> str:
    out = []
    for i, x in enumerate(lines):
        y, c = i * ROW + ROW / 2, WAY[x.way]
        a, b = X0 + x.was * STEP, X0 + x.now * STEP
        out.append(K.rect(0, y - 16, 32, 32, TONE.get(x.stage, K.MUT), 7) + K.txt(16, y + 8, x.stage, 22, K.ON, 800, "middle"))
        out.append(K.txt(50, y + 10, e(x.name), 29, K.INK if x.way == "steady" else c, 700))
        out.append(K.seg(X0, y, X0 + 10 * STEP, y, K.GRID, 6))
        if x.change:
            out.append(K.seg(a, y, b, y, c, 12) + K.dot(a, y, 10, K.PAPER, c, 5))
        out.append(K.dot(b, y, 17, c, c, 0) + K.txt(b, y + 9, x.now, 25, K.ON, 800, "middle"))
        out.append(K.txt(K.W, y + 10, f"{x.change:+d}".replace("-", "−") if x.change else "0", 28, c, 700, "end"))
    return K.svg(K.W, len(lines) * ROW, "".join(out), "Strength four weeks ago and now")


def tally(lines: list[SC.Line], lead: str = "") -> str:
    n = SC.count(lines)
    if not n["up"] and not n["down"]:
        return f'<span style="color: {K.INK}">{lead}no real move</span>'
    parts = [f'<span style="color: {K.CALM}">{n["up"]} up</span>', f'<span style="color: {K.HOT}">{n["down"]} weakening</span>']
    return f'<span style="color: {K.INK}">{lead}{" · ".join(p for p, k in zip(parts, ("up", "down"), strict=True) if n[k])}</span>'


def bar(name: str, right: str) -> str:
    return (f'<div style="display: flex; justify-content: space-between; align-items: center; height: 37px; padding: 0 12px; background: {K.HEAD}; '
            f'font-size: 26px; font-weight: 800"><span style="color: {K.GOLD}">{name}</span>{right}</div>')


def headline(b: dict[str, Any]) -> str:
    """Indexes first (they decide the tone), then how wide the move is underneath."""
    big = [x for x in b["index"] if x.sym != "RSP"]
    n = SC.count(big)
    falling = sum(x.stage == 4 for x in big)
    if n["up"] > n["down"]:
        first = "[Indexes are improving.]"
    elif n["down"] > n["up"]:
        first = "{Indexes are weakening.}"
    elif falling > len(big) / 2:
        first = "{Indexes stuck in Stage 4.}"
    elif sum(x.stage == 2 for x in big) > len(big) / 2:
        first = "[Indexes holding Stage 2.]"
    else:
        first = "Indexes are steady."
    t = SC.count(b["themes"])
    more = t["up"] >= t["down"]
    return f"{first} " + (f"[{t['up']} themes up.]" if more else f"{{{t['down']} themes weakening.}}")


def direction_card(b: dict[str, Any]) -> str:
    ticks = "".join(K.txt(X0 + v * STEP, 22, v, 24, K.MUT, 600, "middle") for v in (0, 2, 4, 6, 8, 10))
    scale = K.svg(K.W, 28, K.txt(0, 22, "Stage now", 24, K.MUT, 600) + ticks + K.txt(K.W, 22, "4 wks", 24, K.MUT, 600, "end"), "Strength 0 to 10")
    pin = [b["pin"]] if b["pin"] else []
    line = f'<div style="height: 2px; background: {K.GRID}"></div>'
    body = K.h1(headline(b)) + reminder() + (
        f'<div style="display: flex; flex-direction: column; gap: 3px">{scale}'
        + bar("INDEX", tally(b["index"])) + slider(b["index"]) + bar("SECTOR", tally(b["sector"])) + slider(b["sector"])
        + bar(f"THEME: {len(b['top'])} strongest, {len(b['movers'])} big movers" + (", chips" if pin else ""), tally(b["themes"], f"all {len(b['themes'])}: "))
        + slider(b["top"]) + line + slider([*b["movers"], *pin]) + "</div>")
    src = f"Strength 0 to 10: open dot = {day(b['since'])}, full dot = now. A stage change sets the colour first."
    return K.card("Which way is it moving?", f"Stage direction · {day(b['asof'])} close", body, src, 1, 1, gap=8)


# ---------------------------------------------------------------- card 3
CELLS = (("up", True, "↑ Strong + rising", "The leaders"), ("up", False, "↑ Weak + rising", "Early turns"),
         ("steady", True, "→ Strong + steady", "Holding up"), ("steady", False, "→ Weak + steady", "Stuck"),
         ("down", True, "↓ Strong + fading", "Leaders getting tired"), ("down", False, "↓ Weak + fading", "Breaking down"))


def cell(way: str, title: str, what: str, lines: list[SC.Line], strong: bool) -> str:
    c = {"up": K.CALM, "down": K.HOT, "steady": K.INK}[way]
    f = {"up": K.SKY if strong else K.HEAD, "down": K.ROSE, "steady": K.HEAD}[way]
    rows = "".join(
        f'<div style="display: flex; align-items: center; gap: 10px; font-size: 28px; font-weight: 700; white-space: nowrap; color: {K.INK}">{box(x.stage)}<span>{e(x.name)}</span>'
        f'<span style="margin-left: auto; color: {K.MUT}; font-weight: 600">{x.was}→<b style="color: {K.INK}">{x.now}</b></span></div>' for x in lines)
    return (f'<div style="background: {f}; border-top: 8px solid {c}; padding: 8px 16px 10px; min-height: 120px; box-sizing: border-box; display: flex; flex-direction: column; gap: 4px">'
            f'<div style="font-size: 29px; font-weight: 800; color: {c}">{title}</div><div style="font-size: 26px; font-weight: 600; color: {K.INK}; margin-top: -4px">{what}</div>'
            + (rows or f'<div style="font-size: 27px; color: {K.MUT}">None this week</div>') + "</div>")


def boxes_card(b: dict[str, Any], gate: str | None) -> str:
    all_ = SC.shown(b)
    body = K.h1("[Top left leads.] {Bottom right lags.}") + (
        '<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px">'
        + "".join(cell(w, t, d, [x for x in all_ if x.way == w and x.strong == s], s) for w, s, t, d in CELLS) + "</div>")
    body += K.take(GATE.get(gate or "", "Safe-to-buy gate: not known."), "A map: it did not predict winners.")
    src = f"Small box = stage. Strength {day(b['since'])} → now. Strong = {SC.STRONG} or more."
    return K.card("Strong or weak, rising or fading?", f"Stage boxes · {day(b['asof'])} close", body, src, 1, 1, gap=14).replace("font-size: 54px", "font-size: 50px", 1)


# ---------------------------------------------------------------- card 1
def strength_card(b: dict[str, Any]) -> str:
    """The ten questions, answered for tonight's strongest sector next to the S&P 500."""
    spx = next(x for x in b["index"] if x.sym == "SPY")
    best = max(b["sector"], key=lambda x: (x.now, -x.rank))
    pair = [best, spx]
    scale = "".join(f'<div style="flex: 1; height: 56px; background: {K.HOT if i < 4 else K.MUT if i < SC.STRONG else K.CALM}; display: flex; align-items: center; justify-content: center; font-size: 30px; font-weight: 800; color: {K.ON}">{i}</div>' for i in range(11))
    words = (f'<div style="display: flex; font-size: 28px; font-weight: 800; margin-top: 6px"><span style="flex: 4; color: {K.HOT}">0 to 3 weak</span>'
             f'<span style="flex: 2; color: {K.MUT}">4, 5 so-so</span><span style="flex: 5; color: {K.CALM}; text-align: right">6 to 10 strong</span></div>')
    cols = "display: grid; grid-template-columns: 52px 1fr 168px 150px; align-items: center"
    top = "".join(f'<span style="text-align: center; font-size: 27px; font-weight: 800; color: {K.INK}">{e(x.name)}<br><span style="font-size: 42px; color: {K.CALM if x.strong else K.HOT if x.now < 4 else K.MUT}">{x.now}</span></span>' for x in pair)
    rows = ""
    for i, (pos, q) in enumerate(QUESTIONS, 1):
        ans = ""
        for x in pair:
            c = b["checks"].get(x.sym) or []
            ok = c[pos - 1] if len(c) == 10 else None
            ans += f'<span style="text-align: center; font-size: 29px; font-weight: 800; color: {K.MUT if ok is None else K.CALM if ok else K.HOT}">{"-" if ok is None else "✓ Yes" if ok else "✕ No"}</span>'
        rows += f'<div style="{cols}; height: 61px; background: {K.HEAD}; color: {K.INK}"><b style="font-size: 27px; color: {K.MUT}; text-align: center">{i}</b><span style="font-size: 29px; font-weight: 600">{e(q)}</span>{ans}</div>'
    body = (K.h1("[10 yes / no questions.] 1 point per yes.") + f'<div><div style="display: flex; gap: 4px">{scale}</div>{words}</div>'
            + f'<div style="{cols}"><span></span><span style="font-size: 26px; color: {K.MUT}">{day(b["asof"])}, weekly chart</span>{top}</div>'
            + f'<div style="display: flex; flex-direction: column; gap: 4px">{rows}</div>'
            + K.take("Stage = where it is. Strength = how healthy it is.", "A stage only changes when the strength fits."))
    return K.card("What is strength 0 to 10?", "How to read it", body, "Our own score. The S&amp;P is always No on 8 and 9 (it can’t beat itself), so its top is 8.", 1, 1, gap=12)


def write_cards(b: dict[str, Any], gate: str | None, out_dir: Path, *, explain: bool = False) -> tuple[list[Path], list[str]]:
    pages = [(f"stage_direction_{b['asof']}", direction_card(b)), (f"stage_boxes_{b['asof']}", boxes_card(b, gate))]
    if explain:
        pages.insert(0, (f"stage_strength_{b['asof']}", strength_card(b)))
    return K.shoot(pages, out_dir)


def message(b: dict[str, Any], changed: list[tuple[str, int, int]]) -> str:
    """Plain words for the post: indexes, how wide, what changed stage this week, chips."""
    def names(xs: list[SC.Line]) -> str:
        return ", ".join(x.name for x in xs)

    big = [x for x in b["index"] if x.sym != "RSP"]
    where = ", ".join(f"{sum(x.stage == n for x in big)} in Stage {n} ({w.lower()})" for n, _, w in STAGES if any(x.stage == n for x in big))
    s, t = SC.count(b["sector"]), SC.count(b["themes"])
    up = [x for x in b["sector"] if x.way == "up"]
    out = [f"**Stages, week to {day(b['asof'])}**", f"**Indexes:** {where}.",
           f"**Sectors:** {s['up']} up{' (' + names(up) + ')' if up else ''}, {s['down']} weakening.",
           f"**Themes:** {t['up']} of {len(b['themes'])} up, {t['down']} weakening. Strongest: {names(b['top'])}. Biggest moves: "
           + (", ".join(f"{x.name} {x.was} → {x.now}" for x in b["movers"]) or "none") + "."]
    if changed:
        out.append("**Changed stage this week:** " + ", ".join(f"{n} {a} → {z}" for n, a, z in changed[:8]) + ".")
    chips = next((x for x in b["themes"] if x.sym == SC.PINNED), None)
    if chips:
        out.append(f"**Chips:** Stage {chips.stage}, strength {chips.was} → {chips.now}.")
    out.append("A map of where things are, not a buy or sell signal.")
    return "\n".join(out)
