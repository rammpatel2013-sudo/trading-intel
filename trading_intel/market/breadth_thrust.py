"""Top-1,000 breadth line (2026-12-21): 5-day average of how many of the 1,000 biggest US stocks rose, against 700.

Mithil 12/21 18:48 (post shared with two Signal Sigma charts): "top 1000 US listed stocks, how many are advancing on any
given day, 5 day EMA, trigger the first time the EMA reads higher than 700". 21:14: "breadth line. Only fire alert in
discord risk page with reference where this come from".

    universe = the 1,000 largest S&P 500 / 400 / 600 members by the day before's market cap (equity_bars.market_cap)
    count    = names closing higher, per 1,000 names with a price; stored in breadth_snapshots, source "top1000"
    line     = 5-day exponential average of that count
    TRIGGER  = the line crosses above 700 with no reading above 700 in the 63 sessions before
    WASHOUT  = 21:33 "300 and below should be an alert too, to find close to bottom for correction mean reversal":
               the line at 300 or less while the S&P (SPY close) is 5%+ under its 1-year high; armed again above 500.
               Test (LOW_HISTORY, 62 cases since 2007): 4 weeks later +2.2% vs +1.1% on any correction day, but 31% fell
               another 5%+, and since 2017 it was no better than any correction day (+0.7% vs +1.6%). Waiting
               for the line to pass 500 again did not help (+0.8%). Watch, not buy.
Our test (HISTORY) is context, not proof: 15 cases. Pure functions on rows oldest first. Descriptor (rule 4).
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import numpy as np
import pandas as pd

SOURCE, TOP, LEVEL, SPAN, QUIET, MIN_NAMES = "top1000", 1000, 700.0, 5, 63, 950
# SPY price return after a first trigger. 2007 -> 2026: 270-550 mostly large stocks before 2023, so 70% of them = 700.
HISTORY = {"n": 15, "since": 2007, "rows": (("2 weeks", -0.1, 67, 0.4, 62), ("4 weeks", 1.4, 60, 0.8, 65),
                                            ("6 months", 7.8, 80, 5.0, 74), ("12 months", 14.3, 87, 10.3, 80))}
LOW, REARM, OFF_HIGH = 300.0, 500.0, -5.0
LOW_HISTORY = {"n": 62, "since": 2007, "avg4w": 2.2, "up4w": 68, "base_avg": 1.1, "base_up": 63, "fell5": 31, "late": 0.7, "late_base": 1.6}


def count_days(bars: pd.DataFrame, sessions: Sequence[date]) -> list[dict]:
    """bars {symbol, date, close, market_cap} -> one {ts, advancers, decliners, n} per session (first one has no change)."""
    idx = pd.Index(list(sessions))
    close = bars.pivot(index="date", columns="symbol", values="close").reindex(idx)
    cap = bars.pivot(index="date", columns="symbol", values="market_cap").reindex(idx).astype(float)
    big = cap.ffill(limit=3).shift(1).rank(axis=1, ascending=False) <= TOP
    chg = (close.astype(float) / close.astype(float).shift(1) - 1).where(big)
    return [{"ts": d, "advancers": int((r > 0).sum()), "decliners": int((r < 0).sum()), "n": int(r.notna().sum())}
            for d, r in chg.iterrows()]


def line(rows: Sequence[dict], off_high: dict[date, float] | None = None) -> list[dict]:
    """rows {ts, advancers, n} oldest first -> {day, adv (per 1,000), avg, trigger, washout, off}. Thin days (n < 950) are
    left out. ``off_high`` = the S&P's % under its 1-year closing high per day; without it no washout is called."""
    rows = [r for r in rows if (r.get("n") or 0) >= MIN_NAMES]
    out: list[dict] = []
    k, avg, armed = 2 / (SPAN + 1), None, True
    for r in rows:
        adv = r["advancers"] / r["n"] * TOP
        avg = adv if avg is None else avg + k * (adv - avg)
        warm = len(out) >= QUIET
        hit = warm and avg > LEVEL and all(x["avg"] <= LEVEL for x in out[-QUIET:])
        off = (off_high or {}).get(r["ts"])
        low = armed and len(out) >= 10 and avg <= LOW and off is not None and off <= OFF_HIGH
        armed = avg > REARM or (armed and not low)
        out.append({"day": r["ts"], "adv": adv, "avg": avg, "trigger": hit, "washout": low, "off": off})
    return out


