"""The Turn watch in pictures (2026-12-24): the Discord phone card and the Safety tab card. Rules: market/turn_checks.py."""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from datetime import date
from html import escape as e
from typing import Any

from trading_intel.market import turn_checks as tc
from trading_intel.market.turn_details import DETAILS, QA
from trading_intel.report_pages import fear_kit as k

ARROW = {"closer": "&#9650; closer", "further": "&#9660; further", "same": "= same"}
SHORT = {"closer": "&#9650;", "further": "&#9660;", "same": "="}      # the phone card: trend against 5 sessions ago
GRADE = {tc.GOOD: "tested, good", tc.SMALL: "tested, small edge", tc.NONE: "no edge", tc.UNTESTED: "untested"}


def _md(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}"


def _state(r: dict[str, Any]) -> str:
    if not r["data"]:
        return "NO DATA"
    return f"ON, {_md(r['fired'])}" if r["on"] else "OFF"


def _big(b: dict[str, Any] | None) -> str:
    if not b:
        return ""
    head = {"watching": f"held {len(b['closes'])} of {tc.HOLD_DAYS} so far", "held": f"held {tc.HOLD_DAYS} of {tc.HOLD_DAYS}", "failed": "failed"}[b["state"]]
    tail = ("Price has since closed under the low from before the jump, so it no longer counts." if b["lost"]
            else f"Chop is normal now. The low that must hold is {b['low']:,.0f}, from before the jump." if b["state"] == "held"
            else f"Each close must stay at or above {b['line']:,.0f}." if b["state"] == "watching" else f"It closed under {b['line']:,.0f}.")
    return f"{_md(b['day'])}: +{b['ret']:.1f}% to {b['line']:,.0f}, {head}. {tail}"


def card(p: dict[str, Any]) -> str:
    """One 1080 x 1350 card, house Night style."""
    side = p["side"] or tc.BOTTOM
    rows = [r for r in p["checks"] if r["side"] == side and tc.BY_KEY[r["key"]].alerts]
    line = []
    for r in rows:
        c = tc.BY_KEY[r["key"]]
        col = k.MUT if not r["data"] or not r["on"] else k.CALM if side == tc.BOTTOM else k.HOT
        line.append(f'<div style="display: grid; grid-template-columns: minmax(0, 1fr) 285px; gap: 16px; padding: 12px 0; border-bottom: 2px solid {k.GRID}">'
                    f'<div><div style="font-size: 29px; font-weight: 700; color: {k.INK}">{e(c.group)}</div>'
                    f'<div style="font-size: 25px; line-height: 1.25; color: {k.INK}">{e(c.sign)}</div></div>'
                    f'<div style="text-align: right"><div style="font-size: 29px; font-weight: 800; color: {col}">{_state(r)}</div>'
                    f'<div style="font-size: 24px; color: {k.INK}">{" ".join(x for x in (e(r["value"]), SHORT.get(r["trend"] or "", "")) if x)}</div></div></div>')
    word = {tc.BOTTOM: "Which [bottom signs] are on?", tc.TOP: "Which {top signs} are on?"}[side]
    where = f"S&amp;P {p['close']:,.0f}, {abs(p['off_high']):.1f}% under its 1-year high." + ("" if p["side"] else " In between: neither side counts right now.")
    b = _big(p.get("big_day"))
    body = k.h1(word) + k.para(where, 28) + f"<div>{''.join(line)}</div>" + (k.take("Big-day hold.", b) if b else "")
    d = date.fromisoformat(p["day"])
    return k.card("Turn watch", f"{d:%A, %B} {d.day}, {d.year}", body, "Our own data. &#9650; closer to the sign than 5 sessions ago, &#9660; further. On = fired in the last 20.", 1, 1, 18)


# ---------------------------------------------------------------- detail card, one per sign that fired
SHOW = 130                                                    # sessions on the charts


