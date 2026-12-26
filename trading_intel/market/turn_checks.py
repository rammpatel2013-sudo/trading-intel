"""Turn watch - THE table of top and bottom signs (created 2026-12-24). One line per sign; everything else reads it.

Mithil 12/24: "identify tops and bottoms: technical, Norseman, divergence, fixed strike vol, VIX/VVIX, VIX curve, breadth,
Stockbee for now, we add more as we find them ... one source of truth". A new idea = one new Check below, never its own
alert. The Safety tab card, the Auction tab line, the Discord post and the saved row (signals TURN_WATCH) all use CHECKS.

Bottom signs count only while the S&P is 5%+ under its 1-year closing high, top signs only within 2% of it (breadth:
while the S&P is above its 200-day). Grades: good / small = beat the same market state without the sign; none = did not;
untested = no test yet. "none" and "untested" are shown grey and never alert. No combined score: many signs share a
cause and the combination is untested. Pure functions, no database, no network. Conditions, not trade signals (rule 4).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from trading_intel.market.big_day import HOLD_DAYS, big_days
from trading_intel.market.turn_details import DETAILS
from trading_intel.prices.technicals import rsi

BOTTOM, TOP = "bottom", "top"
GOOD, SMALL, NONE, UNTESTED = "good", "small", "none", "untested"
KEEP = 20          # sessions a sign stays on after it fired
QUIET = 10         # a repeat within this many sessions is the same event
OFF_BOTTOM, OFF_TOP = -5.0, -2.0
LINE = 0.90        # Norseman Bull/Bear line = 10% under the highest intraday high


@dataclass(frozen=True)
class Check:
    key: str
    side: str
    group: str          # the input family Mithil named
    sign: str           # plain words
    rule: str           # exact rule
    grade: str
    numbers: str        # what the test said
    owner: str          # database table the numbers come from
    calc: Callable[[Data], Sign] = field(repr=False)

    @property
    def alerts(self) -> bool:
        return self.grade in (GOOD, SMALL)


@dataclass
class Data:
    """Daily series on the S&P's sessions, oldest first. A missing input stays NaN / None and shows as "no data"."""
    px: pd.DataFrame                              # index = date; high, low, close, rsp, qqew, vix, vvix, vix9d, vix3m
    adv5: pd.Series | None = None                 # 5-day average of rising stocks per 1,000
    washouts: Sequence[date] = ()
    panics: Sequence[date] = ()                   # Lowry 90% down days
    up4: pd.Series | None = None                  # stocks up / down 4%+ (NYSE + Nasdaq)
    down4: pd.Series | None = None
    bottom_watch: dict[str, Any] | None = None    # newest signals BOTTOM_WATCH payload
    week_end: bool = False                        # the last session is the last one of its week


@dataclass
class Sign:
    fires: pd.Series                 # True on the sessions the rule was met
    value: pd.Series | None = None   # the number behind it
    fmt: str = "{:.0f}"
    toward: int = 1                  # +1 = a higher number is closer to the sign
    note: str = ""                   # replaces the number when set
    have: bool = True


# ------------------------------------------------------------------ building blocks
def off_high(c: pd.Series) -> pd.Series:
    return (c / c.rolling(252, min_periods=60).max() - 1) * 100


def divergence(c: pd.Series, r: pd.Series, side: int) -> pd.Series:
    """side +1: a 20-day closing high with RSI 3+ points under its peak 5-40 sessions ago; -1 = the mirror at a low."""
    x, q = c.to_numpy() * side, r.to_numpy() * side
    out = np.zeros(len(x), bool)
    for i in range(60, len(x)):
        if x[i] < x[i - 19:i + 1].max() or np.isnan(q[i - 40:i + 1]).any():
            continue
        j = i - 40 + int(np.argmax(q[i - 40:i - 4]))
        out[i] = x[j] < x[i] and q[j] > q[i] + 3
    return pd.Series(out, c.index)


def big_day_now(d: Data) -> dict[str, Any] | None:
    """The newest big day while it matters: judged in the last KEEP sessions and price not back under the pre-jump low."""
    ev = big_days(d.px["close"])
    if not ev:
        return None
    e, ix = ev[-1], d.px.index
    if len(ix) - 1 - ix.get_loc(e["done"]) > KEEP:
        return None
    i = ix.get_loc(e["day"])
    low = float(d.px["low"].iloc[max(0, i - KEEP):i + 1].min())
    return {**e, "low": low, "lost": bool(d.px["close"].iloc[i:].min() < low)}


