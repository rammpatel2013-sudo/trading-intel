"""exposure_snap_plan.py - created 2026-12-22 (Mithil 23:45: the 30-minute Exposure post gets the if / then, "also paying
attention to flow, call or put, help if and then", plus the main cockpit MAP).

The pure part (no files, no browser, no database - unit tested):
  * calls()     - two if / then lines, one up and one down, from the day plan's own levels (synthesis/day_plan roles:
                  lid, gate, up, A, B, morning straddle range). One set of levels: the same code draws the #map card.
  * flow()      - which way call and put buyers leaned in the last 30 minutes (SPX, and do SPY + QQQ agree)
  * follow_up() - what became of the last post's two lines: broke, came back, held, not tested + which indexes broke
TESTED 12/22 on 16 days (Dec 1-22, 368 if / then lines): a level broke within the hour 21% of the time with flow behind
it and 20% with flow against it. Flow follows the move already made (correlation 0.65), it does not call the break. So it
is shown as "with / against" and never as odds. Flow AT the level was tried first and dropped: people nearly always sell
far strikes, so it said "against" 160 times and "helps" 14.
A description, not a signal: nothing here writes to the signals table.
"""

from __future__ import annotations

SYMS = ("SPX", "SPY", "QQQ")
LEAN = 0.01          # net side under 1% of the delta traded = even (about a quarter of the half hours)
MIN_TRADED = 300.0   # delta-weighted contracts in the window; fewer = say nothing
NEAR = 0.0004        # within 0.04% (SPX about 3 points) = the level was tested
NAMES = {"lid": "lid", "gate": "gamma flip", "up": "next cap", "a": "first support", "b": "second support",
         "top": "top of today's range", "bottom": "bottom of today's range",
         "top15": "1.5x range top", "bottom15": "1.5x range bottom"}


def k(x: float) -> str:
    return format(int(round(x)), ",")


# ----------------------------------------------------------------- if / then
def _levels(plan: dict, spot: float, up: bool) -> list[tuple[float, str]]:
    """(price that has to give way, role) on one side of price, nearest first. A zone breaks at its far edge."""
    r, out = plan.get("roles") or {}, []
    for role in ("lid", "gate", "up", "a", "b"):
        z = r.get(role)
        if not z:
            continue
        x = float(z["hi"] if up else z["lo"])
        if (x > spot) if up else (x < spot):
            out.append((x, role))
    return sorted(out, key=lambda t: abs(t[0] - spot))


def calls(plan: dict, spot: float) -> dict[str, dict | None]:
    """{"up": {...}, "down": {...}}: level = what has to break, target = where the next level sits, why = plain words."""
    out: dict[str, dict | None] = {"up": None, "down": None}
    if not plan or not plan.get("found") or not spot:
        return out
    gap = max(8.0, spot * 0.0015)                                 # the day plan's own spacing between two levels
    reg = plan.get("regime")
    for side, up in (("up", True), ("down", False)):
        sgn = 1 if up else -1
        lv = _levels(plan, spot, up)
        ends = []
        for key, nm in (("rails", "top" if up else "bottom"), ("rails15", "top15" if up else "bottom15")):
            if plan.get(key):
                ends.append((float(plan[key][1 if up else 0]), nm))
        ends = [e for e in ends if (e[0] - spot) * sgn > 0]
        if not lv:
            if not ends:
                continue
            lv = ends[:1]
        level, roles = lv[0][0], [lv[0][1]]
        for x, role in lv[1:]:                                    # two levels closer than the spacing = one, the far one
            if abs(x - level) < gap:
                level = x if (x - level) * sgn > 0 else level
                roles.append(role)
        nxt = [t for t in lv + ends if (t[0] - level) * sgn >= gap]
        nxt.sort(key=lambda t: abs(t[0] - level))
        out[side] = {"level": level, "roles": roles, "target": nxt[0][0] if nxt else None,
                     "target_role": nxt[0][1] if nxt else None, "why": _why(roles, up, reg)}
    return out


def _why(roles: list[str], up: bool, regime: str | None) -> str:
    if "gate" in roles:
        if up and regime == "neg":
            return "above it dealers slow moves down"
        if not up and regime == "pos":
            return "below it dealers speed moves up"
        return "dealer hedging changes side there"
    if regime == "neg":
        return "dealers push with the move"
    return "dealers sell into it, so it needs real buying" if up else "dealers buy into it, so it needs real selling"


def equiv(call: dict, spots: dict[str, float]) -> dict[str, float]:
    """The same level on SPX, SPY and QQQ, in % from each one's own price."""
    s0 = spots.get("SPX")
    return {s: call["level"] * v / s0 for s, v in spots.items() if v and s0}


