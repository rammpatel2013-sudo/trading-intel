"""The auction read: level ladder, the line, four scenarios and the weighed evidence - created 2026-12-05.

Pure functions over the numbers profile.py / levels.py / context.py produce; every sentence is a template (rule 7,
no AI). Prices are in futures points (ES / NQ); option levels arrive in cash-index points and are moved by the basis.

The line   = the strongest cluster of auction references below the last price (most separate levels inside one
             band), i.e. where buyers have to show up. The cap = the same above.
Scenarios  (each with machine-checkable triggers the grader reuses):
  continuation   holds the pivot and gets back above the desk gamma flips -> rotation to the value / poor-high targets
  pullback       breaks the pivot but no two 30-minute closes below the line -> balance between the line and pivot
  counter        two or more 30-minute closes below the line -> back to last week's value, then the gap / 3-week low
  excess         spike into the cap / poor high that closes back under the pivot-above -> the top is marked
Descriptors, not signals (rule 4).
"""

from __future__ import annotations

from collections.abc import Sequence

UP, DOWN, BOTH = "up", "down", "both"
KINDS = ("value", "options", "unfilled", "reference", "last")
# how much one level counts toward the line: multi-day value and unfinished business above a plain day extreme,
# option levels half (they move every day)
WEIGHT = {"value": 1.2, "unfilled": 1.2, "reference": 1.0, "options": 0.5}


def _f(x: float | None, d: int = 2) -> str:
    if x is None:
        return "–"
    s = f"{x:,.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def _day(iso: str) -> str:
    from datetime import date

    d = date.fromisoformat(iso[:10])
    return f"{d:%a} {d.day} {d:%b}"


def ladder(m: dict) -> list[dict]:
    """Every level with its kind and plain label, futures and cash prices, sorted high to low."""
    sp, basis, out = m["spec"], m.get("basis") or 0.0, []

    def add(px: float | None, kind: str, label: str, cash: float | None = None) -> None:
        if px is None:
            return
        out.append({"fut": round(round(px / sp.tick) * sp.tick, 2),
                    "cash": round(cash if cash is not None else px - basis, 2), "kind": kind, "label": label})

    rows, comps = m.get("rows") or [], m.get("comps") or {}
    for r in rows[-6:-1]:   # the earlier sessions of the last week: their cash extremes are references too
        add(r["high"], "reference", f"{_day(r['day'])} cash high")
        add(r["low"], "reference", f"{_day(r['day'])} cash low")
    if rows:
        y = rows[-1]
        add(y["high"], "reference", f"{_day(y['day'])} cash high" + (", poor" if y["poor_high"] else ""))
        add(y["low"], "reference", f"{_day(y['day'])} cash low")
        add(y["close"], "reference", f"{_day(y['day'])} cash close")
        add(y["poc"], "value", f"{_day(y['day'])} POC")
        add(y["vah"], "value", f"{_day(y['day'])} value high")
        add(y["val"], "value", f"{_day(y['day'])} value low")
    for key, name in (("this_week", "This week's"), ("last_week", "Last week's"), ("3_weeks", "Three-week")):
        c = comps.get(key)
        if c:
            add(c["poc"], "value", f"{name} POC")
            add(c["vah"], "value", f"{name} value high")
            add(c["val"], "value", f"{name} value low")
    c3 = comps.get("3_weeks")
    if c3:
        add(c3["low"], "reference", "Three-week low" + (" (excess)" if not c3.get("poor_low") else ", poor"))
        add(c3["high"], "reference", "Three-week high" + (", poor" if c3.get("poor_high") else ""))
    for u in m.get("unfinished") or []:
        add(u["price"], "unfilled", f"{_day(u['day'])} poor {u['side']}, unrepaired")
    for g in m.get("gaps") or []:
        add((g["low"] + g["high"]) / 2, "unfilled",
            f"Unfilled gap {_f(g['low'])}–{_f(g['high'])} ({_day(g['from'])[:3]}→{_day(g['to'])[:3]})")
    on = m.get("on")
    if on:
        add(on["high"], "reference", "Overnight high")
        add(on["low"], "reference", "Overnight low")
    lv = m.get("levels") or {}
    names = {"book": "book scope", "0DTE": "0DTE", "0-2DTE": "0–2 DTE"}
    for k, v in (lv.get("flips") or {}).items():
        if v is not None:
            add(v + basis, "options", f"Desk gamma flip, {names.get(k, k)}", v)
    pins = lv.get("pins") or {}
    for k, v in pins.items():
        if v is not None:
            add(v + basis, "options", f"Pin, {names.get(k, k)}", v)
    for key, label in (("call_wall", "Call wall"), ("put_wall", "Put wall"), ("max_pain", "Max pain, front expiry")):
        if lv.get(key) is not None:
            add(lv[key] + basis, "options", label, lv[key])
    sig, close_cash = lv.get("sigma"), lv.get("spot")
    if sig and close_cash:
        add(close_cash + sig + basis, "options", "+1σ today, centred on the close", close_cash + sig)
        add(close_cash - sig + basis, "options", "−1σ today, centred on the close", close_cash - sig)
    if m.get("last") is not None:
        add(m["last"], "last", "Last")
    merged: list[dict] = []
    for x in sorted(out, key=lambda r: -r["fut"]):
        if merged and abs(merged[-1]["fut"] - x["fut"]) < sp.tick / 2 and merged[-1]["kind"] == x["kind"] != "last":
            merged[-1]["label"] += "; " + x["label"]
        else:
            merged.append(x)
    return merged