def _none(d: Data) -> pd.Series:
    return pd.Series(False, d.px.index)


def _missing(d: Data, note: str = "") -> Sign:
    return Sign(_none(d), note=note, have=False)


def _on(d: Data, days: Sequence[date]) -> pd.Series:
    s = set(days)
    return pd.Series([x in s for x in d.px.index], d.px.index)


def _has(d: Data, *cols: str) -> bool:
    """The last session carries every column (yesterday's number is never shown as today's)."""
    return all(c in d.px and pd.notna(d.px[c].iloc[-1]) for c in cols)


# ------------------------------------------------------------------ bottom signs
def _b_rsi(d: Data) -> Sign:
    r = rsi(d.px["close"])
    return Sign(r < 30, r, "RSI {:.0f}", -1)


def _b_big(d: Data) -> Sign:
    ev = big_days(d.px["close"])
    e = big_day_now(d)
    note = "no big day" if e is None else {
        "watching": f"held {len(e['closes'])} of {HOLD_DAYS}", "failed": f"failed, {len(e['closes'])} closes in",
        "held": f"held {HOLD_DAYS} of {HOLD_DAYS}"}[e["state"]]
    return Sign(_on(d, [x["done"] for x in ev if x["state"] == "held"]), note=note)


def _b_norse(d: Data) -> Sign:
    c, line = d.px["close"], LINE * d.px["high"].cummax()
    wk = [x.isocalendar()[:2] for x in c.index]
    fire = np.zeros(len(c), bool)
    for i in range(len(c)):
        last = wk[i + 1] != wk[i] if i + 1 < len(c) else d.week_end
        if last:
            j = i
            while j > 0 and wk[j - 1] == wk[i]:
                j -= 1
            fire[i] = d.px["low"].iloc[j:i + 1].min() <= 1.01 * line.iloc[i] and c.iloc[i] >= line.iloc[i]
    return Sign(pd.Series(fire, c.index), (c / line - 1) * 100, "{:+.1f}% from the line", -1)


def _b_div(d: Data) -> Sign:
    r = rsi(d.px["close"])
    return Sign(divergence(d.px["close"], r, -1), r, "RSI {:.0f}", 1)


def _b_fixed(d: Data) -> Sign:
    p = d.bottom_watch
    if not p or p.get("day") != d.px.index[-1].isoformat():
        return _missing(d, f"last run {date.fromisoformat(p['day']):%b %d}" if p and p.get("day") else "")
    word = {"idle": "nothing yet", "watch": "watching the drop", "trade": "bounce running"}.get(p.get("state"), p.get("state") or "")
    e = p.get("entry") or {}
    if e.get("pnl") is not None:
        word = f"bounce {100 * e['pnl']:+.1f}%"
    days = {x["day"] for x in p.get("log") or [] if x.get("event") in ("watch", "wait", "cut")} | set(p.get("fires") or [])
    return Sign(_on(d, [date.fromisoformat(x) for x in days]), note=word)


def _b_vvix(d: Data) -> Sign:
    if not _has(d, "vvix"):
        return _missing(d)
    v = d.px["vvix"]
    hi = v.rolling(10, min_periods=5).max()
    return Sign((hi >= 110) & (v <= 0.9 * hi), v, "VVIX {:.0f}", -1)


def _curve(d: Data) -> pd.Series:
    return d.px["vix9d"] / d.px["vix"]


def _b_curve(d: Data) -> Sign:
    if not _has(d, "vix", "vix9d"):
        return _missing(d)
    r = _curve(d).dropna()
    over = (r > 1).astype(int)
    run = over.groupby((over == 0).cumsum()).cumsum()
    f = ((run.shift(1) >= 3) & (r <= 1)).reindex(d.px.index, fill_value=False)
    return Sign(f, _curve(d), "9-day / VIX {:.2f}", -1)


def _b_breadth(d: Data) -> Sign:
    if d.adv5 is None or d.adv5.empty or d.adv5.index[-1] != d.px.index[-1]:
        return _missing(d)
    return Sign(_on(d, [*d.washouts, *d.panics]), d.adv5.reindex(d.px.index), "{:.0f} of 1,000 rising", -1)


