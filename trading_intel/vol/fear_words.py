"""Weekly fear cards: the fixed wording rules (2026-12-20). Numbers in (vol/fear_facts.build), plain English out.

No AI writes these lines: every headline and takeaway is picked by a rule from the week's numbers, so the job runs on
the NAS alone. Markup for the card renderer: ``[calm words]`` = blue, ``{stress words}`` = coral.
"""
from __future__ import annotations

from datetime import date
from typing import Any

SIGN = {"r9": "9-day fear ÷ 3-month", "r30": "30-day fear ÷ 3-month", "gap": "1-month minus 3-month correlation",
        "cor": "1-month correlation", "share": "SPX swings vs average stock"}
COUNT = ("none", "one", "two", "three", "four", "all five")


def d_(iso: str | None, ref: str | None = None, wd: bool = False) -> str:
    """'Dec 18' ('Fri Dec 18' with wd; the year is added when it differs from ``ref``)."""
    if not iso:
        return "?"
    d = date.fromisoformat(iso)
    t = f"{d:%a} " if wd else ""
    return f"{t}{d:%b} {d.day}" + (f", {d.year}" if ref and d.year != int(ref[:4]) else "")


def pts(x: float, dp: int = 1) -> str:
    return f"{x:+.{dp}f}".replace("-", "−") if round(abs(x), dp) else f"{0:.{dp}f}"


def num(x: float, dp: int = 1) -> str:
    return f"{x + 1e-9 if x >= 0 else x:.{dp}f}".replace("-", "−")


def level(p: dict[str, Any], k: str) -> str:
    v = p["now"][{"cor": "COR1M"}.get(k, k)]
    return f"{v * 100:.0f}%" if k == "share" else num(v) if k in ("gap", "cor") else f"{v:.2f}"


def trip(k: str) -> str:
    return {"r9": "1.00", "r30": "1.00", "gap": "0", "cor": "25", "share": "55%"}[k]


def vix_note(p: dict[str, Any]) -> str:
    s, was = p["vix_since"], num(p["was"]["VIX"])
    if s and s["day"]:
        return f"{s['side'].capitalize()} since {d_(s['day'], p['day'])}. Was {was}"
    return f"Was {was} the Friday before" if date.fromisoformat(p["prev"]).weekday() == 4 else f"Was {was} last week"


# ---------------------------------------------------------------- 1 where we stand
def stand(p: dict[str, Any]) -> tuple[str, str]:
    s, o = p["score"], p["odds"]
    if s == 0:
        return ("Stress score [0 of 5]. Every sign is off.",
                f"after a 5 of 5 day, SPX fell 5%+ within a month {o['five']['dip5']:.0f}% of the time. "
                f"After 0 of 5: {o['zero']['dip5']:.0f}%.")
    head = (f"Stress score {{{s} of 5}}. " + ("Every sign is on." if s == 5 else "Most signs are on.")) if s >= 3 else (
        f"Stress score {s} of 5. {COUNT[s].capitalize()} sign{'s' if s > 1 else ''} on.")
    return head, (f"after days like this, SPX fell 5%+ within a month {o['today']['dip5']:.0f}% of the time. "
                  f"All days: {o['all']['dip5']:.0f}%.")


