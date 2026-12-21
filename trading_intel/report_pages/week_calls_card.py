"""Weekly / monthly SPX call cards (2026-12-20), house style "Night": the sheet, last results, the running record.

Pure HTML builders on report_pages/fear_kit.py. Rules: project doc claude/house-card-style-20261220.md.
"""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

import html
from datetime import date
from typing import Any

from trading_intel.report_pages import fear_kit as k
from trading_intel.strategies import week_calls as wc

GREY = "#22303C"


def _e(x: Any) -> str:  # noqa: ANN401
    return html.escape(str(x))


def _d(iso: str, dow: bool = False) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a %b} {d.day}" if dow else f"{d:%b} {d.day}"


def _n(x: float) -> str:
    return f"{x:,.0f}"


def _pc(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f}%"


def span(p: dict[str, Any]) -> str:
    a, b = date.fromisoformat(p["first"]), date.fromisoformat(p["end"])
    return f"{a:%b} {a.day} to {'' if a.month == b.month else f'{b:%b} '}{b.day}"


def what(p: dict[str, Any], q: str, side: str | None = None) -> str:
    """The question in plain words."""
    if q == "up":
        return f"Ends above {_n(p['close'])}?"
    if q == "bigger":
        return f"Ends more than {_n(p['straddle'])} points away?"
    b = p["break"][side or "up"]
    return f"Closes {'over' if side == 'up' else 'under'} {_n(b['line'])}, then hits {_n(b['target'])}?"


def calls_of(p: dict[str, Any]) -> list[str]:
    out = []
    if p["up"]["status"] == "call":
        out.append(f"ends {'higher' if p['up']['ours'] > p['up']['market'] else 'lower'} than options think")
    if p["bigger"]["status"] == "call":
        out.append(f"{'bigger' if p['bigger']['ours'] > p['bigger']['market'] else 'smaller'} move than priced")
    for s, w in (("up", "a break higher"), ("down", "a break lower")):
        a = p["break"][s]
        if a["status"] == "call":
            out.append(f"{w} runs {'more' if a['ours'] > a['market'] else 'less'} often than priced")
    return out


def _when(res: dict[str, Any]) -> str:
    return "PRACTICE · nothing is locked or scored" if res["practice"] else f"SPX calls · locked {_d(res['sunday'], True)} · fixed rules, no AI"


# ---------------------------------------------------------------- the map
def price_map(p: dict[str, Any], h: int = 370) -> str:
    up, dn = p["break"]["up"], p["break"]["down"]
    pts = [(up["target"], "Up target", k.CALM), (up["line"], "Up line", k.CALM), (p["close"], "Start", k.INK),
           (dn["line"], "Down line", k.HOT), (dn["target"], "Down target", k.HOT)]
    top, bot = max(pts[0][0], p["hi50"]), min(pts[-1][0], p["lo50"])
    pad = 0.08 * (top - bot)
    top, bot = top + pad, bot - pad

    def y(v: float) -> float:
        return 6 + (top - v) / (top - bot) * (h - 12)

    ax, aw = 330, 64
    b = k.rect(ax, 6, aw, y(up["line"]) - 6, k.CALM) + k.rect(ax, y(up["line"]), aw, y(dn["line"]) - y(up["line"]), "#5B6B79")
    b += k.rect(ax, y(dn["line"]), aw, h - 6 - y(dn["line"]), k.HOT)
    # middle half priced by options: a bracket on the left with its two ends named
    hi, lo = y(p["hi50"]), y(p["lo50"])
    b += "".join(k.seg(ax - 34, v, ax - 10, v, k.INK, 3) for v in (hi, lo)) + k.seg(ax - 34, hi, ax - 34, lo, k.INK, 3)
    b += k.txt(ax - 46, hi + 4, _n(p["hi50"]), 27, k.INK, 700, "end") + k.txt(ax - 46, lo + 16, _n(p["lo50"]), 27, k.INK, 700, "end")
    b += k.txt(ax - 46, (hi + lo) / 2 - 6, "Half the time", 26, k.INK, 600, "end") + k.txt(ax - 46, (hi + lo) / 2 + 26, "it ends in here", 26, k.MUT, 500, "end")
    want = [y(v) + 11 for v, *_ in pts]
    for i in range(1, len(want)):
        want[i] = max(want[i], want[i - 1] + 42)
    over = want[-1] - (h - 10)
    if over > 0:
        want[-1] -= over
        for i in range(len(want) - 2, -1, -1):
            want[i] = min(want[i], want[i + 1] - 42)
    for (v, lab, c), yl in zip(pts, want, strict=True):
        b += k.path([(ax + aw, y(v)), (ax + aw + 12, y(v)), (ax + aw + 36, yl - 10)], c, 3)
        b += k.txt(ax + aw + 46, yl, f'<tspan font-weight="800">{_n(v)}</tspan> {lab}', 31, c, 600)
    b += k.dot(ax + aw / 2, y(p["close"]), 14, k.PAPER, k.INK, 5)
    return k.svg(k.W, h, b, f"Start {_n(p['close'])}, up line {_n(up['line'])}, down line {_n(dn['line'])}")