def chart(v: Any, *, h: int, marks: list[int] = (), lines: list[tuple[float, str, str]] = (), color: str = k.INK,  # noqa: ANN401
          fmt: str = "{:,.0f}", label: str = "", mark: str = k.GOLD, dates: bool = True) -> str:
    """Line of a dated series (newest right). ``marks`` = row numbers with a dot, ``lines`` = (level, words, colour)."""
    y0 = [float(x) for x in v]
    ok = [x for x in y0 if x == x]
    lo, hi = min([*ok, *[a for a, _, _ in lines]]), max([*ok, *[a for a, _, _ in lines]])
    pad = (hi - lo or 1) * 0.10
    lo, hi, left, right, top, bot = lo - pad, hi + pad, 8, 126, 10, 40 if dates else 10
    x = lambda i: left + (k.W - left - right) * i / max(len(y0) - 1, 1)  # noqa: E731
    y = lambda a: top + (h - top - bot) * (hi - a) / (hi - lo)  # noqa: E731
    b = ""
    for a, words, c in lines:
        b += k.seg(left, y(a), k.W - right, y(a), c, 4, dash=True) + k.txt(left + 8, y(a) - 10, words, 24, c, 700)
    b += k.path([(x(i), y(a)) for i, a in enumerate(y0) if a == a], color, 5)
    for i in marks:
        if y0[i] == y0[i]:
            b += k.dot(x(i), y(y0[i]), 12, mark)
    last = max(i for i, a in enumerate(y0) if a == a)
    b += k.txt(x(last) + 18, y(y0[last]) + 9, fmt.format(y0[last]), 28, color, 800)
    if dates:
        for i, a in ((0, "start"), (len(y0) // 2, "middle"), (len(y0) - 1, "end")):
            b += k.txt(x(i), h - 8, _md(v.index[i].isoformat()), 24, k.MUT, a=a)
    return k.svg(k.W, h, b, label)


def _name(t: str) -> str:
    return f'<div style="font-size: 26px; font-weight: 700; color: {k.MUT}; margin-bottom: -14px">{t}</div>'


def _marks(f: Any) -> list[int]:  # noqa: ANN401
    off = len(f) - min(SHOW, len(f))
    return [i - off for i in tc.event_days(f) if i >= off]


def _sheet(title: str, p: dict[str, Any], body: str, src: str) -> str:
    d = date.fromisoformat(p["day"])
    return k.card(title, f"{d:%A, %B} {d.day}, {d.year}", body, src, 1, 1, 20)


def detail(key: str, p: dict[str, Any], d: tc.Data) -> str | None:
    """The card of one sign on the day it fires: what happened, what it means, what came next, what proves it wrong."""
    spx = d.px["close"].iloc[-SHOW:]
    if key in ("big_start", "big_failed", "b_big") and p.get("big_day"):
        b, x = p["big_day"], DETAILS["b_big"]
        at = [list(spx.index).index(date.fromisoformat(b["day"]))] if date.fromisoformat(b["day"]) in spx.index else []
        head = {"watching": "A big up day. [Will buyers keep it?]", "held": "The big up day [was kept] for three closes",
                "failed": "The big up day {was given back}"}[b["state"]]
        body = (k.h1(head) + _name("S&amp;P 500. Dot = the big day")
                + chart(spx, h=430, marks=at, lines=[(b["line"], f"must hold {b['line']:,.0f}", k.CALM), (b["low"], f"low before the jump {b['low']:,.0f}", k.HOT)],
                        label="S&P 500 with the big day, its close and the low before it")
                + k.grid(2, *[k.tile(n, t, e(w)) for n, t, w in x.tiles])
                + k.take("What to watch:", _big(b)) + k.para(f"<b>What it means:</b> {e(x.means)}", 27)
                + k.para(f"<b>What proves it wrong:</b> {e(x.wrong)}", 27))
        return _sheet("Big-day hold", p, body, f"Rule: {e(tc.BY_KEY['b_big'].rule)}. Tested since 1970.")
    if key.startswith("fade_"):
        return _fade(key, p, d)
    if key == "lowry_turn":
        body = (k.h1("Buyers came back [as hard as sellers left]") + _name("S&amp;P 500. Dots = panic selling days")
                + chart(spx, h=460, marks=_marks(tc._on(d, d.panics)), mark=k.HOT, label="S&P 500 with panic days")
                + k.grid(2, k.tile("+2.3%", "20 sessions later", "Average of only 3 cases since 2023."), k.tile("+9.3%", "60 sessions later", "Same 3 cases."))
                + k.take("What to watch:", "a new 90% down day. That would prove it wrong.")
                + k.para("<b>What it means:</b> panic selling was followed by a day of equally strong buying. By Lowry's rule that is how major lows look. Few cases, so not a sure thing.", 27))
        return _sheet("NYSE turn signal", p, body, "NYSE up and down volume. Table breadth_snapshots.")
    c, x = tc.BY_KEY.get(key), DETAILS.get(key)
    if c is None or x is None:
        return None
    s, f = tc.fired(c, d)
    two = s.value is not None and s.value.iloc[-SHOW:].notna().sum() > 5
    hot = c.side == tc.TOP
    body = k.h1(f"{{{e(c.sign)}}}" if hot else f"[{e(c.sign)}]") + _name("S&amp;P 500. Dots = days this sign fired")
    body += chart(spx, h=235 if two else 430, marks=_marks(f), dates=not two, label="S&P 500 with the days this sign fired")
    if two:
        v = s.value.iloc[-SHOW:]
        dec = "{:.2f}" if abs(float(v.dropna().iloc[-1])) < 3 and key in ("b_curve", "t_curve") else "{:+.1f}" if key in ("b_norse", "t_norse", "t_breadth") else "{:.0f}"
        body += _name(e(x.chart) + (f". Dashed line = the rule, {x.line:g}" if x.line is not None else "")) + chart(v, h=235, color=k.HOT if hot else k.CALM, fmt=dec, label=x.chart, marks=_marks(f),
                                         lines=[(x.line, "", k.MUT)] if x.line is not None else [])
    body += k.grid(len(x.tiles), *[k.tile(n, t, e(w), hot=hot) for n, t, w in x.tiles])
    body += k.take("What to watch:", e(x.watch))
    body += k.para(f"<b>What it means:</b> {e(x.means)}", 27) + k.para(f"<b>What proves it wrong:</b> {e(x.wrong)}", 27)
    return _sheet(f"{'Top' if hot else 'Bottom'} sign: {e(c.group)}", p, body, f"Rule: {e(c.rule)}. Data: {e(c.owner)}.")


def _fade(key: str, p: dict[str, Any], d: tc.Data) -> str:
    """The VIX spike-fade trade, every step. Words and numbers: jobs/vol_fade.py, strategies/vol_fade.py."""
    from trading_intel.strategies import vol_fade as vf

    vix, r = d.px["vix"].iloc[-SHOW:], (d.px["vix9d"] / d.px["vix"]).iloc[-SHOW:]
    s = tc.BY_KEY["b_curve"].calc(d)
    n = next(x for x in vf.EVIDENCE["rows"]["all_20"] if x[0] == "long SVXY")
    head, do = {
        "fade_fire": ("Fear is [leaving after the VIX spike]", f"the rule buys SVXY at the next open, {vf.UNITS} unit, and sells at the close of the 20th session. No naked UVXY short."),
        "fade_fear_returns": ("Fear is {coming back} during the trade", "9-day VIX is above VIX again. Warning only: the rule still holds to the 20th session, and this warning is untested."),
        "fade_last_day": ("The spike-fade trade [ends tomorrow]", "the rule sells SVXY at tomorrow's close, the 20th session."),
        "fade_exit": ("The spike-fade trade [is over]", "20 sessions are up: the rule sells SVXY at today's close."),
    }[key]
    body = (k.h1(head) + _name("VIX") + chart(vix, h=250, dates=False, color=k.HOT, fmt="{:.1f}", label="VIX closes", lines=[(25, "a spike starts at 25", k.MUT)])
            + _name("9-day VIX / VIX. Dots = back under the line (1) after 3+ days above")
            + chart(r, h=235, color=k.CALM, fmt="{:.2f}", label="9-day VIX over VIX", marks=[i for i, on in enumerate(s.fires.iloc[-SHOW:]) if on], lines=[(1.0, "", k.MUT)])
            + k.grid(3, k.tile(f"{n[4]}%", "made money", f"{n[2]} trades since {n[1]}."), k.tile(f"{n[3]:+.1f}%", "average trade", "SVXY, 20 sessions."),
                     k.tile(f"{n[5]:.0f}%", "worst trade", "Size for this.", hot=True))
            + k.take("The trade:", do) + k.para("<b>What proves it wrong:</b> 9-day VIX back over VIX, a new fear spike.", 27))
    return _sheet("VIX spike-fade", p, body, "Paper rule from our 11/14 test. Data: vix_data.")


def safety_html(p: dict[str, Any] | None) -> str:
    """The card on the Safety tab: both sides of the table and the questions. No script, opens on a phone."""
    if not p:
        return ('<h2 style="margin-top:14px">Turn watch: top or bottom?</h2><div class="card"><div class="note">No read tonight: '
                'the job found no S&amp;P closes.</div></div>')

    def one(r: dict[str, Any]) -> str:
        c = tc.BY_KEY[r["key"]]
        col = "var(--n)" if not r["data"] or not c.alerts or not r["on"] else "var(--g)" if c.side == tc.BOTTOM else "var(--r)"
        val = " · ".join(x for x in (e(r["value"]), ARROW.get(r["trend"] or "", "")) if x)
        return (f'<div class="hr{"" if c.alerts else " stale"}"><i style="background:{col}"></i>'
                f'<div class="hn">{e(c.group)}: {e(c.sign)}</div><div class="hw">{_state(r)}</div>'
                + (f'<div class="hval">{val}</div>' if val else "")
                + f'<div class="hpl"><b>{GRADE[c.grade]}.</b> {e(c.numbers) + "." if c.numbers else "Nothing measured yet."}</div></div>')

    cols = []
    for side, name in ((tc.BOTTOM, "Bottom signs"), (tc.TOP, "Top signs")):
        live = "counts now" if p["side"] == side else "waiting, S&amp;P not in its zone"
        cols.append(f'<div><h2>{name} <span class="vk">{live}</span></h2><div class="card">'
                    f'{"".join(one(r) for r in p["checks"] if r["side"] == side)}</div></div>')
    qa = "".join(f'<div class="hr"><i></i><div class="hn">{e(q)}</div><div></div><div class="hval">{e(a)}</div></div>' for q, a in QA)
    rules = "".join(f'<div class="hr"><i></i><div class="hn">{e(c.group)}, {c.side}</div><div></div><div class="hval">{e(c.rule)}</div>'
                    + (f'<div class="hval">What to watch: {e(DETAILS[c.key].watch)} What proves it wrong: {e(DETAILS[c.key].wrong)}</div>' if c.key in DETAILS else "")
                    + f'<div class="hpl">Data: {e(c.owner)}</div></div>' for c in tc.CHECKS)
    b = _big(p.get("big_day"))
    return (f'<h2 style="margin-top:14px">Turn watch: top or bottom?</h2><div class="v va hv"><span class="vh">{e(tc.headline(p))}</span>'
            + (f'<span class="vs"><b>Big-day hold.</b> {e(b)}</span>' if b else "") + "</div>"
            f'<div class="hg" style="grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr))">{"".join(cols)}</div>'
            f'<details class="card"><summary><b>Questions and answers</b></summary>{qa}</details>'
            f'<details class="card"><summary><b>The exact rules and where the data comes from</b></summary>{rules}</details>'
            f'<div class="note">Read of {e(_md(p["day"]))}. Grey signs had no edge in our test or are untested; they never alert. '
            'The arrow compares with 5 sessions ago.</div>')