def need(avg: float, days: int = 1) -> float:
    """Rising stocks needed each day for ``days`` sessions to lift the line to 700."""
    keep = (1 - 2 / (SPAN + 1)) ** days
    return (LEVEL - avg * keep) / (1 - keep)


def read(ln: Sequence[dict], n: int = 60) -> dict | None:
    """What the Safety page and the card show."""
    if not ln:
        return None
    t, last = ln[-1], next((x["day"] for x in reversed(ln) if x["trigger"]), None)
    state = "trigger" if t["trigger"] else "washout" if t["washout"] else "above" if t["avg"] > LEVEL else "low" if t["avg"] <= LOW else "below"
    wash = next((x["day"] for x in reversed(ln) if x["washout"]), None)
    one = need(t["avg"])
    if state == "trigger":
        say = "Just crossed above 700. This is the signal day."
    elif state == "above":
        say = "Above 700, but not a new signal."
    elif state == "washout":
        say = "Washed out: almost everything is being sold. Start watching for the turn, don't buy yet."
    elif state == "low":
        say = "At or under 300: heavy selling almost everywhere, but no new alert."
    elif one <= TOP:
        say = f"Not triggered. It needs about {np.ceil(one):.0f} rising stocks tomorrow, or {np.ceil(need(t['avg'], 2)):.0f} a day for two days."
    else:
        say = "Not triggered, and one day can't get it there."
    return {"day": t["day"], "adv": round(t["adv"]), "avg": round(t["avg"]), "state": state, "say": say, "last": last, "wash": wash, "off": t["off"],
            "path": [round(x["avg"], 1) for x in ln[-n:]], "days": [x["day"] for x in ln[-n:]]}


def text_low(r: dict) -> str:
    """The Discord words of the washout alert."""
    h = LOW_HISTORY
    return (f"**Washout: almost everything is being sold ({r['day']:%b %d})**\n"
            f"The 5-day average of rising stocks fell to {r['avg']} of 1,000, with the S&P {abs(r['off']):.0f}% under its high.\n"
            "What it means: selling this broad often comes near a low. It does not mark the exact low.\n"
            f"After 4 weeks the S&P was up in {h['up4w']}% of past cases (any correction day {h['base_up']}%), but in {h['fell5']}% it fell another 5% or more on the way.\n"
            "What to do: start watching for the turn. It is not a buy by itself; the SPX bottom watch has the buy and cut steps.\n"
            f"_Where this comes from: Mithil's 300 line (12/21/2026), on the breadth count from the post he shared with Signal Sigma charts. Our own data, {h['n']} cases since {h['since']}. Since 2017 it did no better than any correction day._")


def text(r: dict) -> str:
    """The Discord words (only ever sent on a trigger)."""
    y = HISTORY["rows"][3]
    return (f"**Breadth signal: most big stocks are rising together ({r['day']:%b %d})**\n"
            f"The 5-day average of rising stocks crossed 700 of 1,000 (now {r['avg']}).\n"
            f"What it means: buying is broad, not just a few big names. A year later the S&P was up in {y[2]}% of past cases, against {y[4]}% for any day.\n"
            "What it does not say: nothing useful for the next 2 to 4 weeks.\n"
            f"_Where this comes from: the rule in the post Mithil shared on 12/21/2026 with Signal Sigma charts. Numbers and test: our own data, {HISTORY['n']} cases since {HISTORY['since']}. Not a buy signal by itself._")
