"""Day-loop cards (2026-12-20) - up to five 1080x1350 phone cards for the nightly Discord post.

1 yesterday's plan vs what happened   2 why + the one thing learned   3 rules + knowledge board
4 the next plan                       5 review (day 10 only)
House card style v4 "Night" (claude/house-card-style-20261220.md): dark page, blue = calm / passed, coral = stress /
failed, amber = the takeaway box only, a word beside every colour, text >= 24 px. Pure HTML builders, no scripts; PNGs
through the bottom-watch rasterizer.
"""
# ruff: noqa: E501  (inline HTML / SVG templates)
from __future__ import annotations

import html
from datetime import date
from pathlib import Path
from typing import Any

from trading_intel.strategies.day_loop import REPLAY

PAGE, HEAD, AMBER, TX, MU, LINE = "#101820", "#1C2935", "#FFD166", "#F2F6FA", "#B4C0CC", "#33424F"
BLUE, BLUE_T, CORAL, CORAL_T, GREY_T = "#5CC2FF", "#14303F", "#FF7B7B", "#43222A", "#22303C"
FONT = "Inter,'Segoe UI',Helvetica,Arial,sans-serif"
CSS = f"""*{{box-sizing:border-box;margin:0;padding:0}}body{{width:1080px;height:1350px;background:{PAGE};color:{TX};font-family:{FONT};display:flex;flex-direction:column;font-variant-numeric:tabular-nums}}
.hd{{background:{HEAD};padding:26px 56px 24px}}.hd div{{font-size:26px;font-weight:600;color:{AMBER}}}.hd h1{{font-size:54px;line-height:1.1;font-weight:800;letter-spacing:-1px;color:#fff;margin-top:6px}}
.bd{{padding:24px 56px 0;display:flex;flex-direction:column;gap:20px;flex:1;min-height:0}}.hl{{font-size:45px;line-height:1.15;font-weight:800;letter-spacing:-.8px}}.sub{{font-size:28px;line-height:1.32}}
.g2{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}}.t{{border-top:8px solid var(--c);background:var(--b);padding:14px 22px 16px}}.t .n{{font-size:56px;line-height:1.08;font-weight:800;letter-spacing:-1.5px;color:var(--c)}}.t .l{{font-size:28px;font-weight:700;line-height:1.25}}.t .s{{font-size:26px;line-height:1.3;margin-top:4px}}
.r{{display:grid;grid-template-columns:196px minmax(0,1fr);gap:20px;align-items:center;background:var(--b);border-top:3px solid var(--c);padding:14px 20px}}.r .w{{font-size:30px;font-weight:800;color:var(--c);line-height:1.15}}.r .x{{font-size:27px;line-height:1.3}}
.k{{background:{AMBER};color:{PAGE};padding:18px 26px;font-size:31px;line-height:1.3;font-weight:600;margin-top:auto}}.ft{{padding:14px 56px 20px;display:flex;justify-content:space-between;gap:24px;font-size:24px;line-height:1.25;color:{MU}}}.ft b{{white-space:nowrap}}
.h2{{font-size:32px;font-weight:800;line-height:1.2}}.h2 span{{font-weight:500;color:{MU}}}"""
WORD = {"passed": ("Passed", BLUE, BLUE_T), "failed": ("Failed", CORAL, CORAL_T), "not tested": ("Not tested", MU, GREY_T)}
VERD = {"Keep": (BLUE, BLUE_T), "Review": (CORAL, CORAL_T), "On watch": (MU, GREY_T)}
STAT = {"Works": BLUE, "Fading": CORAL, "No edge": CORAL, "Watching": MU, "Few cases": MU}


def _e(x: Any) -> str:
    return html.escape(str(x))


def _p(x: float) -> str:
    return f"{x:,.0f}"


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a %b} {d.day}"


