"""The vol-control roll-off card (2026-12-20): one 1080x1350 picture in the house style (report_pages/fear_kit).
Bars = fund buying on each of the next ten sessions if they stay quiet; grid = dollars by size of move. Numbers and
words: flows/rolloff_watch.
"""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from typing import Any

from trading_intel.flows import rolloff_watch as w
from trading_intel.report_pages import fear_kit as k


def short(x: float) -> str:
    b = x / 1e9
    return "0" if abs(b) < 0.5 else f"{'+' if b > 0 else '−'}${abs(b):.0f}B"  # noqa: RUF001


def bars(f: dict[str, Any]) -> str:
    rows = f["rows"][:w.AHEAD]
    top = max(max(abs(x["flow"]) for x in rows), 4e9)
    step, base, high = k.W / len(rows), 262, 180
    b = k.seg(0, base, k.W, base, k.MUT)
    for i, x in enumerate(rows):
        cx = step * i + step / 2
        h = max(abs(x["flow"]) / top * high, 4)
        hot = x["flow"] <= -0.5e9
        c = k.HOT if hot else k.CALM if x["major"] else k.BAND
        y = base - h
        b += k.rect(cx - 32, y, 64, h, c, 5)
        b += k.txt(cx, y - 14, short(x["flow"]), 30 if x["major"] else 26, c if x["major"] else k.INK, 800 if x["major"] else 600, "middle")
        if x["major"]:
            b += k.txt(cx, y - 50, f"{x['out_move'] * 100:+.1f}%", 26, k.GOLD, 700, "middle")
        b += k.txt(cx, base + 36, "Today" if x["date"] == f["today"] else f"{x['date']:%a}", 26, k.INK, 800 if x["major"] else 600, "middle")
        b += k.txt(cx, base + 68, w.md(x["date"]), 24, k.MUT, 500, "middle")
    return k.svg(k.W, 336, b, "Fund buying on each of the next ten sessions if they stay quiet")


def moves(f: dict[str, Any]) -> str:
    """Rows = today + the major days near; columns = size of the move, up or down."""
    rows = [f["rows"][0], *[x for x in f["soon"] if x is not f["rows"][0]]]
    if len(rows) < 3:
        rows += [x for x in f["rows"][1:w.AHEAD] if x not in rows][:3 - len(rows)]
        rows.sort(key=lambda x: x["date"])
    st = "font-size: 28px; line-height: 1; padding: 14px 0; text-align: center; font-weight: 700"
    h = f'<div style="{st}; text-align: left; color: {k.MUT}">Move</div>' + "".join(f'<div style="{st}; color: {k.MUT}">±{m * 100:g}%</div>' for m in w.MOVES)
    for x in rows:
        h += f'<div style="{st}; text-align: left; color: {k.INK}">{"Today" if x["date"] == f["today"] else f"{x["date"]:%a} " + w.md(x["date"])}</div>'
        for m in w.MOVES:
            y = x["by_move"][m]
            c, bg = (k.INK, k.HEAD) if abs(y) < 0.5e9 else (k.CALM, k.SKY) if y > 0 else (k.HOT, k.ROSE)
            h += f'<div style="{st}; color: {c}; background: {bg}">{short(y)}</div>'
    return f'<div style="display: grid; grid-template-columns: 190px repeat({len(w.MOVES)}, minmax(0, 1fr)); gap: 8px">{h}</div>'


def page(f: dict[str, Any]) -> str:
    n = f["rows"]
    end = max([i for i, x in enumerate(n[:w.WARN + 1]) if x["major"]] or [0])
    ctx = (f"SPX 1-month swings: {n[0]['rv_before']:.0f} now, {n[end]['rv_after']:.0f} after {w.name(f, n[end]['date'])}. Lower swings let these funds hold more stock."
           if f["soon"] else "Bigger swings force these funds to hold less stock, whichever way the market went.")
    body = (k.h1(w.headline(f)) + k.para(ctx)
            + k.h2("If days stay quiet", "fund buying per day") + bars(f)
            + (k.para(f"{k.bold('Gold %', k.GOLD)} = the big old day that drops out of the 1-month count.", 26)
               if any(x["major"] for x in n[:w.AHEAD]) else "")
            + k.h2("If a day is not quiet", "buying or selling, up or down moves") + moves(f)
            + k.take("So what:", w.so_what(f)))
    t = f["today"]
    return k.card("Vol-control roll-off", f"SPX · {t:%A} {t:%b} {t.day} · before the open", body,
                  f"Closes to {w.md(f['as_of'])}. Quiet = 0.5% a day. Dates exact; dollars assume ${f['aum'] / 1e9:.0f}B of funds.", 1, 1, 20)
