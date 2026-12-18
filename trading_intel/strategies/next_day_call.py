"""next_day_call - created 2026-12-15 (Mithil 19:51 "prepare for tomorrow ... combine both"). Pure maths, no I/O.

The evening call for the NEXT cash session of SPX and NDX: how much to bring (size + trend-day odds), where the
levels are (from the auction read), and a direction ONLY when a rule that showed an edge on our data fires.
It joins two threads: the auction / gamma levels read (auction_read) and the TTWD-style regime ladder with 1-day and
5-day size + direction reads (claude/ladder-test-qqq-spy-20261210.md, the 12/15 "QQQ options regime model" chat).

Evidence (backtest 2026-12-15, research/next_day_20261215/, doc claude/next-day-call-20261215.md):
  SIZE (proven): Large / Quiet read beats "VIX above its median" - SPX test 2023-26: Large right 76.6% vs 71.1%,
      Quiet right 85.2% vs 77.2%; QQQ 73.2 vs 69.2 / 81.6 vs 75.6. Same on 5 days.
  TREND DAY (strong hint, n 20): SqueezeMetrics GEX < 0 at the prior close -> ES trend day 40% vs 15.6%,
      NQ 35% vs 13% (2 years of 15-minute bars). TTWD found 38% vs 17% on QQQ.
  DIRECTION: nothing from the daily vol / gamma inputs beats the up-day base rate out of sample (ladder labels
      51-63% vs base 55%). Auction tells on 2 years of ES (base next close up 53.6%):
      "High made last" next close up 68% (n 63), close in top 15% up 62% (n 98), close above value up 62% (n 66),
      waterfall POCs (3+ lower) -> next open->close down 60% (n 55). "Selling tail -> sell next open" 52% (no edge).
      Regime ladder CAPITULATION (VIX/VIX3M back under 1 after being above it, 3%+ off the high): next close up
      SPX 57% train / 63% test, QQQ 60% / 66% vs base 54-56%.
      These are HINTS from a rising market and stay "on test" until the live score agrees.
Promotion rule (copied from the regime-model chat): a hint becomes a call only after 3 straight weekly wins over its
base, 4 weeks probation, and Mithil's yes. Nothing changes by itself.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import median

VERSION = "v1-2026-12-15"
SIGNAL_CALL, SIGNAL_GRADE = "NEXT_DAY_CALL", "NEXT_DAY_GRADE"

# expected day range (% of close) by size read - average of the 2023-26 test sessions
RANGE_PCT = {"SPX": {"Large": 1.40, "Normal": 0.97, "Quiet": 0.75},
             "NDX": {"Large": 1.83, "Normal": 1.37, "Quiet": 1.10}}
TREND_ODDS = {"SPX": {"neg": 40, "pos": 16}, "NDX": {"neg": 35, "pos": 13}}
# auction tells with a next-day edge on 2 years of ES (name -> (direction, horizon, hit %, n))
TELL_EDGE = {"High made last": ("up", "close", 68, 63), "Waterfall POCs": ("down", "open to close", 60, 55)}
ROW_EDGE = {"close_top15": ("up", "close", 62, 98), "close_above_value": ("up", "close", 62, 66)}
# regime-ladder label with a next-day lean in BOTH train (2011-22) and test (2023-26), SPX and QQQ:
# CAPITULATION next close up - SPX train 56.8% (n 132) / test 63.3% (n 30) vs base 54-55%; QQQ 60.0% / 65.7%.
LADDER_EDGE = {"CAPITULATION": ("up", "close", 63, 30)}
NO_EDGE = {"Selling tail": 52, "Buying tail": 54, "Low made last": 42, "Rising POCs": 52}
BASE_UP = {"SPX": 55.1, "NDX": 56.2}


def pct_rank(hist: Sequence[float], last: float) -> float | None:
    """Share of the prior values (up to 252) below ``last``, 0-100."""
    h = [x for x in hist[-252:] if x is not None and not math.isnan(x)]
    if len(h) < 120:
        return None
    return 100.0 * sum(x < last for x in h) / len(h)


def features(days: Sequence[dict], iv_key: str = "vix") -> dict | None:
    """``days`` oldest first, each {date, high, low, close, vix, vix9d, vix3m, vxn, gex, skew}. Uses only these closes."""
    if len(days) < 130:
        return None
    d = days[-1]
    iv = [x.get(iv_key) for x in days]
    gex = [x.get("gex") for x in days]
    if iv[-1] is None or d.get("vix3m") in (None, 0) or gex[-1] is None:
        return None
    closes = [x["close"] for x in days]
    hlc = [(x["high"] + x["low"] + x["close"]) / 3 for x in days]
    w = list(range(1, 21))
    wma = sum(a * b for a, b in zip(hlc[-20:], w, strict=True)) / sum(w)
    lrs = wma - sum(hlc[-20:]) / 20
    ma50 = sum(closes[-50:]) / 50
    hi20 = max(x["high"] for x in days[-20:])
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 10, len(closes))]
    mu = sum(rets) / len(rets)
    rv10 = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(252) * 100
    ts = d["vix"] / d["vix3m"]
    ts_prev = days[-2]["vix"] / days[-2]["vix3m"] if days[-2].get("vix3m") else ts
    ts5 = [x["vix"] / x["vix3m"] for x in days[-6:-1] if x.get("vix3m")]
    sk = [x.get("skew") for x in days]
    ranges = [(days[i]["high"] - days[i]["low"]) / days[i - 1]["close"] for i in range(max(1, len(days) - 252), len(days))]
    return {"date": d["date"], "close": d["close"], "iv": iv[-1], "ivp": pct_rank(iv[:-1], iv[-1]),
            "gex": gex[-1], "gexp": pct_rank(gex[:-1], gex[-1]), "ts": ts, "ts_prev": ts_prev,
            "ts_was_above1": any(x > 1 for x in ts5), "front": (d["vix9d"] / d["vix"]) if d.get("vix9d") else None,
            "lrs": lrs, "ma50": ma50, "off_high": 1 - d["close"] / hi20, "rv10": rv10,
            "skew_falling": (sk[-1] is not None and sk[-6] is not None and sk[-1] < sk[-6]),
            "range_median": median(ranges) if ranges else None}


def ladder(f: dict) -> str:
    """Frozen 12/10 ladder labels (FRAGILITY / CROWDED need COR1M + carry, left out of v1: no out-of-sample edge)."""
    gp = f["gexp"] if f["gexp"] is not None else 50
    if f["ts_was_above1"] and f["ts"] <= 1 and f["off_high"] >= 0.03:
        return "CAPITULATION"
    if f["off_high"] >= 0.05 and f["skew_falling"] and f["iv"] > f["rv10"] and f["ts"] < 1:
        return "SELLING EXHAUSTION"
    if f["ts"] > 1 and f["ts"] > f["ts_prev"] and gp < 30:
        return "STRESS"
    if f["lrs"] > 0 and f["close"] > f["ma50"] and gp > 30:
        return "TREND UP"
    if f["lrs"] < 0 and f["close"] < f["ma50"] and gp < 30:
        return "TREND DOWN"
    return "HOLD"


def size_read(f: dict) -> str:
    ivp = f["ivp"] if f["ivp"] is not None else 50
    gp = f["gexp"] if f["gexp"] is not None else 50
    if ivp > 67 or f["ts"] > 0.95 or gp < 20:
        return "Large"
    if ivp < 33 and gp > 50 and f["ts"] < 0.90:
        return "Quiet"
    return "Normal"


def bring(size: str, gex_neg: bool) -> tuple[str, str]:
    """How much of yourself to bring tomorrow -> (headline, plain line)."""
    if gex_neg and size == "Large":
        return ("Show up ready", "Big range and dealers short gamma at the close: trend-day odds about 2.5x normal. "
                "Trade the break of a level, don't fade it.")
    if gex_neg:
        return ("Show up ready", "Dealers short gamma at the close: trend-day odds about 2.5x normal.")
    if size == "Large":
        return ("Big range, mostly rotation", "Wide swings but no trend-day tell: fade the extremes only at clear "
                "levels, with a hard stop.")
    if size == "Quiet":
        return ("Trade small or skip", "Quiet read: most days like this stay inside a small range.")
    return ("Normal day", "No size tell either way.")


def direction(sym: str, tells: Sequence[dict], row: dict | None, lab: str) -> dict:
    """Votes only from rules that showed an edge; everything else is listed as 'no edge'."""
    votes, quiet = [], []
    for t in tells or []:
        nm = t["name"].split(" (")[0]
        if nm in TELL_EDGE:
            dr, hz, hit, n = TELL_EDGE[nm]
            votes.append({"name": nm, "dir": dr, "horizon": hz, "hit": hit, "n": n})
        elif nm in NO_EDGE:
            quiet.append({"name": nm, "hit": NO_EDGE[nm]})
    if row:
        if row.get("close_pct") is not None and row["close_pct"] >= 85:
            dr, hz, hit, n = ROW_EDGE["close_top15"]
            votes.append({"name": "Close in the top 15% of the day", "dir": dr, "horizon": hz, "hit": hit, "n": n})
        if row.get("vah") is not None and row["close"] > row["vah"]:
            dr, hz, hit, n = ROW_EDGE["close_above_value"]
            votes.append({"name": "Close above value", "dir": dr, "horizon": hz, "hit": hit, "n": n})
    if lab in LADDER_EDGE:
        dr, hz, hit, n = LADDER_EDGE[lab]
        votes.append({"name": f"Regime ladder: {lab.lower()} (fear just eased)", "dir": dr, "horizon": hz,
                      "hit": hit, "n": n})
    ups = sum(v["dir"] == "up" for v in votes)
    downs = sum(v["dir"] == "down" for v in votes)
    lean = "up" if ups and not downs else "down" if downs and not ups else "none"
    return {"lean": lean, "status": "hint - on test" if lean != "none" else "no edge",
            "votes": votes, "no_edge_tells": quiet, "ladder": lab, "base_up": BASE_UP.get(sym),
            "ladder_note": ("5-day up 71% in the 2023-26 test (n 24 SPX / 60 QQQ) - hint"
                            if lab == "SELLING EXHAUSTION" else "counted above" if lab in LADDER_EDGE
                            else "no next-day edge out of sample")}


def make_call(sym: str, f: dict, auction: dict | None, tells: Sequence[dict], row: dict | None) -> dict:
    """The whole call for the next session of ``sym`` (SPX or NDX). ``auction`` = slim auction_read market."""
    size = size_read(f)
    gex_neg = f["gex"] < 0
    head, line = bring(size, gex_neg)
    close = f["close"]
    rp = RANGE_PCT[sym][size]
    sig = f["iv"] / 100 / math.sqrt(252) * close
    lv = (auction or {}).get("levels") or {}
    sc = ((auction or {}).get("scenarios") or {})
    basis = (auction or {}).get("basis") or 0.0
    cash = (lambda x: None if x is None else round(x - basis, 1))
    lvl = {"line": [cash(sc.get("line", {}).get("lo")), cash(sc.get("line", {}).get("hi"))] if sc.get("line") else None,
           "cap": [cash(sc.get("cap", {}).get("lo")), cash(sc.get("cap", {}).get("hi"))] if sc.get("cap") else None,
           "pivot": cash(sc.get("pivot")), "flip_up": cash(sc.get("flip_up")),
           "flips": lv.get("flips"), "call_wall": lv.get("call_wall"), "put_wall": lv.get("put_wall"),
           "pins": lv.get("pins"), "basis": round(basis, 2) if basis else None}
    return {"version": VERSION, "symbol": sym, "made_for_close": f["date"], "close": close,
            "bring": head, "bring_line": line, "size": size, "gex_neg": gex_neg,
            "trend_odds": TREND_ODDS[sym]["neg" if gex_neg else "pos"],
            "range_pct": rp, "range_pts": round(close * rp / 100), "sigma_pts": round(sig),
            "range_lo": round(close - sig), "range_hi": round(close + sig),
            "range_median_pct": round(100 * f["range_median"], 2) if f.get("range_median") else None,
            "direction": direction(sym, tells, row, ladder(f)),
            "inputs": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items() if k != "date"},
            "levels": lvl, "scenarios": sc.get("list"), "headline_auction": (auction or {}).get("headline")}


def trend_day(rth: Sequence[dict]) -> bool | None:
    """TTWD trend day: after the first hour the close-vs-10:30 move is at least the first-hour range, the same way,
    and the close sits in the outer 15% of the day's range. ``rth`` = 15-minute cash bars (ts, high, low, close)."""
    rth = sorted(rth, key=lambda b: b["ts"])
    if len(rth) < 20:
        return None
    fh = [b for b in rth if (b["ts"].hour, b["ts"].minute) < (10, 30)]
    if not fh:
        return None
    fr = max(b["high"] for b in fh) - min(b["low"] for b in fh)
    hi, lo, cl = max(b["high"] for b in rth), min(b["low"] for b in rth), rth[-1]["close"]
    mv = cl - fh[-1]["close"]
    pos = (cl - lo) / (hi - lo) if hi > lo else 0.5
    return abs(mv) >= fr and ((mv > 0 and pos >= 0.85) or (mv < 0 and pos <= 0.15))