def zone(levels: Sequence[dict], last: float, below: bool, band: float, reach: float,
         near: float = 0.0) -> dict | None:
    """Strongest cluster of references on one side of the price, between ``near`` and ``reach`` away (the line has to
    be a real distance from the price, not the level the market is sitting on). Weights in WEIGHT."""
    pts = sorted((x for x in levels if x["kind"] in ("value", "reference", "unfilled", "options")
                  and (x["fut"] < last if below else x["fut"] > last) and near <= abs(x["fut"] - last) <= reach),
                 key=lambda x: x["fut"])
    best = None
    for i, a in enumerate(pts):
        grp = [b for b in pts[i:] if b["fut"] - a["fut"] <= band]
        n = sum(WEIGHT.get(g["kind"], 1.0) for g in grp)
        lo, hi = grp[0]["fut"], grp[-1]["fut"]
        dist = (last - hi) if below else (lo - last)
        key = (n, -dist)
        if best is None or key > best[0]:
            rank = {"unfilled": 0, "value": 1, "reference": 2, "options": 3}
            labs = [g["label"] for g in sorted(grp, key=lambda g: rank.get(g["kind"], 4))]
            best = (key, {"lo": lo, "hi": hi, "n": n, "labels": labs[:4], "more": max(0, len(labs) - 4)})
    return best[1] if best else None


def _nearest(levels: Sequence[dict], lo: float, hi: float, kinds: tuple[str, ...], below_first: bool) -> dict | None:
    c = [x for x in levels if lo < x["fut"] < hi and x["kind"] in kinds]
    if not c:
        return None
    return max(c, key=lambda x: x["fut"]) if below_first else min(c, key=lambda x: x["fut"])


