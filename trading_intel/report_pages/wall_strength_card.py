"""The ETF strength card (2026-12-22): ten ETFs, four slices of days out + All, walls against five sessions ago. House style
(report_pages/fear_kit): blue = walls moved up, coral = down. Rule and words: greeks/wall_strength.
"""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from datetime import date
from typing import Any

from trading_intel.greeks import wall_strength as w
from trading_intel.report_pages import fear_kit as k

COLS = (*w.SLICES, w.ALL)
ARROW = {1: "▲", -1: "▼", 0: "=", None: "·"}


def num(x: float | None) -> str:
    return "–" if x is None else f"{x:g}"  # noqa: RUF001


def names(rows: list[dict[str, Any]], state: str) -> list[str]:
    return [r["sym"] for r in rows if r["state"] == state]


def listed(xs: list[str], most: int = 4) -> str:
    more = f" and {len(xs) - most} more" if len(xs) > most else ""
    xs = xs[:most]
    return ", ".join(xs) + more if more or len(xs) < 2 else ", ".join(xs[:-1]) + " and " + xs[-1]


def headline(rows: list[dict[str, Any]]) -> str:
    up, dn = names(rows, w.STRONG), names(rows, w.WEAK)
    if not up and not dn:
        return "No ETF is clearly getting stronger or weaker"
    bits = ([f"[{listed(up)} stronger]"] if up else []) + ([f"{{{listed(dn)} weaker}}"] if dn else [])
    return ", ".join(bits)


def so_what(rows: list[dict[str, Any]]) -> str:
    ahead = [r["sym"] for r in rows if r["state"] == w.STRONG and (r["chg"] or 0) <= 0]
    behind = [r["sym"] for r in rows if r["state"] == w.WEAK and (r["chg"] or 0) > 0]
    if ahead or behind:
        a = f"Walls rose while price did not in {listed(ahead)}. " if ahead else ""
        b = f"Walls fell while price rose in {listed(behind)}. " if behind else ""
        return a + b + "That is the part price does not already show."
    return "The walls are only following price here. Nothing new beyond the price change."


def table(rows: list[dict[str, Any]]) -> str:
    st = "line-height: 1.1; padding: 9px 4px; display: flex; flex-direction: column; justify-content: center; gap: 3px"
    h = "".join(f'<div style="font-size: 26px; font-weight: 700; color: {k.MUT}; text-align: {"left" if i == 0 else "center"}">{t}</div>'
                for i, t in enumerate(["5-day price", *[w.LABEL[x] for x in COLS], "Score"]))
    for r in rows:
        chg = "new" if r["chg"] is None else f"{r['chg'] * 100:+.1f}%"
        thin = " · thin" if r["state"] == w.THIN else ""
        h += (f'<div style="{st}"><div style="font-size: 31px; font-weight: 800; color: {k.INK}">{r["sym"]} <span style="font-weight: 600; font-size: 27px">{chg}</span></div>'
              f'<div style="font-size: 24px; color: {k.MUT}">{w.NAMES.get(r["sym"], "")}{thin}</div></div>')
        for x in COLS:
            c = r["slices"].get(x) or {"call": None, "put": None, "moves": (None, None)}
            s = sum(m or 0 for m in c["moves"])
            fg, bg = (k.CALM, k.SKY) if s > 0 else (k.HOT, k.ROSE) if s < 0 else (k.INK, k.HEAD)
            h += (f'<div style="{st}; background: {bg}; text-align: center; font-size: 26px; font-weight: 700; color: {k.INK}">'
                  f'<div>{num(c["call"])} <span style="color: {fg}">{ARROW[c["moves"][0]]}</span></div>'
                  f'<div>{num(c["put"])} <span style="color: {fg}">{ARROW[c["moves"][1]]}</span></div></div>')
        fg = k.CALM if r["state"] == w.STRONG else k.HOT if r["state"] == w.WEAK else k.INK
        h += f'<div style="{st}; text-align: center; font-size: 40px; font-weight: 800; color: {fg}">{"–" if r["score"] is None else format(r["score"], "+d") if r["score"] else "0"}</div>'  # noqa: RUF001
    return f'<div style="display: grid; grid-template-columns: 230px repeat({len(COLS)}, minmax(0, 1fr)) 90px; gap: 6px">{h}</div>'


def order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: (r["score"] is None, -(r["score"] or 0), -(r["chg"] or 0), r["sym"]))


def page(rows: list[dict[str, Any]], day: date) -> str:
    rows = order(rows)
    body = (k.h1(headline(rows))
            + k.para("Columns = days until the options end. Top = call wall, bottom = put wall: the prices with the most option bets above and below. Arrows = against 5 sessions ago.", 26)
            + table(rows) + k.take("So what:", so_what(rows)))
    return k.card("ETF strength from option walls", f"{day:%A} {day:%b} {day.day} · after the close", body,
                  "Score −8 to +8, All not counted. +5 = stronger, −5 = weaker. In test, no signal.", 1, 1, 18)  # noqa: RUF001


def text(rows: list[dict[str, Any]], news: dict[str, str]) -> str:
    rows = order(rows)
    said = ", ".join(f"{s} getting {v}" for s, v in news.items()) or headline(rows).translate(str.maketrans("", "", "[]{}"))
    return f"**ETF option walls:** {said}. {so_what(rows)}"