# ---------------------------------------------------------------- 2 five things
def five(p: dict[str, Any]) -> tuple[str, list[tuple[str, str, bool]], str]:
    n, w, x = p["now"], p["was"], p["spx"]
    wk, big = x["week"] * 100, x["big"]
    out: list[tuple[str, str, bool]] = []
    out.append((f"SPX {'up' if wk > 0 else 'down'} {abs(wk):.1f}% for the week." if abs(wk) >= 0.3 else "SPX flat for the week.",
                f"Closed at {n['SPX']:,.0f}. Biggest day: {d_(big['day'], wd=True)}, {pts(big['ret'] * 100)}%.", wk <= -3))
    dc = n["COR1M"] - w["COR1M"]
    out.append(("Stocks stopped moving as one." if dc <= -3 and n["COR1M"] < 20 else "Stocks move less as one, but still a lot."
                if dc <= -3 else "Stocks started moving as one." if dc >= 3 else "Stocks move together about the same.",
                (f"1-month correlation went from {w['COR1M']:.0f} to {n['COR1M']:.0f}" if round(w["COR1M"]) != round(n["COR1M"]) else
                 f"1-month correlation stayed near {n['COR1M']:.0f}") + f". Usual: {p['band']['COR1M']['mid']:.0f}.",
                dc >= 3))
    dv = n["VIX"] - w["VIX"]
    s = p["vix_since"]
    tail = f", the {s['side']} since {d_(s['day'], p['day'])}" if s and s["day"] else ""
    out.append(("Fear dropped fast." if dv <= -3 else "Fear eased." if dv <= -1 else "Fear jumped." if dv >= 3 else
                "Fear rose." if dv >= 1 else "Fear barely moved.", f"VIX {num(w['VIX'])} to {num(n['VIX'])}{tail}.", dv >= 3))
    g = x["rv20"] - n["VIX"]
    out.append(("Options price calm. SPX was not." if g > 3 and n["VIX"] < 25 else "SPX moves even more than options price." if g > 3 else "Options price more than SPX has moved." if g < -3 else
                "Options and SPX agree.", f"VIX is {n['VIX']:.0f}. SPX really moved at a {x['rv20']:.0f} pace over the last month.",
                g > 3))
    out.append(calendar(p))
    calm = p["score"] <= 1
    was_hot = max(s["score"] for s in p["scores"][-6:-1]) >= 3
    head = ("{Stress is on}" if p["score"] >= 3 else "Calm is back" if calm and was_hot else "{Fear is building}" if dv >= 3 else
            "[A calm week]" if calm else "A mixed week")
    head += ", {but swings were big}." if g > 3 and calm else "."
    so = ("the stress signs are on. Big moves both ways are normal here." if p["score"] >= 3 else
          "options are cheap against how much SPX has really moved. Another big day is not in the price." if g > 3 else
          "options cost more than SPX has been moving. The fear is paid for, but not seen in the moves yet." if g < -3 else
          "option prices and real moves agree. Nothing stands out.")
    return head, out, so


def calendar(p: dict[str, Any]) -> tuple[str, str, bool]:
    sp = [a for a in p["ahead"] if a["special"]]
    hol = [a for a in sp if a["note"].startswith("close")]
    if hol:
        t = ". ".join(f"{d_(a['day'], wd=True)} is closed" if a["note"] == "closed" else f"{d_(a['day'], wd=True)} {a['note']} ET"
                      for a in hol)
        return "Short holiday week.", t + ".", False
    ex = next((a for a in sp if a["note"] == "options expiry"), None)
    if ex:
        return "Monthly options expiry ahead.", f"{d_(ex['day'], wd=True)}. Big strikes can pin price until then.", False
    vx = next((a for a in sp if a["note"] == "VIX expiry"), None)
    if vx:
        return "VIX options expire this week.", f"{d_(vx['day'], wd=True)}, at the open.", False
    return "A normal week ahead.", "No holiday and no monthly options expiry.", False


# ---------------------------------------------------------------- 3 the three numbers
def three(p: dict[str, Any]) -> str:
    z = {k: p["band"][k]["zone"] for k in ("COR1M", "COR3M", "DSPX")}
    if all(v == "usual" for v in z.values()):
        return "All three are [back near normal]." if p["top"]["COR1M"] > p["band"]["COR1M"]["q3"] else "All three are [near normal]."
    word = {"low": "[low]", "high": "{high}", "usual": "normal"}
    if z["COR1M"] == z["COR3M"]:
        return f"Correlation is {word[z['COR1M']]}. Dispersion is {word[z['DSPX']]}."
    return f"1-month correlation is {word[z['COR1M']]}, 3-month is {word[z['COR3M']]}."


