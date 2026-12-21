"""Day loop (2026-12-20) - plan -> what happened -> why -> knowledge -> next plan. Pure maths, no I/O, no AI.

Mithil 12/20 20:10 / 20:20: a daily learning loop, rules frozen for 10 sessions, knowledge updated every day, posted to
Discord from the NAS. Plan doc: claude/daily-learning-loop-plan-20261220.md.

THE PLAN is built after the close and LOCKED (the job never overwrites a stored plan). It has at most three lines that
can be marked passed / failed / not tested:
  size   bigger / smaller day than usual (next_day_call.size_read; "Normal" makes no claim)
  up     IF SPX holds 30 minutes above the go line THEN it reaches the target before falling back the same distance
  down   the mirror under the floor
The up / down lines are even bets by construction (same distance both ways), so 50% = no skill.
THE DUMB PLAN to beat: "tomorrow closes inside the normal one-day move, no direction".
RULES change only here, by hand, with a new version and date, after a 10-session review and Mithil's yes.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

VERSION = "v1-2026-12-20"
SIGNAL_PLAN, SIGNAL_MARK = "DAY_LOOP_PLAN", "DAY_LOOP_MARK"
CYCLE_START, CYCLE_LEN = date(2026, 12, 21), 10
TRIAL_CYCLES = 1                 # the first window has holidays and year-end flows: no rule changes from it
HOLD_BARS = 2                    # two 15-minute closes in a row = 30 minutes
GATE_MIN, GATE_MAX, GATE_ELSE = 0.10, 1.00, 0.35     # how far the go line / floor may sit from the close (x normal move)
TGT_MIN, TGT_MAX, TGT_ELSE = 0.30, 0.80, 0.50        # how far the target sits past the line
MAGNET = "busiest price"
ROOM_MIN = 0.10                                      # less room than this at the trigger = no bet

#: Walk-forward replay before the first live night (44 sessions, 2026-10-13 -> 12-18, plan built only from the evening
#: before; doc claude/daily-learning-loop-plan-20261220.md): size 27 of 34, up / down lines 13 of 32 (a coin = 16).
REPLAY = {"size": (27, 34), "breaks": (13, 32)}

#: (number, rule, the ideas on the knowledge board that back it)
RULES: tuple[tuple[int, str, tuple[str, ...]], ...] = (
    (1, "Call the size of the day first", ("gamma_short_big", "curve_flat_big", "calm_small")),
    (2, "No direction unless an idea on the board works", ("strong_close_up", "weak_close_bounce", "vix_crush_up",
                                                           "panic_bounce", "squeeze_more", "fear_on_up_day",
                                                           "short_gamma_down")),
    (3, "Dealers short gamma: don't fade, sell no spreads", ("gamma_short_big",)),
    (4, "A level counts only after 30 minutes", ()),
    (5, "SPX up with VIX up: trust the rally less", ("fear_on_up_day",)),
    (6, "Bad data: no plan", ()),
)
DIRECTION_IDEAS = {"strong_close_up": "up", "weak_close_bounce": "up", "vix_crush_up": "up", "panic_bounce": "up",
                   "squeeze_more": "up", "fear_on_up_day": "down", "short_gamma_down": "down"}


# ---------------------------------------------------------------- calendar of the loop
def cycle(day: date, is_session: Any) -> dict[str, int]:  # noqa: ANN401
    """Which review window ``day`` is in: {cycle, day_no, of, trial}. Day 1 = CYCLE_START; before it = cycle 0."""
    if day < CYCLE_START:
        return {"cycle": 0, "day_no": 0, "of": CYCLE_LEN, "trial": 1}
    n, d = 0, CYCLE_START
    while d <= day:
        n += bool(is_session(d))
        d += timedelta(days=1)
    n = max(n, 1)
    c = (n - 1) // CYCLE_LEN + 1
    return {"cycle": c, "day_no": (n - 1) % CYCLE_LEN + 1, "of": CYCLE_LEN, "trial": int(c <= TRIAL_CYCLES)}


# ---------------------------------------------------------------- the plan
def pick_line(close: float, em: float, cands: Sequence[tuple[float | None, str]], side: int) -> dict[str, Any]:
    """Nearest usable level on one side of the close (side +1 above / -1 below). A busiest price (POC) is a magnet, not
    an edge, so it can be a target but never the go line or the floor."""
    ok = [(abs(p - close), p, lab) for p, lab in cands
          if p is not None and MAGNET not in lab and GATE_MIN * em <= side * (p - close) <= GATE_MAX * em]
    if ok:
        _, p, lab = min(ok)
        return {"price": round(p), "label": lab, "real": True}
    return {"price": round(close + side * GATE_ELSE * em), "label": "a third of a normal day", "real": False}


def pick_target(line: float, em: float, cands: Sequence[tuple[float | None, str]], side: int) -> dict[str, Any]:
    ok = [(abs(p - line), p, lab) for p, lab in cands
          if p is not None and TGT_MIN * em <= side * (p - line) <= TGT_MAX * em]
    if ok:
        _, p, lab = min(ok)
        return {"price": round(p), "label": lab, "real": True}
    return {"price": round(line + side * TGT_ELSE * em), "label": "half a normal day past the line", "real": False}


def make_plan(call: dict[str, Any], levels: dict[str, Any], ideas_active: Sequence[dict[str, Any]], for_day: str,
              events: Sequence[str] = (), problems: Sequence[str] = (), half_day: bool = False,
              fed_day: bool = False) -> dict[str, Any]:
    """``call`` = next_day_call.make_call for SPX; ``levels`` = {up: [(price, label)], down: [...]} in SPX points,
    nearest-first order not needed."""
    close, em = float(call["close"]), float(call["sigma_pts"])
    go = pick_line(close, em, levels.get("up") or [], +1)
    stop = pick_line(close, em, levels.get("down") or [], -1)
    votes = [i | {"dir": DIRECTION_IDEAS[i["key"]]} for i in ideas_active
             if i["key"] in DIRECTION_IDEAS and i["status"] == "Works"]
    dirs = {v["dir"] for v in votes}
    lean = dirs.pop() if len(dirs) == 1 else "none"
    if problems:
        stance, why = "No plan", "our data has a hole: " + "; ".join(problems)
    elif fed_day:
        stance, why = "Stand aside", "Fed day: the 2 PM decision beats any level"
    elif call["size"] == "Quiet":
        stance, why = "Small or no trade", "a quiet day is expected, there is little to win"
    elif call["gex_neg"]:
        stance, why = "Ready, don't fade it", "dealers add to moves today"
    elif call["size"] == "Large":
        stance, why = "Careful, wide swings", "a wide day is expected but nothing says one-way"
    else:
        stance, why = "Normal day, wait for a line", "nothing stands out, let price pick a side"
    return {"version": VERSION, "for_day": for_day, "made_for_close": call["made_for_close"], "close": close, "em": em,
            "size": call["size"], "range_pts": call["range_pts"], "range_median_pct": call.get("range_median_pct"),
            "trend_odds": call["trend_odds"], "gex_neg": call["gex_neg"], "lo": round(close - em), "hi": round(close + em),
            "go": go, "go_target": pick_target(go["price"], em, levels.get("up") or [], +1),
            "floor": stop, "floor_target": pick_target(stop["price"], em, levels.get("down") or [], -1),
            "lean": lean, "votes": votes, "stance": stance, "stance_why": why, "problems": list(problems),
            "events": list(events), "half_day": half_day, "fed_day": fed_day}


# ---------------------------------------------------------------- what happened
def run_line(bars: Sequence[dict[str, Any]], line: float, target: float, side: int, em: float) -> dict[str, Any]:
    """Follow one if/then line through the session's 15-minute bars."""
    streak = 0
    for i, b in enumerate(bars):
        streak = streak + 1 if side * (b["close"] - line) > 0 else 0
        if streak < HOLD_BARS:
            continue
        at, c = b["ts"].strftime("%H:%M"), b["close"]
        room = side * (target - c)
        if room < ROOM_MIN * em:
            return {"result": "not tested", "note": "it was already at the target", "at": at, "bar": i}
        back = c - side * room
        for j, x in enumerate(bars[i + 1:], i + 1):
            hit = side * ((x["high"] if side > 0 else x["low"]) - target) >= 0
            lost = side * ((x["low"] if side > 0 else x["high"]) - back) <= 0
            if hit or lost:
                res = "passed" if hit and not lost else "failed"
                return {"result": res, "at": at, "price": round(c), "back": round(back), "bar": i, "end": j,
                        "ended": x["ts"].strftime("%H:%M"),
                        "note": "reached the target" if res == "passed" else "fell back instead"}
        last = bars[-1]["close"]
        gain = side * (last - c)
        return {"result": "passed" if gain > 0 else "failed", "at": at, "price": round(c), "back": round(back), "bar": i,
                "end": len(bars) - 1, "ended": "close", "timeout": True,
                "note": "no target by the close, but still ahead" if gain > 0 else "no target by the close, and behind"}
    return {"result": "not tested", "note": "price never held 30 minutes past it"}