def scenarios(m: dict, lad: Sequence[dict]) -> dict:
    """The line, the pivots and the four scenarios with their triggers (futures points)."""
    sp, last = m["spec"], m.get("last")
    lv, basis = m.get("levels") or {}, m.get("basis") or 0.0
    if last is None:
        return {"found": False}
    sig = (lv.get("sigma") or 0.01 * last) + 0.0
    band = max(0.0025 * last, 3 * sp.row)
    line = zone(lad, last, True, band, 1.6 * sig, 0.3 * sig) or {"lo": last - sig, "hi": last - sig, "n": 0, "labels": []}
    cap = zone(lad, last, False, band, 1.6 * sig, 0.3 * sig) or {"lo": last + sig, "hi": last + sig, "n": 0,
                                                                  "labels": []}
    piv = _nearest(lad, line["hi"], last, ("value", "reference", "unfilled"), True)
    pivot = piv["fut"] if piv else line["hi"]
    flips = [v + basis for v in (lv.get("flips") or {}).values() if v is not None]
    flip_up = max(flips) if flips else cap["lo"]
    above = sorted((x for x in lad if x["fut"] > last and x["kind"] in ("value", "unfilled")), key=lambda x: x["fut"])
    t1 = above[0] if above else None
    poor = [x for x in above if "poor" in x["label"] or x["kind"] == "unfilled"]
    t2 = poor[0] if poor else (above[1] if len(above) > 1 else None)
    below = sorted((x for x in lad if x["fut"] < line["lo"] and x["kind"] in ("value", "unfilled", "reference")),
                   key=lambda x: -x["fut"])
    d1 = next((x for x in below if "POC" in x["label"]), below[0] if below else None)
    d2 = next((x for x in below if x["kind"] == "unfilled" and (d1 is None or x["fut"] < d1["fut"])),
              below[1] if len(below) > 1 else None)
    spike = (t2 or cap)["fut"] if t2 else cap["lo"]
    back_under = (t1["fut"] if t1 else cap["lo"])
    rows = m.get("rows") or []
    up_trend = len(rows) >= 2 and rows[-1]["poc"] > rows[max(0, len(rows) - 6)]["poc"]   # vs a week ago
    move = "rebound" if up_trend else "decline"
    other = m.get("other") or {}
    o_name = other.get("symbol", "")

    def lv_(x: dict | None) -> str:
        return _f(x["fut"]) if x else "–"

    sc = [
        {"id": "continuation", "dir": UP, "title": "Continuation",
         "if": f"Cash holds {_f(pivot)} and gets back above the desk gamma flips ({sp.symbol} {_f(flip_up)}).",
         "then": f"Rotation up to {lv_(t1)}" + (f" and {lv_(t2)}" if t2 else "") + ", the unfinished business above.",
         "tell": (f"{o_name} back above its pivot {_f(other.get('pivot'))}; " if other.get("pivot") else "")
         + "front vol easing (VIX9D falling).",
         "trig": {"close_above": flip_up}},
        {"id": "pullback", "dir": BOTH, "title": f"A pullback inside the {move}",
         "if": f"Breaks {_f(pivot)} but stops at {_f(line['lo'])}–{_f(line['hi'])}: a tail, or no 30-minute close "
               f"below {_f(line['lo'])}.",
         "then": f"Balance between {_f(line['lo'])} and {_f(pivot)}, inside the multi-day value.",
         "tell": "Volume shrinks on the probe; the overnight low is the reference.",
         "trig": {"below": pivot, "line": line["lo"]}},
        {"id": "counter", "dir": DOWN, "title": "Counter-auction",
         "if": f"Two or more 30-minute closes below {_f(line['lo'])}.",
         "then": f"{lv_(d1)} ({d1['label'] if d1 else ''}), then {lv_(d2)}.",
         "tell": "VIX9D above VIX" + (f"; {o_name} through {_f(other.get('line'))}" if other.get("line") else "") + ".",
         "trig": {"line": line["lo"], "n_closes": 2}},
        {"id": "excess", "dir": DOWN, "title": "Excess at the high",
         "if": f"A spike to {_f(spike)} that fails and closes back under {_f(back_under)}.",
         "then": f"A selling tail marks the {move}'s top; {_f(pivot)} and then the line follow.",
         "tell": "The selling tail forms inside the first 90 minutes of the cash session.",
         "trig": {"spike": spike, "close_below": back_under}},
    ]
    return {"found": True, "line": line, "cap": cap, "pivot": pivot, "flip_up": flip_up, "list": sc,
            "move": move, "targets": {"t1": t1, "t2": t2, "d1": d1, "d2": d2}}


