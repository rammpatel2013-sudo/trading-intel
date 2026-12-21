# ruff: noqa: E501
"""Vol-control roll-off watch (2026-12-20). Pure maths + words for the morning Discord post.

Mithil 12/20: "I want this calculator in background and run on NAS, post in discord along with 0DTE card in AM".
Funds that size stock holdings off recent movement must buy when a big old day drops out of the 1-month count and
the market is quiet, and sell when a bigger day comes in. This says WHICH day that happens, the rough dollars, and
how big a move turns it into selling. Same model as flows/vol_control_read (one definition): exposure = 10% / the highest of the
21-day realized vol and the two weighted ones. Blind to direction: +3% and -3% count the same.
Descriptor only (rule 4): dates are exact, dollars sit on assumed fund size. The setup had no price edge when tested
(ledger S7: SPX higher 20 days later half the time).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

from trading_intel.flows import vol_control_read as v

MAJOR = 0.02            # share of the assumed fund money that makes one day "major" (same bar as flow_lean)
BIG_OUT = 0.02          # and the day dropping out must have moved at least this much
AHEAD = 10              # sessions drawn on the card
MOVES = (0.005, 0.01, 0.02, 0.03, 0.05)
WARN = 2                # sessions of warning before a major day


def _flow(rets: list[float], move: float) -> float:
    """Exposure change if the next close is ``move`` away, up or down - the worse of the two."""
    w = v.exposure(rets) or 0.0
    return min((v.exposure([*rets, math.log(1 + s * move)]) or 0.0) - w for s in (1, -1))


def turn_move(rets: list[float]) -> float | None:
    """Smallest move (0.1% steps, up or down) that makes the funds sellers instead of buyers. None above 8%."""
    return next((m / 1000 for m in range(1, 81) if _flow(rets, m / 1000) < 0), None)


def facts(dates: Sequence[date], closes: Sequence[float], today: date, *, aum_usd: float) -> dict[str, Any] | None:
    """The next sessions, one row each: what drops out, the quiet-day flow, the flow per size of move, the turn move.
    Every row assumes quiet days (0.5%) before it. ``stale`` when the last close is not the session before today."""
    c = [float(x) for x in closes]
    if len(c) < 70 or len(dates) != len(c):
        return None
    r = v._rets(c)
    if v.exposure(r) is None or len(r) != len(c) - 1:
        return None
    rows, path, day = [], list(r), dates[-1]
    for k in range(1, 22):
        day = v.sessions_after(day, 1)
        calm = v.CALM_PCT if k % 2 else -v.CALM_PCT          # the same quiet path as calm_path()
        w = v.exposure(path) or 0.0
        out = math.expm1(path[-21])
        nxt = [*path, calm]
        flow = ((v.exposure(nxt) or 0.0) - w) * aum_usd
        rows.append({"date": day, "out_day": dates[len(r) - 21 + k] if k <= 21 else None, "out_move": out,
                     "rv_before": (v.rv(path, 21) or 0) * 100, "rv_after": (v.rv(nxt, 21) or 0) * 100, "flow": flow,
                     "major": flow >= MAJOR * aum_usd and abs(out) >= BIG_OUT,
                     "turn": turn_move(path) if k <= AHEAD else None,
                     "by_move": {m: _flow(path, m) * aum_usd for m in MOVES} if k <= AHEAD else {}})
        path = nxt
    last = ((v.exposure(r) or 0.0) - (v.exposure(r[:-1]) or 0.0)) * aum_usd
    majors = [x for x in rows if x["major"]]
    soon = [x for x in rows[:WARN + 1] if x["major"]]
    return {"as_of": dates[-1], "today": today, "stale": rows[0]["date"] != today, "aum": aum_usd, "rows": rows,
            "majors": majors, "soon": soon, "last_move": math.expm1(r[-1]), "last_flow": last,
            "sold": last <= -MAJOR * aum_usd, "picture": bool(soon) or last <= -MAJOR * aum_usd}


# ---------------------------------------------------------------- words
def usd(x: float) -> str:
    """Whole billions, sign in words is left to the caller."""
    b = abs(x) / 1e9
    return "under $1B" if b < 0.95 else f"~${b:.0f}B"


def name(f: dict[str, Any], d: date) -> str:
    return "today" if d == f["today"] else f"{d:%a}"


def md(d: date) -> str:
    return f"{d.month}/{d.day}"


def side(x: float) -> str:
    return "buying" if x >= 0 else "selling"


def names(f: dict[str, Any]) -> str:
    n = [name(f, x["date"]) for x in f["soon"]]
    return n[0] if len(n) == 1 else ", ".join(n[:-1]) + " and " + n[-1]


def headline(f: dict[str, Any]) -> str:
    """[blue words] = calm / buying, {coral words} = stress / selling."""
    if f["soon"]:
        s = names(f)
        return f"Quiet {s} = [{usd(sum(round(x['flow'] / 1e9) for x in f['soon']) * 1e9)} of fund buying]"
    if f["sold"]:
        return f"Funds likely {{sold {usd(f['last_flow'])}}} after the last big move"
    return "No major roll-off in the next 3 sessions"


def turns(rows: Sequence[dict[str, Any]], f: dict[str, Any]) -> str:
    return ", ".join(f"±{x['turn'] * 100:.1f}% {name(f, x['date'])}" for x in rows if x["turn"])


def so_what(f: dict[str, Any]) -> str:
    if f["soon"]:
        s = turns(f["soon"], f)
        t = f" A move past {s} turns it into selling." if s else ""
        return "A tailwind if the market stays quiet, not a buy signal." + t
    s = turns(f["rows"][:1], f)
    return f"Up or down does not matter, size does. A move past {s} means selling." if s else "Size of the move matters, not its direction."


def text(f: dict[str, Any]) -> str:
    """The Discord message. Major day near or funds just sold: a few lines + the picture. Else one short line."""
    if f["stale"]:
        return f"**Vol-control roll-off** · no read today: our last SPX close is {md(f['as_of'])}."
    t0 = f["rows"][0]
    turn = f"±{t0['turn'] * 100:.1f}%" if t0["turn"] else ""
    if not f["picture"]:
        nx = f["majors"][0] if f["majors"] else None
        s = "**Vol-control roll-off** · nothing major in the next 3 sessions."
        s += (f" Next: {nx['date']:%a} {md(nx['date'])} ({nx['out_move'] * 100:+.1f}% day from {md(nx['out_day'])} drops out)."
              if nx else " None in the next month.")
        return s + (f" Today a move past {turn}, up or down, means fund selling." if turn else "")
    out = [f"**Vol-control roll-off · {f['today']:%a} {md(f['today'])}**"]
    for x in f["soon"]:
        out.append(f"• **{name(f, x['date']).capitalize()} {md(x['date'])}**: the {x['out_move'] * 100:+.1f}% day from {md(x['out_day'])} drops out. "
                   f"Quiet day = {usd(x['flow'])} buying." + (f" Past ±{x['turn'] * 100:.1f}% = selling." if x["turn"] else ""))
    if abs(f["last_flow"]) >= 0.95e9:
        out.append(f"• Last session ({f['last_move'] * 100:+.1f}%): {usd(f['last_flow'])} {side(f['last_flow'])}.")
    if turn and not (f["soon"] and f["soon"][0]["date"] == f["today"]):
        out.append(f"• Today: a move past {turn}, up or down, means selling.")
    return "\n".join([*out, "Dates are exact, dollars are rough. Not a signal."])