def ratio10(d: Data) -> pd.Series | None:
    if d.up4 is None or d.up4.empty or d.up4.index[-1] != d.px.index[-1]:
        return None
    return (d.up4.rolling(10).sum() / d.down4.rolling(10).sum()).reindex(d.px.index)


def _b_stock(d: Data) -> Sign:
    r = ratio10(d)
    if r is None:
        return _missing(d)
    return Sign((r >= 2) & (r.shift(1) < 2), r, "10-day ratio {:.2f}", 1)


# ------------------------------------------------------------------ top signs
def _t_rsi(d: Data) -> Sign:
    r = rsi(d.px["close"])
    return Sign(r > 70, r, "RSI {:.0f}", 1)


def _t_norse(d: Data) -> Sign:
    if not _has(d, "rsp"):
        return _missing(d)
    c, r = d.px["close"], d.px["rsp"]
    lag = (r.rolling(10).max() / r.rolling(60).max() - 1) * 100
    return Sign((c >= c.rolling(60).max()) & (lag < -0.5), lag, "average stock {:+.1f}% from its high", -1)


def _t_div(d: Data) -> Sign:
    r = rsi(d.px["close"])
    return Sign(divergence(d.px["close"], r, 1), r, "RSI {:.0f}", -1)


def _t_fixed(d: Data) -> Sign:
    return Sign(_none(d), note="not used, failed its test")


def _t_vvix(d: Data) -> Sign:
    if not _has(d, "vvix"):
        return _missing(d)
    c, g = d.px["close"], (d.px["vvix"] / d.px["vvix"].shift(10) - 1) * 100
    return Sign((g >= 10) & (c >= c.shift(10)), g, "VVIX {:+.0f}% in 10 days", 1)


def _t_curve(d: Data) -> Sign:
    if not _has(d, "vix", "vix3m"):
        return _missing(d)
    r = d.px["vix"] / d.px["vix3m"]
    g = r - r.shift(10)
    return Sign(g >= 0.05, g, "VIX / VIX3M {:+.2f} in 10 days", 1)


def _t_breadth(d: Data) -> Sign:
    if not _has(d, "rsp", "qqew"):
        return _missing(d)
    gap = pd.concat([(d.px[s] / d.px[s].rolling(200).mean() - 1) * 100 for s in ("rsp", "qqew")], axis=1).min(axis=1, skipna=False)
    c = d.px["close"]
    return Sign((c > c.rolling(200).mean()) & (gap < 0), gap, "average stock {:+.1f}% vs its 200-day", -1)


def _t_stock(d: Data) -> Sign:
    r = ratio10(d)
    if r is None:
        return _missing(d)
    return Sign((r < 0.5) & (r.shift(1) >= 0.5), r, "10-day ratio {:.2f}", -1)


