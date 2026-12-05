"""Grade the morning's auction read against the cash session that followed - created 2026-12-05. Pure.

Which scenario played out (first match wins, in this order):
  counter       two or more 30-minute closes below the line
  excess        the high reached the spike level and the session closed back under its close-below level
  continuation  the session closed above the desk gamma flips (the continuation trigger)
  pullback      the session traded below the pivot but did not get two 30-minute closes below the line
  inside        none of the above: the session stayed between the pivot and the flips
The lean (from the weighed evidence) is right when it points the way the session resolved: up = continuation,
pullback or inside with a close above the open; down = counter or excess. Paper only - nothing is traded.
"""

from __future__ import annotations

from collections.abc import Sequence

from trading_intel.auction.profile import closes_30


def played(read: dict, rth: Sequence[dict]) -> dict | None:
    """``read`` = one market's stored morning read; ``rth`` = that day's 15-minute cash bars."""
    sc = {s["id"]: s for s in (read.get("scenarios") or {}).get("list") or []}
    if not rth or not sc:
        return None
    rth = sorted(rth, key=lambda b: b["ts"])
    hi, lo = max(b["high"] for b in rth), min(b["low"] for b in rth)
    op, cl = float(rth[0]["open"]), float(rth[-1]["close"])
    c30 = closes_30(rth)
    line = sc["counter"]["trig"]["line"]
    n_below = sum(c < line for c in c30)
    ex = sc["excess"]["trig"]
    if n_below >= sc["counter"]["trig"].get("n_closes", 2):
        got = "counter"
    elif hi >= ex["spike"] and cl < ex["close_below"]:
        got = "excess"
    elif cl > sc["continuation"]["trig"]["close_above"]:
        got = "continuation"
    elif lo < sc["pullback"]["trig"]["below"]:
        got = "pullback"
    else:
        got = "inside"
    tg = (read.get("scenarios") or {}).get("targets") or {}
    touched = [k for k, v in tg.items() if v and lo <= v["fut"] <= hi]
    lean = read.get("lean")
    up_day = got in ("continuation", "pullback") or (got == "inside" and cl >= op)
    right = None if lean == "both" else (lean == "up") == up_day
    return {"played": got, "open": op, "high": hi, "low": lo, "close": cl, "closes_below_line": n_below,
            "line": line, "line_held": n_below < 2, "targets_touched": touched, "lean": lean, "lean_right": right}


def tally(hist: Sequence[dict], last: int = 20) -> dict:
    """Running score over the last ``last`` graded sessions of one market."""
    h = [x for x in hist if x.get("grade")][-last:]
    if not h:
        return {"n": 0}
    out: dict = {"n": len(h)}
    for k in ("continuation", "pullback", "counter", "excess", "inside"):
        out[k] = sum(x["grade"]["played"] == k for x in h)
    out["line_held"] = sum(bool(x["grade"]["line_held"]) for x in h)
    called = [x for x in h if x["grade"]["lean_right"] is not None]
    out["lean_n"] = len(called)
    out["lean_right"] = sum(bool(x["grade"]["lean_right"]) for x in called)
    return out