# ---------------------------------------------------------------- tables
COLS = "grid-template-columns: minmax(0, 1fr) 128px 118px 150px"


def _head(*c: str) -> str:
    return f'<div style="display: grid; {COLS}; gap: 14px; font-size: 25px; font-weight: 700; color: {k.MUT}; padding: 0 18px">' + "".join(
        f'<div style="text-align: {"left" if i == 0 else "right"}">{x}</div>' for i, x in enumerate(c)) + "</div>"


def _line(q: str, note: str, a: str, b: str, word: str, tone: str) -> str:
    c, f = {"calm": (k.CALM, k.SKY), "hot": (k.HOT, k.ROSE)}.get(tone, (k.MUT, GREY))
    sub = f'<div style="font-size: 25px; line-height: 1.28; color: {k.MUT}; margin-top: 3px">{note}</div>' if note else ""
    num = "font-size: 36px; font-weight: 800; text-align: right"
    return (f'<div style="display: grid; {COLS}; gap: 14px; align-items: center; background: {f}; border-top: 3px solid {c}; padding: 12px 18px 13px; color: {k.INK}">'
            f'<div><div style="font-size: 29px; line-height: 1.2; font-weight: 700">{q}</div>{sub}</div>'
            f'<div style="{num}">{a}</div><div style="{num}; color: {c}">{b}</div>'
            f'<div style="font-size: 28px; font-weight: 800; text-align: right; color: {c}; line-height: 1.1">{word}</div></div>')


def _rows(p: dict[str, Any]) -> list[tuple[str, dict[str, Any], str]]:
    return [(what(p, "up"), p["up"], "up"), (what(p, "bigger"), p["bigger"], "bigger"),
            (what(p, "break", "up"), p["break"]["up"], "break"), (what(p, "break", "down"), p["break"]["down"], "break")]


def sheet(res: dict[str, Any], p: dict[str, Any], no: int, of: int) -> tuple[str, str]:
    calls = calls_of(p)
    noun = p["kind"]
    if calls:
        h = f"{'One call' if len(calls) == 1 else f'{len(calls)} calls'}: [{_e(calls[0])}]{', ' + _e(calls[1]) if len(calls) > 1 else ''}."
    else:
        h = f"No tested edge this {noun}. [We pass.]"
    body = k.h1(h) + k.para(f"SPX starts at <b>{_n(p['close'])}</b>. Options price a move of about <b>±{_n(p['straddle'])} points</b> by {_d(p['end'], True)}. A target has {p['after']} sessions after the break.", 28)
    body += price_map(p)
    tab = _head("Question", "Options", "We say", "")
    for q, a, _ in _rows(p):
        w = a.get("watch")
        call = a["status"] == "call"
        note = _e(a["why"]) + "." if call else f"Watching at {_pc(w['ours'])}: {_e(w['why'][0].lower() + w['why'][1:])}." if w else ""
        tab += _line(q, note, _pc(a["market"]), _pc(a["ours"]) if call else "–", "Call" if call else "Pass", "calm" if call else "")
    body += f'<div style="display: flex; flex-direction: column; gap: 9px">{tab}</div>'
    body += k.take("Paper trade:", "none. No tested rule picks one.")
    title = f"The week: {span(p)}" if noun == "week" else f"{_e(p['name'][0].upper() + p['name'][1:])}: {span(p)}"
    return f"week_calls_{res['sunday']}_{noun}", k.card(title, _when(res), body, "Pass = our odds are within 5 points of the options market. Not a trade call.", no, of, 18)