def mark(plan: dict[str, Any], bars: Sequence[dict[str, Any]], vix_chg: float | None = None,
         close: float | None = None) -> dict[str, Any] | None:
    """Passed / failed / not tested for every line + the dumb plan. ``bars`` = 15-minute SPX cash bars of plan['for_day'];
    ``close`` = the official close (the last bar can miss the closing auction)."""
    bars = sorted(bars, key=lambda b: b["ts"])
    if len(bars) < 10:
        return None
    em, prev = plan["em"], plan["close"]
    hi, lo, cl, op = max(b["high"] for b in bars), min(b["low"] for b in bars), close or bars[-1]["close"], bars[0]["open"]
    rng_pct = 100 * (hi - lo) / prev
    med = plan.get("range_median_pct")
    if plan["size"] == "Normal":
        size = {"result": "not tested", "note": "no size claim was made"}
    elif plan["half_day"] or med is None:
        size = {"result": "not tested", "note": "half day, a range can't be compared"}
    else:
        big = rng_pct > med
        size = {"result": "passed" if big == (plan["size"] == "Large") else "failed",
                "note": f"range {hi - lo:,.0f} points, usual {med / 100 * prev:,.0f}"}
    up = run_line(bars, plan["go"]["price"], plan["go_target"]["price"], +1, em)
    dn = run_line(bars, plan["floor"]["price"], plan["floor_target"]["price"], -1, em)
    lines = [{"id": "size", **size}, {"id": "up", **up}, {"id": "down", **dn}]
    for x in lines:
        if x["result"] == "failed":
            x["why"] = reason(x, plan, vix_chg, up, dn)
    tested = [x for x in lines if x["result"] != "not tested"]
    return {"version": plan["version"], "for_day": plan["for_day"], "open": op, "high": hi, "low": lo, "close": cl,
            "move": round(cl - prev, 1), "range_pts": round(hi - lo, 1), "lines": lines, "n_tested": len(tested),
            "n_passed": sum(x["result"] == "passed" for x in tested), "gex_neg": plan["gex_neg"], "dumb": abs(cl - prev) <= em,
            "vix_chg": vix_chg}