def versus(p: dict[str, Any], k: str) -> str:
    b = p["band"][k]
    r = b["now"] / b["mid"] - 1
    side = "Right on" if abs(r) < 0.02 else "Near" if abs(r) < 0.04 else "Above" if r > 0 else "Under"
    return f"{side} its usual {num(b['mid'])}"


# ---------------------------------------------------------------- 4 the map
BOX = {"panic": "Panic", "wave": "One big wave", "pickers": "Stock pickers", "quiet": "Quiet"}


def together(p: dict[str, Any]) -> tuple[str, str]:
    m, n, o = p["map"], p["now"], p["odds"]
    where = ("{We are in it.}" if m["box"] == "panic" else "[We just left it.]" if "panic" in m["box_before"] else
             f"[Now: {BOX[m['box']].lower()}.]")
    on, off = o["gap_on"]["dip5"], o["gap_off"]["dip5"]
    a, b = num(n["COR1M"]), num(n["COR3M"])
    so = (f"1-month ({a}) dropping back under 3-month ({b}). While it is above, SPX fell 5%+ within a month {on:.0f}% of the "
          f"time, against {off:.0f}% when it is not." if n["gap"] > 0 else
          f"1-month ({a}) going back above 3-month ({b}). When it is above, SPX fell 5%+ within a month {on:.0f}% of the time, "
          f"against {off:.0f}% when it is not.")
    return "{Both high = panic.} " + where, so


# ---------------------------------------------------------------- 5 what moved VIX
def moved(p: dict[str, Any]) -> tuple[str, str, float, float]:
    t, s = (sum(r[k] for r in p["split"]) for k in ("together", "single"))
    tot = t + s
    if abs(tot) < 1:
        return f"VIX barely moved: [{pts(tot)} points].", "a quiet week for VIX. Nothing to read into it.", t, s
    up, sh = tot > 0, t / tot
    word = f"VIX {'rose' if up else 'fell'} " + (f"{{{num(tot)} points}}" if up else f"[{num(-tot)} points]")
    if sh >= 0.55:
        return (word + ", mostly on correlation.", "people started to fear a drop that hits every stock at once." if up else
                "this was fear of a market-wide drop leaving, more than single stocks going quiet.", t, s)
    if sh <= 0.45:
        return (word + ", mostly on single stocks.", "single stocks got jumpier. Fear of a market-wide drop changed less." if up else
                "single stocks calmed down. Fear of a market-wide drop changed less.", t, s)
    return (word + ", from both sides.", ("stocks got jumpier and started moving as one. Both feed VIX." if up else
                                          "stocks got calmer and stopped moving as one. Both pulled VIX down."), t, s)


# ---------------------------------------------------------------- 6 fear line, 7 curve
def line(p: dict[str, Any]) -> tuple[str, str]:
    r9, b, h, o = p["now"]["r9"], p["band"]["r9"], p["holiday"], p["odds"]
    head = ("Near-term fear is {above the line}" if r9 > 1 else "Near-term fear is {close to the line}" if r9 > 0.95 else
            f"Near-term fear is {'[low]' if b['zone'] == 'low' else '[normal]' if b['zone'] == 'usual' else 'a bit high'}")
    head += f", partly {h['name']}." if h and r9 <= 0.95 else "."
    return head, (f"when 30-day fear is above the line, SPX fell 5%+ within a month {o['r30_on']['dip5']:.0f}% of the time. "
                  f"Below it: {o['r30_off']['dip5']:.0f}%.")


def curve(p: dict[str, Any]) -> tuple[str, str]:
    c = p["curve"]
    big = max(c, key=lambda r: abs(r["now"] - r["was"]))
    dv = big["now"] - big["was"]
    when = {"9 days": "the next days", "30 days": "the next month"}.get(big["name"], "the longer run")
    head = ("The fear curve [barely moved]." if abs(dv) < 0.7 else
            f"Fear for {when} " + ("{rose the most}." if dv > 0 else "[fell the most]."))
    v9, v30, v3 = p["now"]["VIX9D"], p["now"]["VIX"], p["now"]["VIX3M"]
    if v9 > v3:
        return head, "the curve is upside down: people fear the next days more than the next months. That is a stress shape."
    if v9 > v30 or v30 > v3:
        return head, "the front is bent: some near-term fear is still in the price."
    h = p["holiday"]
    return head, "the normal upward shape: the next days look calmer than the next months." + (
        f" Part of the low 9-day number is just {h['name']}." if h else "")


