# ruff: noqa: E501
"""The anchored-VWAP picture for one stock: daily chart on top, 4-hour chart under it (2026-12-21, house style fear_kit).

Every number comes from market/avwap.read; the same lines are drawn on both charts (one definition). No I/O.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import numpy as np

from trading_intel.market import avwap as A
from trading_intel.report_pages import fear_kit as k

COL = {"ytd": "#FFFFFF", "high": k.HOT, "low": k.CALM, "vol": k.GOLD}
SHORT = {"ytd": "Jan 1", "high": "52w high", "low": "6m low", "vol": "top volume"}
WORD = {"TURN": "[turned up] off the line", "AT LINE": "sits [on a rising line]", "ABOVE": "is [above every line]",
        "BELOW": "is {under every line}", "MIXED": "is between the lines", "NO DATA": "has too little history"}


def _md(d: object) -> str:
    x = date.fromisoformat(str(d)[:10])
    return f"{x:%b} {x.day}"


def px(v: float) -> str:
    return f"{v:,.0f}" if v >= 1000 else f"{v:,.2f}"


def chart(bars: Sequence, lines: dict[str, list], h: int, label: str, marks: Sequence[tuple[int, float, str, str]] = (),
          stop: float | None = None, now: float | None = None, prof: dict | None = None) -> str:
    """Candles + lines. Labels on the right, spread so none overlap. marks = (bar, price, text, colour)."""
    w, right, top, bot = k.W, 244, 14, 38
    n = len(bars)
    vals = [b[3] for b in bars] + [b[2] for b in bars]
    lo, hi = min(vals), max(vals)
    room = (hi - lo) * 0.35                                   # a line far off the screen must not squash the candles
    now = now or bars[-1][4]
    ends = {q: s[-1] for q, s in lines.items() if s and s[-1] is not None}
    for v in [*ends.values(), *([stop] if stop else []), now]:
        if lo - room <= v <= hi + room:
            lo, hi = min(lo, v), max(hi, v)
    pad = (hi - lo) * 0.05 or 1
    lo, hi = lo - pad, hi + pad
    x = lambda i: 6 + (w - right - 12) * (i + 0.5) / n        # noqa: E731
    y = lambda v: top + (h - top - bot) * (hi - v) / (hi - lo)  # noqa: E731
    b = [k.rect(0, top, w - right, h - top - bot, "#15202A")]
    tags: list[tuple[float, str, str]] = []
    seen = ""
    for i, q in enumerate(bars):
        m = str(q[0])[:7]
        if seen and m != seen:
            b.append(k.seg(x(i) - 3, top, x(i) - 3, h - bot, k.GRID, 1.5))
            if x(i) < w - right - 60:
                b.append(k.txt(x(i) + 2, h - 8, f"{date.fromisoformat(m + '-01'):%b}", 24, k.MUT))
        seen = m
    if prof and prof.get("bars"):                     # 3-month volume at price, from the left edge (equity/volume_levels)
        nb, pw = len(prof["bars"]), (w - right) * 0.22
        bw, top_share = (prof["hi"] - prof["lo"]) / nb, max(prof["bars"]) or 1
        for i, sh in enumerate(prof["bars"]):
            a, c = prof["lo"] + i * bw, prof["lo"] + (i + 1) * bw
            if c < lo or a > hi:
                continue
            inside = prof["val"] <= (a + c) / 2 <= prof["vah"]
            b.append(k.rect(0, y(min(c, hi)), pw * sh / top_share, max(1.0, y(max(a, lo)) - y(min(c, hi)) - 1), "#3A5568" if inside else "#26333F"))
        if lo <= prof["poc"] <= hi:
            tags.append((y(prof["poc"]), f"vol POC {px(prof['poc'])}", k.MUT))
    cw = max(2.0, (w - right) / n * 0.62)
    for i, (_, o, hh, ll, c, _v) in enumerate(bars):
        f = "#DCE6EE" if c >= o else "#6E8294"
        b.append(k.seg(x(i), y(hh), x(i), y(ll), f, 1.6))
        b.append(k.rect(x(i) - cw / 2, y(max(o, c)), cw, max(1.6, abs(y(o) - y(c))), f))
    for q, s in lines.items():
        pts = [(x(i), y(v)) for i, v in enumerate(s) if v is not None and lo <= v <= hi]
        if len(pts) > 1:
            b.append(k.path(pts, COL[q], 4))
        if q in ends and lo <= ends[q] <= hi:
            tags.append((y(ends[q]), f"{SHORT[q]} {px(ends[q])}", COL[q]))
    if stop and lo <= stop <= hi:
        b.append(k.seg(x(max(0, n - n // 4)), y(stop), w - right, y(stop), k.HOT, 3, True))
        tags.append((y(stop), f"stop {px(stop)}", k.HOT))
    if lo <= now <= hi:
        b.append(k.seg(x(n - 1), y(now), w - right, y(now), k.INK, 2, True))
    tags.append((y(min(max(now, lo), hi)), f"now {px(now)}", k.INK))
    tags.sort()
    ys = [t[0] for t in tags]
    for _ in range(80):
        for i in range(len(ys) - 1):
            d = 29 - (ys[i + 1] - ys[i])
            if d > 0:
                ys[i], ys[i + 1] = ys[i] - d / 2, ys[i + 1] + d / 2
        ys = [min(max(v, top + 12), h - bot - 4) for v in ys]
    for (yy, t, c), y2 in zip(tags, ys, strict=True):
        b.append(k.seg(w - right, yy, w - right + 12, y2, c, 2))
        b.append(k.txt(w - right + 16, y2 + 9, t, 24, c, 700))
    for i, v, t, c in marks:
        if 0 <= i < n:
            b.append(k.dot(x(i), y(v), 9, c))
            left = x(i) > (w - right) * 0.7
            b.append(k.txt(x(i) + (-16 if left else 16), min(y(v) + 30, h - bot - 6) if c == k.CALM else max(y(v) - 18, top + 24), t, 24, c, 700, "end" if left else "start"))
    return k.svg(w, h, "".join(b), label)


def words(sym: str, r: A.Read, open_bar: bool = False) -> tuple[str, str]:
    """(headline, takeaway) in plain words."""
    head = f"{sym} {WORD[r.state]}"
    names = " and ".join(A.NAMES[q] for q in r.touched)
    if r.state == "TURN":
        risk = 100 * (1 - r.stop / r.close)
        return head, (f"It dipped to the {names} line at {px(r.dip)}, then made a higher high on the 4-hour chart. "
                      f"Wrong under {px(r.stop)} ({risk:.1f}% below)."
                      + (" This 4-hour bar is still open: wait for it to close." if open_bar else ""))
    if r.state == "AT LINE":
        return head, (f"Price is at the {names} line. Don't buy the touch: wait for a 4-hour close above the last two days' high.")
    if r.state == "ABOVE":
        q = min(r.lines, key=lambda z: r.lines[z]["gap"])
        return head, f"Buyers since each event are ahead. The first line under it is {A.NAMES[q]}, {px(r.lines[q]['v'])}. A dip there is the next look."
    if r.state == "BELOW":
        q = max(r.lines, key=lambda z: r.lines[z]["gap"])
        return head, f"Buyers since each event are losing. The first line overhead is {A.NAMES[q]}, {px(r.lines[q]['v'])}, where many may sell to get out even."
    if r.state == "MIXED":
        return head, "Some buyers are ahead, some are losing. No clean swing spot now."
    return head, "Needs at least 30 daily bars."


def prof3m(daily: Sequence) -> dict | None:
    """The 3-month volume profile of the daily bars (equity/volume_levels, the compass definition)."""
    from trading_intel.equity.volume_levels import profile

    b3 = daily[-63:]
    return profile(*(np.array([q[i] for q in b3], float) for i in (2, 3, 4, 5)))


def page(sym: str, daily: Sequence, h4: Sequence, r: A.Read, when: str = "", open_bar: bool = False, note: str = "") -> str:
    """``note`` = the lines-up sentence, added to the takeaway."""

    """``when`` labels the price ("Live 10:42 AM"); empty = the last daily close."""
    dn, hn = 130, 70
    d = daily[-dn:]
    dl = {q: r.lines[q]["series"][-dn:] for q in A.KEYS if q in r.lines}
    dm = []
    for q in dl:
        i = r.lines[q]["i"] - (len(daily) - len(d))
        if i >= 0 and q in ("high", "low"):
            dm.append((i, d[i][2] if q == "high" else d[i][3], _md(d[i][0]), k.HOT if q == "high" else k.CALM))
    prof = prof3m(daily)
    title = f"{sym} · average price paid"
    head, take = words(sym, r, open_bar)
    body = [k.h1(head), k.h2("Daily", f"{_md(d[0][0])} to {_md(d[-1][0])}"), chart(d, dl, 356, f"{sym} daily with anchored VWAP lines", dm, now=r.close, prof=prof)]
    if r.has_h4 and len(h4) > 20:
        day_v = {str(b[0])[:10]: i for i, b in enumerate(daily)}
        last_day = str(daily[-1][0])[:10]
        bars4 = [b for b in h4 if str(b[0])[:10] <= last_day]
        cut = max(0, len(bars4) - hn)
        hb = bars4[cut:]
        hl = {q: [r.lines[q]["series"][day_v[str(b[0])[:10]]] if str(b[0])[:10] in day_v else None for b in hb] for q in dl}
        hm = []
        if r.state == "TURN":
            hm = [(r.dip_i - cut, r.dip, "dip", k.CALM), (r.turn_i - cut, bars4[r.turn_i][2], "turn", k.INK)]
        body += [k.h2("4-hour", "same lines, closer look"), chart(hb, hl, 306, f"{sym} 4-hour with the same lines", hm, r.stop, r.close)]
    else:
        body.append(k.para("No 4-hour bars for the last session, so no entry timing."))
    lines = " · ".join(f'<b style="color: {COL[q]}">{SHORT[q]}</b> {"+" if r.lines[q]["gap"] >= 0 else "−"}{abs(100 * r.lines[q]["gap"]):.1f}%' for q in dl)
    if prof:
        where = "above" if r.close > prof["vah"] else "below" if r.close < prof["val"] else "inside"
        lines += f". 3-month volume: most traded at {px(prof['poc'])}, price is {where} the busy zone {px(prof['val'])}–{px(prof['vah'])}"
    five = "5-day average is rising" if r.five_up else "5-day average is falling: stay careful"
    body += [k.para(f"The average buyer since: {lines}. {five}.", 27), k.take("Read:", take + (f" <b>Lines up:</b> {note}" if note else ""))]
    return k.card(title, f"{when or _md(daily[-1][0]) + ' close'} · {px(r.close)}", "".join(body),
                  "Lines show where to look and where you're wrong. No edge in our test.", 1, 1, gap=14)