def _page(res: dict[str, Any], title: str, body: str, foot: str, n: int, of: int) -> str:
    c = res["cycle"]
    tag = f"day {c['day_no']} of {c['of']}" + (" (trial)" if c["trial"] else "") if c["cycle"] else "warm-up"
    return (f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body>'
            f'<div class="hd"><div>SPX daily loop · {_day(res["day"])} · rules {tag}</div><h1>{title}</h1></div>'
            f'<div class="bd">{body}</div><div class="ft"><span>{foot}</span><b>{n} / {of}</b></div></body></html>')


def _tile(num: str, lab: str, txt: str, col: str, bg: str) -> str:
    return f'<div class="t" style="--c:{col};--b:{bg}"><div class="n">{num}</div><div class="l">{lab}</div><div class="s">{txt}</div></div>'


def _row(word: str, txt: str, col: str, bg: str) -> str:
    return f'<div class="r" style="--c:{col};--b:{bg}"><div class="w">{word}</div><div class="x">{txt}</div></div>'


def _t(x: float, y: float, s: str, sz: int = 26, c: str = TX, w: int = 600, a: str = "start") -> str:
    return f'<text x="{x:.0f}" y="{y:.0f}" font-size="{sz}" fill="{c}" font-weight="{w}" text-anchor="{a}">{s}</text>'