def evidence(m: dict, sc: dict) -> dict[str, list[dict]]:
    """Weighed bullets: dir up = supports dip-buying, down = argues for a counter-auction, both = cuts both ways."""
    rows, comps, on, last = m.get("rows") or [], m.get("comps") or {}, m.get("on"), m.get("last")
    lv, sp, basis = m.get("levels") or {}, m["spec"], m.get("basis") or 0.0
    auc: list[dict] = []
    opt: list[dict] = []
    if len(rows) >= 3:
        mig = [r["migration"] for r in rows[-3:]]
        hi = sum(x.startswith(("higher", "overlapping higher")) for x in mig)
        lo = sum(x.startswith(("lower", "overlapping lower")) for x in mig)
        d = UP if hi >= 2 else DOWN if lo >= 2 else BOTH
        auc.append({"dir": d, "head": {UP: "Value migrated higher.", DOWN: "Value migrated lower.",
                                       BOTH: "Value is overlapping."}[d],
                    "text": "Cash value areas: " + ", ".join(f"{_f(r['val'], 0)}–{_f(r['vah'], 0)}" for r in rows[-4:])
                    + f" ({', '.join(mig)})."})
    o = m.get("otf") or {}
    if o.get("ended"):
        auc.append({"dir": DOWN if o["ended"] == "up" else UP, "head": f"The one-time-frame {o['ended']} ended.",
                    "text": f"{_day(rows[-1]['day'])} broke a run of {o['prev_up'] if o['ended'] == 'up' else o['prev_down']} "
                            f"{'higher lows' if o['ended'] == 'up' else 'lower highs'}."})
    elif o.get("up", 0) >= 2 or o.get("down", 0) >= 2:
        up = o.get("up", 0) >= 2
        auc.append({"dir": UP if up else DOWN, "head": f"One-time-frame {'up' if up else 'down'}, day {o['up'] if up else o['down']}.",
                    "text": "Each session has made a " + ("higher low." if up else "lower high.")})
    if on and rows and last is not None:
        y = rows[-1]
        if on["low"] < y["low"] and last > y["low"]:
            auc.append({"dir": UP, "head": "The overnight dip was bought.",
                        "text": f"From {_f(on['low'])} back to {_f(last)}, above {_day(y['day'])}'s low ({_f(y['low'])})."})
        elif on["high"] > y["high"] and last < y["high"]:
            auc.append({"dir": DOWN, "head": "The overnight rally was sold.",
                        "text": f"From {_f(on['high'])} back to {_f(last)}, under {_day(y['day'])}'s high ({_f(y['high'])})."})
        elif last < y["low"]:
            auc.append({"dir": DOWN, "head": "Overnight trades below the last cash low.",
                        "text": f"{_f(last)} against a cash low of {_f(y['low'])}."})
        elif last > y["high"]:
            auc.append({"dir": UP, "head": "Overnight trades above the last cash high.",
                        "text": f"{_f(last)} against a cash high of {_f(y['high'])}."})
    c3 = comps.get("3_weeks")
    if c3:
        lo_ok, hi_ok = not c3.get("poor_low"), not c3.get("poor_high")
        if lo_ok != hi_ok:
            auc.append({"dir": UP if lo_ok else DOWN,
                        "head": "The low has excess, the high does not." if lo_ok else "The high has excess, the low does not.",
                        "text": f"Three-week low {_f(c3['low'])}, high {_f(c3['high'])}: the poor end is unfinished "
                                "business that tends to be revisited."})
    tw, lw = m.get("vol_week") or {}, m.get("vol_last_week") or {}
    if tw.get("avg") and lw.get("avg") and len(rows) >= 2:
        rising = rows[-1]["close"] > rows[max(0, len(rows) - 6)]["close"]      # over the last week
        more = tw["avg"] > lw["avg"]
        auc.append({"dir": (UP if rising else DOWN) if more else BOTH,
                    "head": f"Volume came with the {'rise' if rising else 'fall'}." if more else "Volume is lighter this week.",
                    "text": f"{sp.symbol} cash volume averaged {tw['avg'] / 1e3:,.0f}k this week against "
                            f"{lw['avg'] / 1e3:,.0f}k last week."})
    if m.get("gaps"):
        g = m["gaps"]
        auc.append({"dir": BOTH, "head": "Gaps are unrepaired.",
                    "text": "; ".join(f"{_f(x['low'])}–{_f(x['high'])} ({_day(x['from'])[:3]}→{_day(x['to'])[:3]})"
                                      for x in g[-3:]) + "."})
    spot = lv.get("spot")
    fl = {k: v for k, v in (lv.get("flips") or {}).items() if v is not None}
    if fl and last is not None:
        cash_now = last - basis
        d = UP if cash_now > max(fl.values()) else DOWN if cash_now < min(fl.values()) else BOTH
        txt = ", ".join(f"{k} {_f(v, 0)}" for k, v in fl.items())
        opt.append({"dir": d, "head": {UP: "Spot is above the flips.", DOWN: "Spot is below the flips.",
                                       BOTH: "Spot is between the flips."}[d],
                    "text": f"{sp.cash} zero gamma: {txt}. {sp.symbol} implies about {sp.cash} {_f(cash_now, 0)}. "
                            f"Net gamma {lv.get('net_bn', 0):+.2f} $bn per 1% measured at the {_f(spot, 0)} close."})
    pins = {k: v for k, v in (lv.get("pins") or {}).items() if v}
    if pins:
        opt.append({"dir": BOTH, "head": "Where the pin sits.",
                    "text": "Pin " + ", ".join(f"{_f(v, 0)} ({k})" for k, v in pins.items())
                    + (f"; max pain {_f(lv.get('max_pain'), 0)}" if lv.get("max_pain") else "")
                    + (f"; call wall {_f(lv.get('call_wall'), 0)}, put wall {_f(lv.get('put_wall'), 0)}"
                       if lv.get("call_wall") else "") + "."})
    rr = m.get("rr") or {}
    if rr.get("now") is not None:
        opt.append({"dir": BOTH, "head": "Skew " + ("is steep." if (rr.get("pct") or 50) > 75 else
                                                    "is flat." if (rr.get("pct") or 50) < 25 else "is mid-range."),
                    "text": f"{sp.cash} 30-day 25-delta risk reversal (put − call) {rr['now']:+.2f} vol pts; "
                            f"{rr.get('pct', '–')}th percentile of the last 60 sessions (high = puts dear)."})
    v = m.get("vol") or {}
    vix, v3m = (v.get("VIX") or {}).get("last"), (v.get("VIX3M") or {}).get("last")
    if vix and v3m:
        inv = vix > v3m
        opt.append({"dir": DOWN if inv else BOTH,
                    "head": "The VIX curve is inverted." if inv else "Vol is " + (
                        "rising from a low base." if (v.get("VIX") or {}).get("chg1", 0) > 0 else "settling."),
                    "text": f"VIX {_f(vix)} against VIX3M {_f(v3m)}; VVIX {_f((v.get('VVIX') or {}).get('last'))}."})
    return {"AUCTION": auc, "OPTIONS": opt, "CROSS-ASSET": m.get("cross_ev") or []}