# ------------------------------------------------------------------ THE TABLE
CHECKS: tuple[Check, ...] = (
    Check("b_fixed", BOTTOM, "Fixed strike vol", "The S&P falls, but same-strike vol and put skew stop rising",
          "SPX bottom watch: 5-day drop in the worst 25%, VIX up, same-strike vol and put skew not up", SMALL,
          "+4.25% in 20 days, 75% up, 21 cases since 2019. Fails in long bear markets", "signals BOTTOM_WATCH", _b_fixed),
    Check("b_big", BOTTOM, "Technical", "Big-day hold: a +3% day, and the next 3 closes hold it",
          "S&P closes up 3%+ and still under its 200-day; closes 1, 2 and 3 all at or above that close", SMALL,
          "New low later 24% vs 79% when it failed; up 69% vs 52% after 60 sessions (29 and 56 cases since 1970). April 2025 failed and was still a bottom",
          "equity_bars", _b_big),
    Check("b_rsi", BOTTOM, "Technical", "RSI under 30", "14-day RSI of the S&P close under 30", SMALL,
          "Up 77% vs 67% after 60 sessions, 47 cases since 1990, but a new low came first 85% of the time", "equity_bars", _b_rsi),
    Check("b_vvix", BOTTOM, "VIX / VVIX", "VVIX topped 110 and is 10% off its peak",
          "10-day high of VVIX at 110+, today 10%+ under it", SMALL, "Up 80% vs 72% after 60 sessions, 30 cases since 2006", "vix_data", _b_vvix),
    Check("b_curve", BOTTOM, "VIX curve", "9-day VIX back under VIX after 3+ days above",
          "VIX9D / VIX over 1.00 for 3+ closes, then 1.00 or less", SMALL, "Up 84% vs 80% after 60 sessions, 37 cases since 2011", "vix_data", _b_curve),
    Check("b_breadth", BOTTOM, "Breadth", "Washout: almost everything is sold",
          "5-day average of rising stocks 300 or less of 1,000, or a Lowry 90% down day", SMALL,
          "Washout: up 68% vs 63% after 4 weeks (62 cases). No better since 2017", "breadth_snapshots", _b_breadth),
    Check("b_norse", BOTTOM, "Norseman", "Tests the line 10% under the high and holds it for the week",
          "Week's low within 1% of 0.90 x the highest high, weekly close at or above it", SMALL,
          "Up 78% vs 67% after 60 sessions, 41 cases since 1990. No help before 1990", "equity_bars", _b_norse),
    Check("b_stock", BOTTOM, "Stockbee", "Big up-movers beat big down-movers 2 to 1",
          "10-day count of stocks up 4%+ over stocks down 4%+ reaches 2.0", UNTESTED, "", "breadth_snapshots", _b_stock),
    Check("b_div", BOTTOM, "Divergence", "Lower price, higher RSI",
          "20-day closing low with RSI 3+ points above its low of 5-40 sessions ago", NONE,
          "Up 64% vs 67%, 45 cases: no better than any other day in a drop", "equity_bars", _b_div),
    Check("t_breadth", TOP, "Breadth", "S&P above its 200-day, average stock below",
          "S&P over its 200-day while RSP or QQEW is under its own", GOOD,
          "8%+ fall within 60 days 29-39% vs 12.5%", "equity_bars", _t_breadth),
    Check("t_norse", TOP, "Norseman", "New S&P high, the average stock does not confirm",
          "60-day closing high while RSP's 10-day best is 0.5%+ under its 60-day best", SMALL,
          "8%+ fall within 40 days 25% vs 8%, only 20 cases since 2003", "equity_bars", _t_norse),
    Check("t_curve", TOP, "VIX curve", "The VIX curve flattens near a high",
          "VIX / VIX3M up 0.05+ in 10 sessions", SMALL, "5%+ fall within 40 days 30% vs 20%, 81 cases since 2009", "vix_data", _t_curve),
    Check("t_stock", TOP, "Stockbee", "Big down-movers beat big up-movers 2 to 1",
          "10-day count of stocks up 4%+ over stocks down 4%+ falls under 0.5", UNTESTED, "", "breadth_snapshots", _t_stock),
    Check("t_rsi", TOP, "Technical", "RSI over 70", "14-day RSI of the S&P close over 70", NONE,
          "5%+ fall 19% vs 19%, 80 cases since 1990", "equity_bars", _t_rsi),
    Check("t_div", TOP, "Divergence", "Higher price, lower RSI",
          "20-day closing high with RSI 3+ points under its peak of 5-40 sessions ago", NONE, "5%+ fall 21% vs 19%, 138 cases since 1990",
          "equity_bars", _t_div),
    Check("t_vvix", TOP, "VIX / VVIX", "VVIX rises with price", "VVIX up 10%+ in 10 sessions while the S&P is up", NONE,
          "5%+ fall 24% vs 21%, 55 cases since 2006", "vix_data", _t_vvix),
    Check("t_fixed", TOP, "Fixed strike vol", "Mirror of the bottom sign", "not computed", NONE, "Failed in the 12/19 test",
          "signals BOTTOM_WATCH", _t_fixed),
)
BY_KEY = {c.key: c for c in CHECKS}


# ------------------------------------------------------------------ reading the table
def _gate(c: Check, px: pd.DataFrame) -> pd.Series:
    if c.key in ("b_big", "t_breadth"):      # their own rule already holds the market state
        return pd.Series(True, px.index)
    off = off_high(px["close"])
    return off <= OFF_BOTTOM if c.side == BOTTOM else off >= OFF_TOP


def fired(c: Check, d: Data) -> tuple[Sign, pd.Series]:
    """The sign, and the sessions it counts on (rule met and the S&P in the sign's zone)."""
    s = c.calc(d)
    return s, (s.fires.fillna(False).astype(bool) & _gate(c, d.px).fillna(False)) if s.have else s.fires