def reason(x: dict[str, Any], plan: dict[str, Any], vix_chg: float | None, up: dict[str, Any],
           dn: dict[str, Any]) -> str:
    """The most likely cause of a failed line, by fixed order (first that fits)."""
    if plan.get("problems"):
        return "Bad data: the plan was made with a hole in it"
    if plan.get("fed_day"):
        return "News: Fed day"
    if x["id"] == "size":
        big = [e for e in plan.get("events") or []]
        if plan["size"] == "Quiet" and big:
            return f"News: {big[0]}"
        return "Wrong read: the size of the day was misjudged"
    if up["result"] != "not tested" and dn["result"] != "not tested" and "at" in up and "at" in dn:
        return "Chop: both lines were crossed the same day"
    if x.get("timeout"):
        return "Time: the day ended before the move did"
    if x.get("at", "00:00") >= "14:30":
        return "Late: it triggered in the last 90 minutes"
    if x["id"] == "up" and vix_chg is not None and vix_chg >= 0.05:
        return "Fear came back: VIX rose while price tried higher"
    if x["id"] == "down" and vix_chg is not None and vix_chg <= -0.02:
        return "No fear: VIX fell, so the break had no push"
    if plan.get("events"):
        return f"Maybe news: {plan['events'][0]}"
    return "False break: the line gave way, the move did not follow"