# ----------------------------------------------------------------- call / put flow, last 30 minutes
def flow_one(lines: list[dict], t0: str, t1: str) -> dict | None:
    """One index, minutes after t0 up to t1: contracts bought minus sold, minute by minute, each weighed by its delta
    (a far-out lottery ticket counts little). lean = (calls net bought - puts net bought) / everything traded."""
    call = put = traded = 0.0
    prev = None
    for ln in lines:
        if ln["t"] > t1:
            break
        cur = {q: dict(zip(ln["k"], ln.get(q) or [])) for q in ("cvb", "cvs", "pvb", "pvs")}
        if prev is not None and ln["t"] > t0:
            cd, pd = dict(zip(ln["k"], ln.get("cd") or [])), dict(zip(ln["k"], ln.get("pd") or []))
            for q in ln["k"]:
                if q not in prev["cvb"]:
                    continue                                      # a strike new to the window: its day total is not news
                d = {n: max((cur[n].get(q) or 0) - (prev[n].get(q) or 0), 0) for n in cur}
                wc, wp = abs(cd.get(q) or 0), abs(pd.get(q) or 0)
                call += (d["cvb"] - d["cvs"]) * wc
                put += (d["pvb"] - d["pvs"]) * wp
                traded += (d["cvb"] + d["cvs"]) * wc + (d["pvb"] + d["pvs"]) * wp
        prev = cur
    if traded < MIN_TRADED:
        return None
    return {"calls": call, "puts": put, "lean": (call - put) / traded}


def flow(lines: dict[str, list[dict]], t0: str, t1: str) -> dict:
    """side = up / down / even / none, read on SPX; n = how many of the indexes lean the same way."""
    one = {s: flow_one(lines.get(s) or [], t0, t1) for s in SYMS}
    one = {s: v for s, v in one.items() if v}
    x = one.get("SPX")
    if not x:
        return {"side": "none", "n": 0, "of": len(one), "by": one}
    side = "even" if abs(x["lean"]) < LEAN else "up" if x["lean"] > 0 else "down"
    n = 0 if side == "even" else sum((v["lean"] > 0) == (x["lean"] > 0) and abs(v["lean"]) >= LEAN for v in one.values())
    return {"side": side, "n": n, "of": len(one), "by": one}


# ----------------------------------------------------------------- what became of the last call
def follow_up(prev: dict | None, lines: dict[str, list[dict]], t0: str, t1: str) -> dict[str, dict]:
    """prev = {"up": {"level", "eq": {sym: level}, "target"}, "down": ...}; minutes after t0 up to t1.
    A break = the last two one-minute prices are past the level."""
    out: dict[str, dict] = {}
    for side, sgn in (("up", 1), ("down", -1)):
        c = (prev or {}).get(side)
        if not c or not c.get("eq"):
            continue
        thru, touched, near, hit = {}, False, False, False
        for s in SYMS:
            xs = [float(ln["x"]) for ln in lines.get(s) or [] if t0 < ln["t"] <= t1 and ln.get("x")]
            lv = c["eq"].get(s)
            if not xs or not lv:
                continue
            past = [(x - lv) * sgn > 0 for x in xs]
            thru[s] = all(past[-2:])
            if s == "SPX":
                touched = any(past)
                near = any((x - lv) * sgn >= -NEAR * lv for x in xs)
                hit = bool(c.get("target")) and any((x - float(c["target"])) * sgn >= 0 for x in xs)
        if "SPX" not in thru:
            continue
        st = "broke" if thru["SPX"] else "came back" if touched else "held" if near else "not tested"
        out[side] = {"level": c["level"], "target": c.get("target"), "state": st, "thru": thru,
                     "n": sum(thru.values()), "hit": hit}
    return out


# ----------------------------------------------------------------- words
def call_words(c: dict, up: bool) -> tuple[str, str]:
    """("IF 7,320 breaks (lid) -> 7,351 (top of today's range)", why)."""
    nm = " + ".join(dict.fromkeys(NAMES[r] for r in c["roles"]))
    head = "IF %s breaks (%s)" % (k(c["level"]), nm)
    head += " → THEN %s (%s)" % (k(c["target"]), NAMES[c["target_role"]]) if c.get("target") else " → no level mapped past it"
    return head, c["why"]


def flow_words(f: dict) -> str:
    if f["side"] == "none":
        return "Flow: too few trades to say."
    x = f["by"]["SPX"]
    what = "calls %s, puts %s" % ("bought" if x["calls"] > 0 else "sold", "bought" if x["puts"] > 0 else "sold")
    if f["side"] == "even":
        return "Flow (last 30 min): %s, about even. No side leading." % what
    tail = "" if f["of"] < 2 else ", but only on SPX" if f["n"] < 2 else ", %d of %d indexes agree" % (f["n"], f["of"])
    return "Flow (last 30 min): %s = leans %s%s." % (what, f["side"].upper(), tail)


def flow_tag(f: dict, side: str) -> str:
    """The word behind one if / then line. SPX alone is noise (his 3-index rule): it needs a second index."""
    if f["side"] in ("none", "even") or f["n"] < 2:
        return ""
    return "flow with it" if f["side"] == side else "flow against it"


def follow_words(prev_t: str, fu: dict[str, dict]) -> str:
    if not fu:
        return "Last call: first post of the day."
    parts = []
    for side, arrow in (("up", "▲"), ("down", "▼")):
        x = fu.get(side)
        if not x:
            continue
        s = "%s %s %s" % (arrow, k(x["level"]), x["state"])
        if x["state"] == "broke":
            who = " ".join("%s %s" % (q, "✓" if ok else "✗") for q, ok in x["thru"].items())
            s += " (%s: %s)" % (who, "all 3, it counts" if x["n"] == 3 else "%d of 3, not confirmed" % x["n"])
            if x["hit"]:
                s += ", reached %s" % k(x["target"])
        parts.append(s)
    return "Last call (%s): %s." % (prev_t, " · ".join(parts))