def event_days(f: pd.Series) -> list[int]:
    """Row numbers where a new event starts (no fire in the QUIET sessions before)."""
    out, last = [], -10**6
    for i in np.flatnonzero(f.to_numpy()):
        if i - last > QUIET:
            out.append(int(i))
        last = i
    return out


def evaluate(d: Data) -> dict[str, Any]:
    """Everything the card, the post and the saved row need for the last session of ``d``."""
    px = d.px
    n, today = len(px), px.index[-1]
    off = float(off_high(px["close"]).iloc[-1])
    rows = []
    for c in CHECKS:
        s, f = fired(c, d)
        hit = np.flatnonzero(f.to_numpy())
        ago = n - 1 - int(hit[-1]) if len(hit) else None
        val = trend = num = None
        if s.have and s.value is not None and pd.notna(s.value.iloc[-1]):
            now = float(s.value.iloc[-1])
            val, num = s.fmt.format(now), round(now, 4)
            was = float(s.value.iloc[-6]) if n > 5 and pd.notna(s.value.iloc[-6]) else None
            if was is not None:
                move = (now - was) * s.toward
                trend = "same" if abs(move) < 0.02 * max(abs(now), abs(was), 1e-9) else "closer" if move > 0 else "further"
        ev = event_days(f)
        rows.append({"key": c.key, "side": c.side, "grade": c.grade, "on": bool(s.have and ago is not None and ago <= KEEP),
                     "data": s.have, "fired": px.index[hit[-1]].isoformat() if len(hit) else None,
                     "new": bool(s.have and ev and ev[-1] == n - 1), "value": s.note or val or "", "num": num, "trend": trend})
    b = big_day_now(d)
    if b:
        b = {**b, "day": b["day"].isoformat(), "done": b["done"].isoformat()}
    side = BOTTOM if off <= OFF_BOTTOM else TOP if off >= OFF_TOP else None
    return {"day": today.isoformat(), "close": round(float(px["close"].iloc[-1]), 2), "off_high": round(off, 1), "side": side,
            "checks": rows, "big_day": b, "no_data": [r["key"] for r in rows if not r["data"]]}


def news(p: dict[str, Any]) -> list[tuple[str, str]]:
    """What is worth a post tonight, as (key, words): tested signs that newly fired, and a big-day hold that starts or fails."""
    out = []
    for r in p["checks"]:
        c = BY_KEY[r["key"]]
        if r["new"] and c.alerts:
            x = DETAILS[c.key]
            out.append((c.key, f"**{'Bottom' if c.side == BOTTOM else 'Top'} sign, {c.group}: {c.sign}** ({r['value']})\n"
                               f"What it means: {x.means}\nWhat usually came next: {x.then} {c.numbers}.\n"
                               f"What to watch: {x.watch}\nWhat proves it wrong: {x.wrong}"))
    b = p.get("big_day")
    if b and b["day"] == p["day"]:
        out.append(("big_start", f"**Big-day hold started:** up {b['ret']:.1f}%, still under the 200-day. The next {HOLD_DAYS} closes must stay at or above {b['line']:,.0f}."))
    elif b and b["state"] == "failed" and b["done"] == p["day"]:
        out.append(("big_failed", f"**Big-day hold failed:** closed under {b['line']:,.0f}. In past cases 79% of these bounces went on to a new low."))
    return out


def headline(p: dict[str, Any]) -> str:
    on = [r for r in p["checks"] if r["on"] and BY_KEY[r["key"]].alerts and r["side"] == p["side"]]
    where = f"S&P {p['close']:,.0f}, {abs(p['off_high']):.1f}% under its 1-year high"
    if p["side"] is None:
        return f"{where}: in between, too far from the high for top signs and not down enough for bottom signs."
    names = ", ".join(dict.fromkeys(BY_KEY[r["key"]].group for r in on))
    return f"{where}. {'Bottom' if p['side'] == BOTTOM else 'Top'} signs on: {names or 'none'}."


def text(p: dict[str, Any], why: Sequence[str]) -> str:
    """The Discord words."""
    lines = [f"**Turn watch, {date.fromisoformat(p['day']):%b %d}**", headline(p), *[f"\n{w}" for w in why], ""]
    if p["no_data"]:
        lines.append("No data today: " + ", ".join(f"{BY_KEY[k].group} ({BY_KEY[k].side})" for k in p["no_data"]) + ".")
    lines.append("_Signs, not a trade call. Bottom signs often come early. Full table: Safety tab._")
    return "\n".join(lines)