# ---------------------------------------------------------------- 8 protection
def protect(p: dict[str, Any]) -> tuple[str, str]:
    a, b = p["skew"]["now"], p["skew"]["old"]
    ch = {k: a[k] / b[k] - 1 for k in ("crash", "put", "atm", "call")}
    rest = [ch[k] for k in ("put", "atm", "call")]
    dr = a["ratio"] - b["ratio"]
    if max(abs(x) for x in ch.values()) < 0.03:
        return "Option prices [barely moved].", "nobody rushed to buy or sell protection this week."
    if all(x < 0 for x in ch.values()):
        head = "All options [cheaper]" + (", {crash insurance least}." if ch["crash"] > max(rest) + 0.02 else
                                          ", [crash insurance most]." if ch["crash"] < min(rest) - 0.02 else ".")
    elif all(x > 0 for x in ch.values()):
        head = "All options {pricier}" + (", {crash insurance most}." if ch["crash"] > max(rest) + 0.02 else
                                          ", crash insurance least." if ch["crash"] < min(rest) - 0.02 else ".")
    elif ch["crash"] > 0 > ch["call"]:
        head = "Paying {more for crash insurance}, less for upside."
    elif ch["crash"] < 0 < ch["call"]:
        head = "Paying [less for crash insurance], more for upside."
    else:
        head = "Option prices were mixed."
    if ch["atm"] < 0:
        so = ("fear is down, but people still pay up for crash insurance." if dr >= 0.02 else
              "fear is down, and people are letting go of crash insurance too." if dr <= -0.02 else
              "fear is down across the board.")
    else:
        so = ("fear is up, and crash insurance leads it." if dr >= 0.02 else
              "all options got pricier. It is not a rush for crash insurance.")
    return head, so


# ---------------------------------------------------------------- 9 selloff, 10 history
def selloff(p: dict[str, Any]) -> tuple[str, str]:
    z, j = p["band"]["wing"]["zone"], p["wing"]["jump"]
    head = {"low": "Less fear of [everything falling at once].", "usual": "Fear of everything falling at once is [normal].",
            "high": "{More fear of everything falling at once}."}[z]
    so = {"low": "the market is not paying for an all-stocks drop now.", "usual": "nothing unusual in the price of an all-stocks drop.",
          "high": "the market pays up for a drop that hits everything."}[z]
    if j["to"] - j["from"] >= 5:
        so += f" On {d_(j['day'])} this gap jumped from {j['from']:.0f} to {j['to']:.0f} in one day. Watch for a jump like that."
    return head, so


def history(p: dict[str, Any]) -> tuple[str, str, tuple[str, str, str]]:
    s, L, base = p["streak"], p["streak"]["last"], p["odds"]["all"]["dip5"]
    many = f"{L['n']} close{'s' if L['n'] != 1 else ''}"
    if L["open"] and L["n"] >= 3:
        head, tile = f"The streak is on: {{{L['n']} closes}}.", (many, "this streak so far", f"Since {d_(L['start'], p['day'])}. ")
    elif not L["open"] and L["n"] >= 8 and L["since_end"] <= 10:
        head = "Streak over. {Not an all-clear yet}."
        tile = (many, "this streak", f"{d_(L['start'])} to {d_(L['end'])}. ")
    else:
        head, tile = "[No long streak] right now.", (many, "the last streak", f"Ended {d_(L['end'], p['day'])}. ")
    r = s["dip5"] / s["n"] * 100 / base
    than = "about twice as common as" if r >= 1.7 else "more common than" if r >= 1.25 else "about as common as" if r > 0.8 else "less common than"
    up = s["up"] / s["n"]
    lead = "most of the time SPX is higher a month later" if up > 0.55 else "a month later SPX is up about as often as down"
    so = f"after a long streak ends, {lead}, {'but' if r >= 1.25 else 'and'} a 5% dip on the way is {than} normal."
    return head, so, (tile[0], tile[1], tile[2] + f"Half of all streaks last {int(s['half'])} closes or fewer")