def headline(m: dict, sc: dict, ev: dict) -> str:
    rows, on, last, sp = m.get("rows") or [], m.get("on"), m.get("last"), m["spec"]
    first = ""
    if on and rows and last is not None:
        y, tw = rows[-1], (m.get("comps") or {}).get("this_week") or {}
        in_val = tw and tw.get("val", 0) <= last <= tw.get("vah", 0)
        if on["low"] < y["low"] and last > y["low"]:
            first = "The overnight dip was bought back" + (" into weekly value" if in_val else "")
        elif on["high"] > y["high"] and last < y["high"]:
            first = "The overnight rally was sold back" + (" into weekly value" if in_val else "")
        elif last < y["low"]:
            first = "Overnight trade holds below the last cash low"
        elif last > y["high"]:
            first = "Overnight trade holds above the last cash high"
        else:
            first = "The overnight stayed inside the last cash range"
    ev_today = m.get("event_today")
    line = sc.get("line") or {}
    tail = f"{sp.symbol} {_f(line.get('lo'))}–{_f(line.get('hi'))} is the line." if line else ""
    mid = f". {ev_today} decides; " if ev_today else ". "
    return (first + mid + tail).strip() if first else ((f"{ev_today} decides; " if ev_today else "") + tail)


def lean(ev: dict) -> str:
    n_up = sum(x["dir"] == UP for g in ev.values() for x in g)
    n_dn = sum(x["dir"] == DOWN for g in ev.values() for x in g)
    return UP if n_up >= n_dn + 2 else DOWN if n_dn >= n_up + 2 else BOTH