def spread(ys: list[float], gap: float, lo: float, hi: float) -> list[float]:
    """Move label heights apart so none overlap (order kept), inside [lo, hi]."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = [min(max(ys[i], lo), hi) for i in order]
    for i in range(1, len(out)):
        out[i] = max(out[i], out[i - 1] + gap)
    if out and out[-1] > hi:
        out[-1] = hi
        for i in range(len(out) - 2, -1, -1):
            out[i] = min(out[i], out[i + 1] - gap)
    res = [0.0] * len(ys)
    for j, i in enumerate(order):
        res[i] = out[j]
    return res


# ---------------------------------------------------------------- card 1
def path_svg(plan: dict[str, Any], bars: list[dict[str, Any]], w: int = 968, h: int = 452) -> str:
    g, f, gt, ft = plan["go"]["price"], plan["floor"]["price"], plan["go_target"]["price"], plan["floor_target"]["price"]
    hi, lo = max(b["h"] for b in bars), min(b["l"] for b in bars)
    lv = [(g, "Go line", BLUE), (f, "Floor", CORAL), (plan["close"], "Prior close", MU)]
    if hi >= g - 0.2 * plan["em"]:
        lv.append((gt, "Up target", BLUE))
    if lo <= f + 0.2 * plan["em"]:
        lv.append((ft, "Down target", CORAL))
    top, bot = max(hi, *(x[0] for x in lv)), min(lo, *(x[0] for x in lv))
    pad = 0.05 * (top - bot)
    top, bot, x1 = top + pad, bot - pad, 676
    y = lambda v: 14 + (top - v) / (top - bot) * (h - 58)  # noqa: E731
    n = max(len(bars), 14)
    x = lambda i: 8 + (i + 0.5) / n * (x1 - 16)  # noqa: E731
    s = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" font-family="{FONT.replace(chr(39), "")}">',
         f'<rect x="0" y="14" width="{x1}" height="{y(g) - 14:.0f}" fill="{BLUE_T}"/>' if y(g) > 14 else "",
         f'<rect x="0" y="{y(f):.0f}" width="{x1}" height="{max(h - 44 - y(f), 0):.0f}" fill="{CORAL_T}"/>']
    ys = spread([y(v) + 9 for v, _, _ in lv], 33, 34, h - 52)
    for (v, lab, c), yl in zip(lv, ys, strict=True):
        dash = "" if lab in ("Go line", "Floor") else ' stroke-dasharray="9 7"'
        s.append(f'<path d="M0 {y(v):.0f}H{x1}L{x1 + 22} {yl - 9:.0f}" fill="none" stroke="{c}" stroke-width="{4 if not dash else 2}"{dash}/>'
                 + _t(x1 + 30, yl, f'<tspan font-weight="800">{_p(v)}</tspan> {lab}', 27, c))
    for i, b in enumerate(bars):
        s.append(f'<path d="M{x(i):.0f} {y(b["h"]):.0f}V{y(b["l"]):.0f}" stroke="{MU}" stroke-width="3"/>')
    s.append('<path d="' + "".join(f'{"L" if i else "M"}{x(i):.0f} {y(b["c"]):.0f}' for i, b in enumerate(bars))
             + f'" fill="none" stroke="{TX}" stroke-width="5" stroke-linejoin="round"/>')
    for i, b in enumerate(bars):
        if b["t"] in ("09:30", "11:00", "13:00", "14:30") or i == len(bars) - 1:
            lab = "close" if i == len(bars) - 1 else {"09:30": "9:30", "11:00": "11", "13:00": "1 PM", "14:30": "2:30"}[b["t"]]
            s.append(_t(x(i), h - 10, lab, 24, MU, 500, "start" if i == 0 else "end" if i == len(bars) - 1 else "middle"))
    return "".join(s) + "</svg>"


def line_text(x: dict[str, Any], plan: dict[str, Any]) -> str:
    if x["id"] == "size":
        said = {"Large": "a bigger day than usual", "Quiet": "a smaller day than usual", "Normal": "nothing on size"}[plan["size"]]
        return f"<b>Size:</b> we said {said}. {_e(x['note'][0].upper() + x['note'][1:])}."
    up = x["id"] == "up"
    ln, tg = (plan["go"], plan["go_target"]) if up else (plan["floor"], plan["floor_target"])
    head = f"<b>{'Over' if up else 'Under'} {_p(ln['price'])} → {_p(tg['price'])}:</b> "
    if x["result"] == "not tested":
        return head + _e(x["note"]) + "."
    return head + f"started {_e(x['at'])} at {_p(x['price'])}, {_e(x['note'])}."


def card_result(res: dict[str, Any], n: int, of: int) -> str:
    m, plan = res["mark"], res["old_plan"]
    k, t = m["n_passed"], m["n_tested"]
    if not t:
        hl = "No line was tested. <span style=\"color:%s\">That is not a win.</span>" % MU
    elif k == t:
        hl = f'<span style="color:{BLUE}">{"Both" if t == 2 else "The one" if t == 1 else "All"} tested line{"s" if t > 1 else ""} passed.</span>'
    elif k == 0:
        hl = f'<span style="color:{CORAL}">{"Both" if t == 2 else "The one" if t == 1 else "All"} tested line{"s" if t > 1 else ""} failed.</span>'
    else:
        hl = f'<span style="color:{BLUE}">{k} passed,</span> <span style="color:{CORAL}">{t - k} failed.</span>'
    rows = "".join(_row(WORD[x["result"]][0], line_text(x, plan), *WORD[x["result"]][1:]) for x in m["lines"])
    mv = m["move"]
    dumb = ("it closed inside" if m["dumb"] else "it closed outside")
    body = (f'<div class="hl">{hl}</div><div class="sub">SPX {_p(plan["close"])} → <b>{_p(m["close"])}</b> ({mv:+,.0f} points). Day range {m["range_pts"]:,.0f} points.</div>'
            f'{path_svg(plan, res["bars"])}{rows}'
            f'<div class="k"><b>The dumb plan</b> said “close between {_p(plan["lo"])} and {_p(plan["hi"])}”: {dumb}.</div>')
    return _page(res, "Yesterday’s plan vs today", body, "Plan locked the night before. White = 15-minute closes.", n, of)


# ---------------------------------------------------------------- card 2
def card_learn(res: dict[str, Any], n: int, of: int) -> str:
    h, txt = res["learned"]
    b, m = res["board"], res["mark"]
    new = "Nothing new" not in h
    fails = [x for x in (m or {}).get("lines") or [] if x["result"] == "failed"]
    nm = {"size": "Size", "up": "Up line", "down": "Down line"}
    why = "".join(_row(nm[x["id"]], _e(x.get("why", "")), CORAL, CORAL_T) for x in fails)
    if m and not fails:
        why = _row("No miss", "No line failed today, so there is nothing to explain.", BLUE, BLUE_T)
    test = "".join(_row("Right" if t["right"] else "Wrong",
                        f'<b>{_e(t["when"])}</b> → {_e(t["then"])}.<br>Long run: {t["hit"]:.0f}% of {t["n"]:,}, any day {t["usual"]:.0f}%. <b style="color:{STAT[t["status"]]}">{t["status"]}</b>',
                        *((BLUE, BLUE_T) if t["right"] else (CORAL, CORAL_T))) for t in b["tested"][:5])
    if not b["tested"]:
        test = _row("None", "No idea on the board applied to today.", MU, GREY_T)
    body = (f'<div class="hl"><span style="color:{BLUE if new else TX}">{_e(h)}.</span></div><div class="sub">{_e(txt)}</div>'
            + (f'<div class="h2">Why it missed <span>by fixed rules, best guess</span></div>{why}' if m else "")
            + f'<div class="h2">Ideas tested today <span>what yesterday’s close pointed to</span></div>{test}'
            '<div class="k"><b>Remember:</b> one day never proves or kills an idea. The long run does.</div>')
    return _page(res, "What we learned", body, f"Each idea is re-measured every night on {b['days']:,} days since 2011.", n, of)


# ---------------------------------------------------------------- card 3
def card_board(res: dict[str, Any], n: int, of: int) -> str:
    c, r = res["cycle"], res["cycle_record"]
    left = c["of"] - c["day_no"]
    hl = (f'Rules stay fixed. <span style="color:{BLUE}">Review {"tonight" if left == 0 else "in " + str(left) + " day" + ("s" if left > 1 else "")}.</span>'
          if c["cycle"] else "Rules are set. Day 1 starts next session.")
    rules = "".join(_row(x["verdict"], f'<b>{x["no"]}. {_e(x["text"])}</b><br>{_e(x["evidence"])}', *VERD[x["verdict"]]) for x in res["rules"])
    cnt = {s: [i for i in res["board"]["ideas"] if i["status"] == s] for s in ("Works", "Watching", "Fading", "No edge", "Few cases")}
    bad = len(cnt["No edge"]) + len(cnt["Fading"])
    tiles = (_tile(str(len(cnt["Works"])), "ideas work", "better than any other day", BLUE, BLUE_T)
             + _tile(str(bad), "no edge or fading", f"{len(cnt['Watching'])} more on watch", CORAL, CORAL_T))
    live = (f"This window: {r['ok']} of {r['n']} lines passed." if r["days"]
            else "No plan has been marked in this window yet.")
    body = (f'<div class="hl">{hl}</div><div style="display:flex;flex-direction:column;gap:13px">{rules}</div><div class="g2">{tiles}</div><div class="k">{live}'
            + (" Trial: change nothing." if c["trial"] else "") + "</div>")
    return _page(res, "Rules and knowledge", body, "Keep / Review is a suggestion. Only you change a rule.", n, of)


# ---------------------------------------------------------------- card 4
def map_svg(p: dict[str, Any], w: int = 968, h: int = 430) -> str:
    pts = [(p["go_target"]["price"], "Up target", p["go_target"]["label"], BLUE), (p["go"]["price"], "Go line", p["go"]["label"], BLUE),
           (p["close"], "Last close", "", TX), (p["floor"]["price"], "Floor", p["floor"]["label"], CORAL),
           (p["floor_target"]["price"], "Down target", p["floor_target"]["label"], CORAL)]
    top, bot = pts[0][0], pts[-1][0]
    pad = 0.10 * (top - bot)
    top, bot, ax, aw = top + pad, bot - pad, 300, 60
    y = lambda v: 6 + (top - v) / (top - bot) * (h - 12)  # noqa: E731
    g, f = y(p["go"]["price"]), y(p["floor"]["price"])
    s = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" font-family="{FONT.replace(chr(39), "")}">',
         f'<rect x="{ax}" y="6" width="{aw}" height="{g - 6:.0f}" fill="{BLUE}"/><rect x="{ax}" y="{g:.0f}" width="{aw}" height="{f - g:.0f}" fill="#5B6B79"/>'
         f'<rect x="{ax}" y="{f:.0f}" width="{aw}" height="{h - 6 - f:.0f}" fill="{CORAL}"/>']
    ys = spread([y(v) + 11 for v, *_ in pts], 44, 34, h - 14)
    for (v, name, why, c), yl in zip(pts, ys, strict=True):
        s.append(f'<path d="M{ax + aw} {y(v):.0f}h10L{ax + aw + 34} {yl - 10:.0f}" fill="none" stroke="{c}" stroke-width="3"/>')
        s.append(_t(ax + aw + 44, yl, f'<tspan font-weight="800">{_p(v)}</tspan> {name}' + (f'<tspan fill="{MU}" font-weight="500" font-size="25"> · {_e(why)}</tspan>' if why else ""), 30, c, 700))
    for yy, a, b, c in (((6 + g) / 2, "Go zone", "up plan is on", BLUE), ((g + f) / 2, "Wait zone", "do nothing", TX), ((f + h - 6) / 2, "Down zone", "down plan is on", CORAL)):
        s.append(_t(ax - 20, yy - 2, a, 32, c, 800, "end") + _t(ax - 20, yy + 30, b, 25, MU, 500, "end"))
    s.append(f'<circle cx="{ax + aw / 2}" cy="{y(p["close"]):.0f}" r="14" fill="{PAGE}" stroke="{TX}" stroke-width="5"/>')
    return "".join(s) + "</svg>"


def card_plan(res: dict[str, Any], n: int, of: int) -> str:
    p = res["plan"]
    rc = res["record"]
    ok, tot = REPLAY["breaks"][0] + rc["up"]["ok"] + rc["down"]["ok"], REPLAY["breaks"][1] + rc["up"]["n"] + rc["down"]["n"]
    if not p or p["problems"]:
        why = p["stance_why"] if p else "the inputs for tonight never arrived"
        body = f'<div class="hl"><span style="color:{CORAL}">No plan for {_day(res["for_day"])}.</span></div><div class="sub" style="font-size:36px">{_e(why[0].upper() + why[1:])}.</div><div class="k"><b>Rule 6:</b> bad data means no plan. Nothing is learned from a broken day.</div>'
        return _page(res, f"Plan for {_day(res['for_day'])}", body, "Fixed rules, no AI.", n, of)
    size = {"Large": ("Big day", CORAL, CORAL_T), "Normal": ("Normal day", MU, GREY_T), "Quiet": ("Small day", BLUE, BLUE_T)}[p["size"]]
    ev = " · ".join(p["events"]) if p["events"] else "No big US data" if p.get("calendar_ok", True) else "Data calendar not read, check it"
    if p["half_day"]:
        ev = "Closes 1 PM. " + ev
    hold = lambda a, b, w: f"holds 30 minutes {w} <b>{_p(a['price'])}</b>, look for <b>{_p(b['price'])}</b>"  # noqa: E731
    lean = ("No idea on the board picks a side" if p["lean"] == "none" else f"Lean {p['lean']}: " + _e(p["votes"][0]["when"].lower()))
    pts, rng = f"about {p['range_pts']:,} points", f"Likely close {_p(p['lo'])}–{_p(p['hi'])}"
    body = (f'<div class="hl">{_e(p["stance"])}.</div><div class="sub">{_e(p["stance_why"][0].upper() + p["stance_why"][1:])}. {lean}.</div>{map_svg(p)}'
            + _row("If up", f"SPX {hold(p['go'], p['go_target'], 'over')}. Wrong if it gives back the same distance.", BLUE, BLUE_T)
            + _row("If down", f"SPX {hold(p['floor'], p['floor_target'], 'under')}. Wrong if it gains the same distance.", CORAL, CORAL_T)
            + f'<div class="g2">{_tile(size[0], pts, rng, size[1], size[2])}'
            + _tile(f"{p['trend_odds']}%", "chance of a one-way day", "Dealers " + ("short gamma, moves stretch" if p["gex_neg"] else "long gamma, moves get damped"), CORAL if p["gex_neg"] else BLUE, CORAL_T if p["gex_neg"] else BLUE_T) + "</div>"
            f'<div class="k"><b>{_day(p["for_day"])}:</b> {_e(ev)}.' + (f' Week swing: {_e(p["swing"])}.' if p.get("swing") else "") + "</div>")
    return _page(res, f"Plan for {_day(p['for_day'])}", body, f"The up / down lines were right {ok} of {tot} times so far (a coin gets half). Not a trade call.", n, of)


# ---------------------------------------------------------------- card 5
def card_review(res: dict[str, Any], n: int, of: int) -> str:
    r, c = res["cycle_record"], res["cycle"]
    rv = [x for x in res["rules"] if x["verdict"] == "Review"]
    hl = (f'<span style="color:{CORAL}">{len(rv)} rule{"s" if len(rv) > 1 else ""} to look at.</span>' if rv else f'<span style="color:{BLUE}">Keep every rule.</span>')
    ow = [x for x in res["rules"] if x["verdict"] == "On watch"]
    rows = "".join(_row(f"Rule {x['no']}", f'<b>{_e(x["text"])}</b><br>{_e(x["evidence"])}. {x["verdict"]}.', *VERD[x["verdict"]]) for x in (rv + ow)[:4])
    rows = rows or _row("None", "No rule failed its check.", BLUE, BLUE_T)
    nm = (("size", "Size"), ("up", "Up line"), ("down", "Down line"))
    tiles = "".join(_tile(f"{r[k]['ok']} of {r[k]['n']}" if r[k]["n"] else "–", f"{a} passed", "" if r[k]["n"] else "never tested", MU, GREY_T) for k, a in nm)
    tiles += _tile(f"{r['dumb']} of {r['days']}", "Dumb plan right", "closed inside the normal move", MU, GREY_T)
    body = (f'<div class="hl">{hl}</div><div class="sub">Review of {r["days"]} marked days.</div><div class="g2">{tiles}</div><div class="h2">Rules to look at or still unproven</div>{rows}'
            '<div class="k"><b>Ten days can’t prove a rule.</b> Change one only if the long history agrees, two at most.'
            + (" This was the trial window: change nothing." if c["trial"] else "") + "</div>")
    return _page(res, "Ten-day review", body, "Reply with the rule numbers you want to change.", n, of)


def pages(res: dict[str, Any]) -> list[str]:
    fns = ([card_result] if res.get("mark") and res.get("old_plan") and res.get("bars") else []) + [card_learn, card_board, card_plan]
    if res["cycle"]["cycle"] and res["cycle"]["day_no"] == res["cycle"]["of"]:
        fns.append(card_review)
    return [f(res, i, len(fns)) for i, f in enumerate(fns, 1)]


def write_cards(res: dict[str, Any], out: Path) -> list[Path]:
    from trading_intel.report_pages.bottom_watch_card import rasterize

    hs = []
    for i, h in enumerate(pages(res), 1):
        p = out / f"day_loop_{res['day']}_{i}.html"
        p.write_text(h, encoding="utf-8")
        hs.append(p)
    return rasterize(hs)


def discord_text(res: dict[str, Any]) -> str:
    m, p = res.get("mark"), res.get("plan")
    out = [f"**SPX daily loop · {_day(res['day'])}**"]
    if m:
        out.append(f"**Yesterday’s plan:** {m['n_passed']} of {m['n_tested']} tested lines passed. SPX {m['move']:+,.0f} to {_p(m['close'])}.")
    out.append(f"**Learned:** {res['learned'][0]}. {res['learned'][1]}")
    if p and not p["problems"]:
        out.append(f"**Plan for {_day(p['for_day'])}:** {p['stance']}. Over {_p(p['go']['price'])} for 30 minutes → {_p(p['go_target']['price'])}. "
                   f"Under {_p(p['floor']['price'])} for 30 minutes → {_p(p['floor_target']['price'])}. In between, wait.")
    else:
        out.append(f"**Plan for {_day(res['for_day'])}:** none, {p['stance_why'] if p else 'inputs missing'}.")
    out.append("_Fixed rules, no AI. Not a trade call._")
    return "\n".join(out)