def results(res: dict[str, Any], no: int, of: int) -> tuple[str, str]:
    body, won, n = "", 0, 0
    for f in res["fresh"][:2]:
        p, m = f["plan"], f["mark"]
        r = m["result"]
        body += k.h2(f"{'Week' if p['kind'] == 'week' else 'Month'} of {span(p)}", f"{_n(p['close'])} → {_n(r['close'])} ({r['move']:+,.0f})")
        tab = _head("Question", "Options", "We said", "Result")
        for x in m["sets"][0]["rows"]:
            q = what(p, x["q"], r["side"]) if x["q"] != "break" or r["side"] else "Closed past the up or down line?"
            got = {True: "Yes", False: "No", "not tested": "Not tested", "running": "Running"}[x["result"]]
            call = x.get("status") == "call"
            pts = x["points"]
            if pts is not None:
                n, won = n + 1, won + (pts > 0)
            note = f"We {'beat' if pts > 0 else 'lost to'} the market, {pts:+.1f} points." if pts is not None else "We passed." if x.get("status") == "pass" else ""
            tab += _line(q, note, _pc(x.get("market")), _pc(x.get("ours")) if call else "–", got, "" if pts is None else "calm" if pts > 0 else "hot")
        others = [f"{_e(s['who'])} {sum(x['points'] or 0 for x in s['rows']):+.1f}" for s in m["sets"][1:]]
        body += f'<div style="display: flex; flex-direction: column; gap: 9px">{tab}</div>' + (k.para("Judgment calls, points: " + " · ".join(others) + ".", 27) if others else "")
    h = f"[{won} of {n}] calls beat the options market." if n else "Nothing to score. {A pass is not a win.}"
    return f"week_calls_{res['sunday']}_results", k.card("How the last calls did", _when(res), k.h1(h) + body + k.take("Remember:", "one week proves nothing. The record needs one to two years."), "Points above zero mean our odds were better than option prices.", no, of, 18)


def record(res: dict[str, Any], no: int, of: int) -> tuple[str, str]:
    b = res["board"]
    nas = [x for x in b if x["who"] == "NAS" and x["kind"] == "week"]
    w = nas[0]["windows"] if nas else 0
    rows = ""
    for x in b[:9]:
        sure = x["se"] is not None and x["windows"] >= 52 and abs(x["avg"]) > 2 * x["se"]
        tone = ("calm" if x["avg"] > 0 else "hot") if sure else ""
        rows += _line(f"{_e(x['who'])}, {x['kind']}ly" if x["kind"] == "month" else f"{_e(x['who'])}, weekly",
                      f"{x['windows']} {x['kind']}{'s' if x['windows'] != 1 else ''} counted", str(x["calls"]), f"{x['won']}", f"{x['avg']:+.1f}", tone)
    body = k.h1(f"{w} of 52 weeks with a call. " + ("[Too early to judge.]" if w < 52 else "The first real check is due."))
    body += k.para("Average points per call against the options market. Above zero = better than what options already priced.")
    body += f'<div style="display: flex; flex-direction: column; gap: 9px">{_head("Who", "Calls", "Beat it", "Average")}{rows}</div>'
    body += k.take("Rules stay fixed:", f"version {wc.VERSION[:2]}, a change at most once a quarter.")
    return f"week_calls_{res['sunday']}_record", k.card("The running record", _when(res), body, "“Watching” lines are hints that have not passed a test. They never count as our calls.", no, of, 18)


def pages(res: dict[str, Any]) -> list[tuple[str, str]]:
    todo: list[Any] = [lambda i, n: results(res, i, n)] if res["fresh"] else []
    todo += [lambda i, n, p=p: sheet(res, p, i, n) for p in res["sheets"]]
    if res["board"]:
        todo.append(lambda i, n: record(res, i, n))
    return [f(i, len(todo)) for i, f in enumerate(todo, 1)]


def text(res: dict[str, Any]) -> str:
    out = ["**SPX weekly and monthly calls**" + (" · PRACTICE, nothing is scored" if res["practice"] else "")]
    for f in res["fresh"]:
        r = f["mark"]["result"]
        pts = [x["points"] for x in f["mark"]["sets"][0]["rows"] if x["points"] is not None]
        out.append(f"**Last {f['plan']['kind']}:** SPX {r['move']:+,.0f} to {_n(r['close'])}. "
                   + (f"{sum(x > 0 for x in pts)} of {len(pts)} calls beat the options market." if pts else "No call was tested."))
    for p in res["sheets"]:
        c = calls_of(p)
        u, d = p["break"]["up"], p["break"]["down"]
        out.append(f"**{'Week' if p['kind'] == 'week' else 'Month'}, {span(p)}:** options price about ±{_n(p['straddle'])} points. "
                   f"Lines {_n(u['line'])} up, {_n(d['line'])} down. " + ("Our call: " + "; ".join(c) + "." if c else "No tested edge, we pass."))
    out += [f"**No call:** {w}." for w in res["missing"]]
    out.append("_Fixed rules, no AI. Not a trade call._")
    return "\n".join(out)