def paras(m: dict, sc: dict) -> list[str]:
    """The read in four short paragraphs: overnight, what is fragile, the line, the event and the one-sigma."""
    sp, rows, on, last = m["spec"], m.get("rows") or [], m.get("on"), m.get("last")
    lv, basis, comps = m.get("levels") or {}, m.get("basis") or 0.0, m.get("comps") or {}
    out: list[str] = []
    if rows and on and last is not None:
        y = rows[-1]
        tw = comps.get("this_week") or {}
        where = ("above its value" if tw and last > tw.get("vah", 1e18) else
                 "inside its value" if tw and last >= tw.get("val", -1e18) else "below its value") if tw else ""
        share = m.get("share_above")
        out.append(f"Since the {_day(y['day'])} cash close {sp.symbol} has traded {_f(on['low'])}–{_f(on['high'])} "
                   f"and sits at {_f(last)}, " + (f"{where} for the week; " if where else "")
                   + (f"{share:.0f}% of this week's volume is above price." if share is not None else ""))
    frag = []
    o = m.get("otf") or {}
    if o.get("ended") == "up":
        frag.append(f"{_day(rows[-1]['day'])} ended the daily one-time-frame up")
    if lv.get("regime") == "short":
        frag.append(f"{sp.cash} is below every desk gamma flip ({_f(lv.get('flip_lo'), 0)}–{_f(lv.get('flip_hi'), 0)}), "
                    "so dealer hedging adds to moves instead of cushioning them")
    elif lv.get("regime") == "long":
        frag.append(f"{sp.cash} is above the desk gamma flips ({_f(lv.get('flip_lo'), 0)}–{_f(lv.get('flip_hi'), 0)}): "
                    "dealer hedging leans against moves")
    elif lv.get("regime"):
        frag.append(f"{sp.cash} sits inside the flip zone {_f(lv.get('flip_lo'), 0)}–{_f(lv.get('flip_hi'), 0)}")
    poor = [u for u in m.get("unfinished") or [] if u["side"] == "high" and last is not None and u["price"] > last]
    if poor:
        frag.append(f"the {_day(poor[-1]['day'])} high of {_f(poor[-1]['price'])} is poor and still unrepaired above")
    if frag:
        out.append("What is fragile: " + "; ".join(frag) + ".")
    line = sc.get("line") or {}
    t = sc.get("targets") or {}
    if line:
        txt = (f"The line is {sp.symbol} {_f(line['lo'])}–{_f(line['hi'])} ({sp.cash} {_f(line['lo'] - basis, 0)}–"
               f"{_f(line['hi'] - basis, 0)}). It holds: {'; '.join(line.get('labels') or [])}. ")
        txt += f"Above it a drop is a pullback; the first pivot is {_f(sc.get('pivot'))}. "
        if t.get("d1"):
            txt += f"Acceptance below {_f(line['lo'])} targets {_f(t['d1']['fut'])}"
            txt += f", then {_f(t['d2']['fut'])}." if t.get("d2") else "."
        out.append(txt)
    sig, close, a = lv.get("sigma"), lv.get("spot"), lv.get("atm") or {}
    if sig and close:
        ev = m.get("event_today")
        out.append((f"{ev} is today. " if ev else "")
                   + f"Remaining one-sigma is {_f(sig, 1)} {sp.cash} points"
                   + (f" against a {_f(a.get('straddle'), 1)}-point straddle" if a.get("straddle") else "")
                   + f", centred on the {_f(close, 2)} close: −1σ is {sp.cash} {_f(close - sig, 0)}, "
                     f"{sp.symbol} {_f(round((close - sig + basis) / sp.tick) * sp.tick)}.")
    return out
