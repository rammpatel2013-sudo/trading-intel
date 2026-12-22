# ruff: noqa: E501
"""The option-levels card for one stock: net gamma by strike with the call wall, put wall, gamma flip and vanna flip
(2026-12-21, house style Night, Gamma Lab layout). Numbers: greeks/stock_levels.py. No I/O.
"""
from __future__ import annotations

from datetime import date

from trading_intel.greeks.stock_levels import Levels
from trading_intel.report_pages import fear_kit as k

LINE = {"call": k.CALM, "put": k.HOT, "gflip": k.GOLD, "vflip": "#C9A7FF", "now": k.INK}


def px(v: float) -> str:
    return f"{v:,.0f}" if v >= 1000 else f"{v:,.2f}"


def pct(v: float | None, s: float) -> str:
    return "" if v is None else f"{'+' if v >= s else '−'}{abs(100 * (v / s - 1)):.1f}%"


def money(v: float) -> str:
    a = abs(v)
    return f"${a / 1e9:.1f}B" if a >= 1e9 else f"${a / 1e6:.1f}M" if a >= 1e6 else f"${a / 1e3:.0f}K"


def _md(d: date) -> str:
    return f"{d:%b} {d.day}"


def ladder(sym: str, L: Levels, h: int = 400) -> str:
    """Price runs down the chart to scale; bars = net $ gamma per 1% at each strike (blue right = +, coral left = -)."""
    w, right = k.W, 250
    S = L.spot
    marks = {"call": L.call_wall, "put": L.put_wall, "gflip": L.gamma_flip, "vflip": L.vanna_flip}
    ys = [v for v in marks.values() if v] + [S - 1.3 * L.em, S + 1.3 * L.em]
    lo, hi = min(ys), max(ys)
    lo, hi = max(lo, S * 0.6), min(hi, S * 1.6)
    pad = (hi - lo) * 0.04
    lo, hi = lo - pad, hi + pad
    top, bot = 8, 8
    y = lambda v: top + (h - top - bot) * (hi - v) / (hi - lo)  # noqa: E731
    x0, half = (w - right) / 2, (w - right) / 2 - 16
    rows = {s: v for s, v in L.by_strike.items() if lo <= s <= hi}
    big = max((abs(v) for v in rows.values()), default=1.0) or 1.0
    bh = max(3.0, min(22.0, (h - top - bot) / max(len(rows), 1) * 0.72))
    b = [k.rect(0, top, w - right, h - top - bot, "#15202A"),
         k.rect(0, y(S + L.em), w - right, y(S - L.em) - y(S + L.em), k.SKY)]
    for s, v in sorted(rows.items()):
        ln = half * abs(v) / big
        b.append(k.rect(x0 if v >= 0 else x0 - ln, y(s) - bh / 2, ln, bh, k.CALM if v >= 0 else k.HOT, 2))
    b.append(k.seg(x0, top, x0, h - bot, k.GRID, 2))
    b.append(k.txt(14, y(S + L.em) + 30, "±1 expected move", 24, k.MUT))
    tags = []
    for key, name in (("call", "call wall"), ("put", "put wall"), ("gflip", "gamma flip"), ("vflip", "vanna flip")):
        v = marks[key]
        if v and lo <= v <= hi:
            b.append(k.seg(0, y(v), w - right, y(v), LINE[key], 4 if key in ("call", "put") else 3, key in ("gflip", "vflip")))
            tags.append((y(v), f"{name} {px(v)}", LINE[key]))
    b.append(k.seg(0, y(S), w - right, y(S), k.INK, 2))
    b.append(k.dot(w - right - 8, y(S), 9, k.INK))
    tags.append((y(S), f"now {px(S)}", k.INK))
    tags.sort()
    yy = [t[0] for t in tags]
    for _ in range(80):
        for i in range(len(yy) - 1):
            d = 31 - (yy[i + 1] - yy[i])
            if d > 0:
                yy[i], yy[i + 1] = yy[i] - d / 2, yy[i + 1] + d / 2
        yy = [min(max(v, top + 12), h - bot - 4) for v in yy]
    for (y0, t, c), y2 in zip(tags, yy, strict=True):
        b.append(k.seg(w - right, y0, w - right + 12, y2, c, 2))
        b.append(k.txt(w - right + 16, y2 + 9, t, 25, c, 700))
    return k.svg(w, h, "".join(b), f"{sym} net gamma by strike with walls and flips")


def words(sym: str, L: Levels) -> tuple[str, str]:
    S, gf = L.spot, L.gamma_flip
    lo, hi = L.put_wall, L.call_wall
    rng = f"The option piles frame {px(lo)} to {px(hi)} into {_md(L.expiries[-1])}. " if lo and hi else ""
    if gf is None:
        side = "long" if L.gex >= 0 else "short"
        head = f"{sym}: {'[no gamma flip near]' if side == 'long' else '{no gamma flip near}'}"
        return head, rng + f"Gamma is {side} across the whole range: moves {'tend to slow' if side == 'long' else 'can run'}."
    if S >= gf:
        return f"{sym} is [above the gamma flip]", rng + f"Above {px(gf)} dealer hedging tends to slow moves. A close under {px(gf)} would change that."
    return f"{sym} is {{under the gamma flip}}", rng + f"Under {px(gf)} dealer hedging can speed moves up. A close back over {px(gf)} would calm it."


def page(sym: str, L: Levels, when: str, note: str = "") -> str:
    S = L.spot
    head, take = words(sym, L)
    exp = " · ".join(_md(e) for e in L.expiries)
    sub = f"{len(L.expiries)} expir{'y' if len(L.expiries) == 1 else 'ies'}: {exp}" + (" (none inside 21 days)" if L.fallback else "")
    t = []
    for key, title, v, hot, say in (
        ("call", "Call wall", L.call_wall, False, "Biggest call pile above. Moves up tend to slow here."),
        ("put", "Put wall", L.put_wall, True, "Biggest put pile below. Drops tend to slow here."),
        ("gflip", "Gamma flip", L.gamma_flip, bool(L.gamma_flip and S < L.gamma_flip), "Above: calmer. Below: moves can run."),
        ("vflip", "Vanna flip", L.vanna_flip, bool(L.vanna_flip and S < L.vanna_flip), "Falling option prices help above it, hurt below."),
    ):
        num = px(v) if v else "none"
        t.append(k.tile(num, f"{title} {pct(v, S)}", say, hot))
    gx = f"Net gamma at the price: {k.bold(money(L.gex), k.CALM if L.gex >= 0 else k.HOT)} per 1% move ({'long: dampens' if L.gex >= 0 else 'short: amplifies'})."
    body = "".join([k.h1(head), k.h2("Nearest expiry" if L.fallback else "Next 21 days", sub), ladder(sym, L), k.grid(2, *t), k.para(gx, 27), k.take("Read:", take + (f" <b>Lines up:</b> {note}" if note else ""))])
    return k.card(f"{sym} · option levels", f"{when} · {px(S)}", body,
                  "OI + today's volume · calls +, puts − is an assumption", 1, 1, gap=14)