def grade(call: dict, rth: Sequence[dict]) -> dict | None:
    """Score a stored call against the session it was made for."""
    if not rth:
        return None
    rth = sorted(rth, key=lambda b: b["ts"])
    op, cl = rth[0]["open"], rth[-1]["close"]
    hi, lo = max(b["high"] for b in rth), min(b["low"] for b in rth)
    prev = call["close"]
    rng_pct = 100 * (hi - lo) / prev
    med = call.get("range_median_pct")
    big = None if med is None else rng_pct > med
    size_right = None if big is None or call["size"] == "Normal" else (big if call["size"] == "Large" else not big)
    lean = call["direction"]["lean"]
    dir_right = None if lean == "none" else ((cl > prev) if lean == "up" else (cl < prev))
    lv = call.get("levels") or {}
    line = (lv.get("line") or [None])[0]
    return {"day_open": op, "day_high": hi, "day_low": lo, "day_close": cl, "move": round(cl - prev, 1),
            "range_pct": round(rng_pct, 2), "big_day": big, "size": call["size"], "size_right": size_right,
            "inside_1sigma": abs(cl - prev) <= call["sigma_pts"], "range_vs_expected": round(rng_pct / call["range_pct"], 2),
            "trend_day": trend_day(rth), "trend_odds": call["trend_odds"], "lean": lean, "dir_right": dir_right,
            "up_day": cl > prev, "line_broken": (line is not None and lo < line), "version": call.get("version")}


def tally(grades: Sequence[dict], last: int = 20) -> dict:
    g = [x for x in grades if x][-last:]
    if not g:
        return {"n": 0}
    sz = [x for x in g if x.get("size_right") is not None]
    dr = [x for x in g if x.get("dir_right") is not None]
    td = [x for x in g if x.get("trend_day") is not None]
    hi_odds = [x for x in td if x["trend_odds"] >= 30]
    return {"n": len(g), "size_n": len(sz), "size_right": sum(x["size_right"] for x in sz),
            "dir_n": len(dr), "dir_right": sum(x["dir_right"] for x in dr),
            "up_days": sum(x["up_day"] for x in g), "inside_1sigma": sum(x["inside_1sigma"] for x in g),
            "trend_n": len(td), "trend_days": sum(x["trend_day"] for x in td),
            "trend_hi_n": len(hi_odds), "trend_hi_days": sum(x["trend_day"] for x in hi_odds)}