# ---------------------------------------------------------------- record + review
def record(marks: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Totals over stored marks (oldest first)."""
    out: dict[str, Any] = {"days": len(marks), "dumb": sum(bool(m["dumb"]) for m in marks)}
    for k in ("size", "up", "down"):
        xs = [x["result"] for m in marks for x in m["lines"] if x["id"] == k and x["result"] != "not tested"]
        out[k] = {"n": len(xs), "ok": sum(r == "passed" for r in xs)}
    out["n"] = sum(out[k]["n"] for k in ("size", "up", "down"))
    out["ok"] = sum(out[k]["ok"] for k in ("size", "up", "down"))
    return out


def rule_state(ideas: Sequence[dict[str, Any]], marks: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each frozen rule with the evidence behind it today and what a review would say. Never changes a rule."""
    by = {i["key"]: i for i in ideas}
    rec = record(marks)
    brk = {"n": rec["up"]["n"] + rec["down"]["n"], "ok": rec["up"]["ok"] + rec["down"]["ok"]}
    out = []
    for no, text, keys in RULES:
        xs = [by[k] for k in keys if k in by]
        if no == 2:       # the rule itself lets a working idea in, so it holds either way
            w = [x for x in xs if x["status"] == "Works"]
            v, ev = "Keep", (f"{len(w)} of {len(xs)} direction ideas work now" if w else f"none of our {len(xs)} direction ideas works yet")
        elif no == 4:
            ok, n = REPLAY["breaks"][0] + brk["ok"], REPLAY["breaks"][1] + brk["n"]
            v = "Keep" if ok / n >= 0.55 else "Review" if ok / n < 0.5 else "On watch"
            ev = f"lines right {ok} of {n} (replay + live), a coin gets half"
        elif no == 6:
            v, ev = "Keep", "house rule"
        else:
            st = {x["status"] for x in xs}
            v = "Keep" if "Works" in st else "Review" if st & {"No edge", "Fading"} else "On watch"
            best = max(xs, key=lambda x: x["edge"] or -99)
            ev = (f"right {best['hit']:.0f}% of {best['n']} cases, any day {best['usual']:.0f}%" if best["hit"] is not None
                  else "no case yet")
        out.append({"no": no, "text": text, "verdict": v, "evidence": ev})
    return out


def headline(board: dict[str, Any], mk: dict[str, Any] | None) -> tuple[str, str]:
    """The ONE thing learned today -> (short headline, one sentence). 'Nothing new' is a normal answer."""
    good = {"Works": 3, "Watching": 2, "Fading": 1, "No edge": 0, "Few cases": 1}
    ch = sorted(board.get("changed") or [], key=lambda c: -abs(good[c["status"]] - good[c["was"]]))
    if ch:
        c = ch[0]
        up = good[c["status"]] > good[c["was"]]
        return (("An idea got stronger" if up else "An idea got weaker"),
                f"{c['when']} → {c['then']}: {c['was'].lower()} before, {c['status'].lower()} now "
                f"({c['hit']:.0f}% of {c['n']} cases, usual {c['usual']:.0f}%).")
    miss = [t for t in board.get("tested") or [] if not t["right"] and t["status"] == "Works"]
    if miss:
        t = miss[0]
        return ("A good idea missed today",
                f"{t['when']} → {t['then']}: wrong today, still right {t['hit']:.0f}% of {t['n']} times. One miss changes nothing.")
    return ("Nothing new today", "Every idea tested today stayed where it was. That is the usual answer.")