# ---------------------------------------------------------------- 11 what to watch
def watch(p: dict[str, Any]) -> tuple[str, str]:
    on = [w for w in p["watch"] if w["on"]]
    off = sorted((w for w in p["watch"] if not w["on"]), key=lambda w: -w["p"])
    near = [w for w in off if w["p"] >= 0.85]
    n = p["now"]

    def need(k: str) -> str:
        if k == "gap":
            return (f"1-month correlation: it needs {num(-n['gap'])} more points to go above 3-month "
                    f"({num(n['COR1M'])} vs {num(n['COR3M'])}).")
        nm = SIGN[k][0].lower() + SIGN[k][1:] if k != "share" else SIGN[k]
        return f"{nm}: now {level(p, k)}, it trips at {trip(k)}."
    if len(on) >= 3:
        return (f"Five signs, {{{COUNT[len(on)]} on}}.",
                "stress is on. It ends when these signs switch off. First to watch: " + need_off(p, on))
    if on:
        return (f"Five signs, {COUNT[len(on)]} on.", f"not calm, not panic. Next to trip: {need(off[0]['k'])}")
    tail = "" if not near else " One is close." if len(near) == 1 else f" {COUNT[len(near)].capitalize()} are close."
    return f"Five signs, [none on].{tail}", f"calm for now. Watch {need(off[0]['k'])}"


def need_off(p: dict[str, Any], on: list[dict[str, Any]]) -> str:
    if not on:
        return "none is on now."
    k = min(on, key=lambda w: abs(w["now"] / w["trip"] - 1) if w["trip"] else abs(w["now"]) / 10)["k"]
    n = p["now"]
    if k == "gap":
        return f"1-month correlation back under 3-month ({num(n['COR1M'])} vs {num(n['COR3M'])})."
    return f"{SIGN[k]} back under {trip(k)} (now {level(p, k)})."


# ---------------------------------------------------------------- Discord text
def _plain(t: str) -> str:
    return t.translate(str.maketrans("", "", "[]{}"))


def text(p: dict[str, Any], kind: str) -> str:
    """The short plain read above the pictures."""
    n, w = p["now"], p["was"]
    head, so = stand(p)
    _, bottom = watch(p)
    if kind == "alert":
        a = p["alert"]
        return (f"**Stress alert, {d_(p['day'], wd=True)} close: score {p['score']} of 5**\n"
                f"First time at {4}+ after 10 quiet closes. This happens about {a['per_year']:.0f} times a year.\n"
                f"**Why it matters:** in {a['n']} past cases SPX dipped 5%+ within a month {a['dip5']} times, "
                f"and was higher a month later {a['up']} times.\n**Watch:** " + need_off(p, [x for x in p["watch"] if x["on"]]))
    if kind == "short":
        return (f"**Midweek fear check, {d_(p['day'], wd=True)} close**\n{_plain(head)} VIX {num(w['VIX'])} last week, {num(n['VIX'])} now.\n"
                f"**Why it matters:** {so}\n**Bottom line:** {bottom}")
    f_head, items, f_so = five(p)
    m_head, m_so, _, _ = moved(p)
    return (f"**Weekly fear read, week to {d_(p['day'], wd=True)}**\n{_plain(f_head)} {_plain(head)}\n"
            f"**What happened:** {items[0][0]} {items[0][1]} {_plain(m_head)}\n**What's behind it:** {m_so}\n"
            f"**Why it matters:** {f_so} Also, {so}\n**Watch:** {bottom}")
