"""One phone card for the top-1,000 breadth trigger (2026-12-21), house "Night" style (fear_kit)."""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from trading_intel.market import breadth_thrust as bt
from trading_intel.report_pages import fear_kit as k


def chart(path: Sequence[float], days: Sequence[date], w: int = k.W, h: int = 400) -> str:
    left, right, top, bot = 70, 26, 24, 50
    lo, hi = min(150.0, min(path) - 20), max(800.0, max(path) + 30)
    x = lambda i: left + (w - left - right) * i / max(len(path) - 1, 1)  # noqa: E731
    y = lambda v: top + (h - top - bot) * (hi - v) / (hi - lo)  # noqa: E731
    b = k.rect(left, top, w - left - right, y(bt.LEVEL) - top, k.SKY)
    b += k.rect(left, y(bt.LOW), w - left - right, h - bot - y(bt.LOW), k.ROSE)
    b += k.seg(left, y(300), w - right, y(300), k.HOT, 4, dash=True) + k.txt(left - 12, y(300) + 9, 300, 26, k.HOT, 800, "end")
    b += k.txt(left + 14, h - bot - 12, "washout zone", 26, k.HOT, 700)
    for v in (500,):
        b += k.seg(left, y(v), w - right, y(v)) + k.txt(left - 12, y(v) + 9, v, 24, k.MUT, a="end")
    b += k.seg(left, y(700), w - right, y(700), k.CALM, 4, dash=True) + k.txt(left - 12, y(700) + 9, 700, 26, k.CALM, 800, "end")
    b += k.txt(left + 14, y(700) - 14, "signal zone", 26, k.CALM, 700)
    b += k.path([(x(i), y(v)) for i, v in enumerate(path)], k.INK, 5)
    b += k.dot(x(len(path) - 1), y(path[-1]), 13, k.HOT if path[-1] <= bt.LOW else k.CALM)
    for i, a in ((0, "start"), (len(path) // 2, "middle"), (len(path) - 1, "end")):
        b += k.txt(x(i), h - 10, f"{days[i]:%b} {days[i].day}", 24, k.MUT, a=a)
    return k.svg(w, h, b, "5-day average of rising stocks per 1,000 against the 700 line")


def card(r: dict) -> str:
    y, m = bt.HISTORY["rows"][3], bt.HISTORY["rows"][1]
    body = (k.h1("Most big stocks are [rising together]")
            + k.para("5-day average of how many of the 1,000 biggest US stocks closed higher.", 28)
            + chart(r["path"], r["days"])
            + k.grid(2, k.tile(f"{r['avg']}", "5-day average", f"Signal line is 700. {r['adv']} rose on the day."),
                     k.tile(f"{y[2]}% up", "S&amp;P a year later", f"Average {y[1]:+.1f}%. Any day: {y[4]}% up, {y[3]:+.1f}%."))
            + k.take("What to do with it:", f"a reason to add swing trades slowly. No help for the next month: {m[2]}% up after 4 weeks, any day {m[4]}%.")
            + k.para(f"<b>Where this comes from:</b> the rule in the post you shared on 12/21/2026 with Signal Sigma charts. Test: our own data, {bt.HISTORY['n']} cases since {bt.HISTORY['since']}, too few to be sure.", 26))
    return k.card("Breadth signal fired", f"{r['day']:%A, %B} {r['day'].day}, {r['day'].year}", body,
                  "Top 1,000 by size, S&amp;P 1500 members. Before 2023: 70% of 270 to 550 stocks.", 1, 1, 20)


def card_low(r: dict) -> str:
    h = bt.LOW_HISTORY
    body = (k.h1("Almost everything is being {sold at once}")
            + k.para(f"5-day average of how many of the 1,000 biggest US stocks closed higher. The S&amp;P is {abs(r['off']):.0f}% under its high.", 28)
            + chart(r["path"], r["days"], h=360)
            + k.grid(3, k.tile(f"{r['avg']}", "5-day average", "Washout line is 300.", hot=True),
                     k.tile(f"{h['up4w']}% up", "4 weeks later", f"Any correction day: {h['base_up']}%."),
                     k.tile(f"{h['fell5']}%", "fell 5% more", "Within those 4 weeks, so it can be early.", hot=True))
            + k.take("What to do with it:", "start watching for the turn. Not a buy by itself: the SPX bottom watch has the buy and cut steps.")
            + k.para(f"<b>Where this comes from:</b> your 300 line (12/21/2026), on the count from the post you shared with Signal Sigma charts. Test: our own data, {h['n']} cases since {h['since']}. Since 2017 it did no better than any correction day.", 26))
    return k.card("Washout alert", f"{r['day']:%A, %B} {r['day'].day}, {r['day'].year}", body,
                  "Top 1,000 by size, S&amp;P 1500 members. Before 2023: 270 to 550 stocks.", 1, 1, 20)
