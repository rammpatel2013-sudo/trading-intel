"""trade_safety.py - created 2026-12-03. "How safe to trade?" — one read for the market, SPX 0DTE and week swings.

Mithil 12/03 (after Citadel's "December: Technicals are Healing" note): a page from OUR data, visual, under a minute.
Three verdicts (market / SPX 0DTE / week swing in stocks), a ten-line healing checklist, the SPX level ladder, what
history says, the 0DTE and swing conditions, and a flow + event calendar.

collect(session) reads existing tool functions only (no vendor calls, no new table); assemble(inp) is pure and turns
those outputs into the page payload (tested). History numbers come from the pre-registered 12/03 test
(laptop research/safety_20261203, project doc claude/what-we-know-ledger-adds-20261203-ivrv.md).
Descriptor only (rule 4): conditions and history, not trade signals. Thresholds v1, untested as a score.
"""
from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from trading_intel.timeutils import eastern_today

G, A, R, N = "g", "a", "r", "n"  # green / amber / red / no data

# Pre-registered test 2026-12-03 (SPX 1990-2026, SqueezeMetrics GEX 2011-2026), next 5 sessions.
HIST_BIG2 = {"normal": 22, "shock": 70, "deep": 83, "deep_episodes": 12}  # P(a 2%+ day)
HIST_BROKEN = {"gex_high": 11, "all": 17, "gex_low": 25}  # P(next-week realized vol > VIX)
SHOCK_RV21 = 25.0  # 1-month realized vol that marks a post-shock week
DEEP_GAP = -10.0  # VIX - RV21 at or below this = "like now"
BIG_NAMES = 25  # earnings of the N biggest S&P names by market cap go on the calendar
EVENTS_JSON = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "events.json"


def _f(v: Any) -> float | None:  # noqa: ANN401
    try:
        x = None if v is None else float(v)
    except (TypeError, ValueError):
        return None
    return None if x is None or math.isnan(x) else x


def _rv(closes: list[float], n: int) -> float | None:
    if len(closes) < n + 1:
        return None
    r = [math.log(b / a) for a, b in zip(closes[-n - 1:-1], closes[-n:]) if a and b]
    if len(r) < 2:
        return None
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1) * 252) * 100


def _md(d: str | date | None) -> str:
    s = str(d or "")
    return f"{int(s[5:7])}/{int(s[8:10])}" if len(s) >= 10 else s


def _dow(d: str) -> str:
    try:
        return date.fromisoformat(d[:10]).strftime("%a")
    except ValueError:
        return ""


def _short(label: str) -> str:
    """'FOMC decision 14:00 · presser 14:30' -> 'Fed decision'; 'Jobs report (Nov)' -> 'Jobs report'."""
    lab = (label or "").split(" (")[0].split(" ·")[0]
    lab = " ".join(w for w in lab.split() if not (len(w) == 5 and w[2] == ":"))
    return lab.replace("FOMC decision", "Fed decision")


def _fmt(p: float | None) -> str:
    return "–" if p is None else f"{p:,.0f}"


# ------------------------------------------------------------------ pure: inputs -> payload
def checklist(inp: dict) -> list[dict]:  # noqa: C901, PLR0912, PLR0915 - one rule per line, kept flat on purpose
    rows: list[dict] = []
    vc = inp.get("vc") or {}
    rv5, rv21 = _f(inp.get("rv5")), _f(inp.get("rv21"))

    def add(c, name, val, why):  # noqa: ANN001, ANN202
        rows.append({"c": c, "name": name, "val": val, "why": why})

    ex = _f(vc.get("exposure"))
    if ex is None:
        add(N, "Vol-control funds", "no data", "")
    else:
        c = G if ex >= 0.6 else (R if (rv5 is not None and rv21 is not None and rv5 >= rv21) else A)
        nxt = vc.get("first_buy")
        why = ("fully invested" if c == G else "still selling: recent days wilder than the month" if c == R
               else f"low = fuel; buys only if days stay calm{' (first step ' + _md(nxt) + ')' if nxt else ''}")
        add(c, "Vol-control funds", f"{ex * 100:.0f}% invested", why)

    cta = inp.get("cta") or {}
    sc = _f(cta.get("score_100"))
    if sc is None:
        add(N, "CTA trend funds", "no data", "")
    else:
        c = G if sc >= 25 else R if sc <= -25 else A
        sell = inp.get("cta_sell")
        buy = inp.get("cta_buy")
        why = " · ".join(x for x in (f"sell below {_fmt(sell)}" if sell else "",
                                     f"buy above {_fmt(buy)}" if buy else "") if x)
        add(c, "CTA trend funds", f"{'long' if sc >= 25 else 'short' if sc <= -25 else 'flat'} ({sc:+.0f} of 100)", why)

    gm = inp.get("gamma") or {}
    spot, flip, net = _f(inp.get("spot")), _f(gm.get("flip")), _f(gm.get("net"))
    if flip is None or spot is None:
        add(N, "Dealer gamma", "no data", "")
    else:
        dist = (spot - flip) / spot * 100
        long_ = spot >= flip
        c = R if not long_ else (G if dist >= 1.0 else A)
        prev = _f(gm.get("net_prev"))
        chg = f"; net {prev:.0f} → {net:.0f}" if prev is not None and net is not None else ""
        add(c, "Dealer gamma", "long" + (", thin" if c == A else "") if long_ else "short",
            f"flip {_fmt(flip)} is {abs(spot - flip):.0f} pts {'under' if long_ else 'over'} spot{chg}")

    vx = inp.get("vix") or {}
    v, v9, v3, vv = _f(vx.get("vix")), _f(vx.get("vix9d")), _f(vx.get("vix3m")), _f(vx.get("vvix"))
    if v is None:
        add(N, "Fear gauge", "no data", "")
    else:
        inverted = v9 is not None and v3 is not None and v9 > v3
        c = R if (v >= 25 or inverted) else G if v < 20 else A
        curve = ("curve inverted (short-term fear)" if inverted else "curve sloping up") if v9 and v3 else ""
        add(c, "Fear gauge", f"VIX {v:.1f}", " · ".join(x for x in (
            f"{curve} (9-day {v9:.1f} vs 3-month {v3:.1f})" if curve else "", f"VVIX {vv:.0f}" if vv else "") if x))

    if rv21 is None:
        add(N, "Real moves", "no data", "")
    else:
        c = G if (rv5 or 99) < 15 and rv21 < 20 else R if (rv5 or 0) >= 25 else A
        why = ("recent days calm; big days still inside the month" if c == A and (rv5 or 99) < 15
               else "recent days still wild" if c == R else "calm")
        add(c, "Real moves (realized vol)", f"5-day {rv5:.0f}% · 1-month {rv21:.0f}%" if rv5 else f"1-month {rv21:.0f}%", why)

    sk = inp.get("skew") or {}
    rr, med, prev, peak = (_f(sk.get(k)) for k in ("now", "median", "prev", "peak"))
    if rr is None:
        add(N, "Put skew", "no data", "")
    else:
        rebid = prev is not None and rr - prev >= 1.0
        c = R if (med and rr >= 1.5 * med) else A if (rebid or (med and rr > med)) else G
        why = (f"fell {peak:.1f} → {min(rr, prev or rr):.1f}" if peak and peak > rr + 2 else "") + (
            f", re-bid to {rr:.1f} today" if rebid else "")
        add(c, "Put skew (1-month)", f"{rr:.1f} pts", (why.strip(", ") or f"normal ~{med:.1f}") if med else why)

    ic = inp.get("corr") or {}
    c1, pct, pk = _f(ic.get("cor1m")), _f(ic.get("pct")), _f(ic.get("peak"))
    if c1 is None:
        add(N, "Stocks moving together", "no data", "")
    else:
        c = R if (pct or 0) >= 0.85 else G if (pct or 1) <= 0.6 else A
        add(c, "Stocks moving together", f"COR1M {c1:.1f}",
            f"was {pk:.0f} at the low — panic correlation gone" if pk and pk > c1 + 8 and c == G else
            f"{(pct or 0) * 100:.0f}th percentile of the year")

    cr = inp.get("credit") or {}
    hy, hpk, h5 = _f(cr.get("now")), _f(cr.get("peak")), _f(cr.get("ago5"))
    if hy is None:
        add(N, "Credit", "no data", "")
    else:
        c = R if (hy >= 5 or (h5 is not None and hy - h5 > 0.15)) else G if (hpk is None or hy <= hpk - 0.15) else A
        add(c, "Credit", f"HY spread {hy:.2f}%", f"eased from {hpk:.2f}% peak" if hpk and hpk > hy + 0.05 else
            "widening" if c == R else "steady")

    br = inp.get("breadth") or {}
    a200, msum, mosc = _f(br.get("pct_above_200")), _f(br.get("mcclellan_sum")), _f(br.get("mcclellan_osc"))
    if a200 is None:
        add(N, "S&P breadth", "no data", "")
    else:
        c = R if a200 < 40 else G if (a200 >= 60 and (msum or 0) > 0) else A
        add(c, "S&P breadth", f"{a200:.0f}% above 200-day",
            f"McClellan oscillator {mosc:+.0f}, summation {msum:+.0f}" if mosc is not None and msum is not None else "")

    eq = inp.get("equity") or {}
    md, d10 = _f(eq.get("median_drawdown")), _f(eq.get("pct_down_10"))
    if md is None:
        add(N, "Typical stock", "no data", "")
    else:
        c = G if md >= -8 else R if md <= -15 else A
        nh = _f(eq.get("nhnl_10d"))
        add(c, "Typical stock", f"{md:.1f}% from high", " · ".join(x for x in (
            f"{d10:.0f}% of stocks down 10%+" if d10 is not None else "",
            ("new lows beat new highs" if nh < 0 else "new highs beat new lows") if nh is not None else "") if x))
    return rows


def ladder(inp: dict) -> list[dict]:
    spot = _f(inp.get("spot"))
    if spot is None:
        return []
    lv: list[tuple[float, str, str]] = [(spot, "SPX now", "spot")]
    gm, wk = inp.get("gamma") or {}, inp.get("week") or {}
    flip = _f(gm.get("flip"))
    sell = _f(inp.get("cta_sell"))
    if flip is not None:
        both = sell is not None and abs(sell - flip) <= 0.005 * spot
        lv.append((flip, "KEY: gamma flip" + (" + CTA sell" if both else ""), "key"))
    if sell is not None and not (flip is not None and abs(sell - flip) <= 0.005 * spot):
        lv.append((sell, "CTA selling starts", "down"))
    if _f(inp.get("cta_buy")) is not None:
        lv.append((_f(inp["cta_buy"]), "CTA buying starts", "up"))
    for k, lab in (("long_above", "Dealer support"), ("long_below", "Dealer support")):
        if _f(wk.get(k)) is not None:
            lv.append((_f(wk[k]), lab, "up"))
    if _f(wk.get("line")) is not None and abs(_f(wk["line"]) - (flip or 0)) > 5:
        lv.append((_f(wk["line"]), "Biggest dealer short-gamma strike", "down"))
    cone = wk.get("cone") or []
    if len(cone) == 2:
        lv += [(_f(cone[1]), f"{wk.get('cone_day', '')} move range top".strip(), "cone"),
               (_f(cone[0]), f"{wk.get('cone_day', '')} move range low".strip(), "cone")]
    if _f(inp.get("bbl")) is not None:
        lv.append((_f(inp["bbl"]), "Bull/Bear Line (−10% from high)", "down"))
    out = []
    for p, lab, kind in sorted((x for x in lv if x[0] is not None), key=lambda t: -t[0]):
        if abs(p - spot) / spot <= 0.08:
            out.append({"p": round(p), "label": lab, "kind": kind})
    return out


def _events_ahead(inp: dict, today: date, days: int) -> list[dict]:
    end = today + timedelta(days=days)
    return [e for e in inp.get("events") or [] if today < date.fromisoformat(e["d"]) <= end]


def calendar(inp: dict, today: date) -> list[dict]:
    rows = []
    for e in _events_ahead(inp, today, 30):
        k = e.get("kind", "")
        c = R if k in ("Data", "Fed") else A
        rows.append({"d": e["d"], "c": c, "text": e["label"] + (f" {e['t']}" if e.get("t") and e["t"] not in e["label"] else "")})
    vc = inp.get("vc") or {}
    seen = set()
    for b in vc.get("big_days") or []:
        d = b.get("leaves_1m")
        if d and d > today.isoformat() and d not in seen:
            seen.add(d)
            rows.append({"d": d, "c": G, "text": f"Vol-control buying step ({_md(b['date'])} {b['move']:+.1f}% leaves the month)"})
    for d, names in sorted((inp.get("earnings") or {}).items()):
        if today.isoformat() < d <= (today + timedelta(days=14)).isoformat():
            rows.append({"d": d, "c": A, "text": "Earnings: " + ", ".join(names[:5])})
    rows.sort(key=lambda r: (r["d"], r["c"] != R))
    for r in rows:
        r["label"] = f"{_dow(r['d'])} {_md(r['d'])}"
    return rows[:10]


def assemble(inp: dict, today: date | None = None) -> dict:  # noqa: C901, PLR0912, PLR0915
    today = today or eastern_today()
    ck = checklist(inp)
    ng = sum(r["c"] == G for r in ck)
    na = sum(r["c"] == A for r in ck)
    nr = sum(r["c"] == R for r in ck)
    spot = _f(inp.get("spot"))
    gm = inp.get("gamma") or {}
    flip = _f(gm.get("flip"))
    vx = inp.get("vix") or {}
    v, v9, v3 = _f(vx.get("vix")), _f(vx.get("vix9d")), _f(vx.get("vix3m"))
    rv21 = _f(inp.get("rv21"))
    gap = (v - rv21) if (v is not None and rv21 is not None) else None
    post_shock = rv21 is not None and rv21 >= SHOCK_RV21
    deep = post_shock and gap is not None and gap <= DEEP_GAP
    gexp = _f((inp.get("sqz") or {}).get("gex_pct"))

    # market verdict
    mc = R if nr >= 3 else G if ng >= 7 else A
    mhead = {G: "Healed", A: "Healing, not healed" if ng >= nr else "Mixed", R: "Damaged"}[mc]
    msub = f"{ng} green · {na} amber · {nr} red." + (f" Holds while SPX stays above {_fmt(flip)}." if flip and spot is not None and spot >= flip else
                                                         f" SPX is under the gamma flip {_fmt(flip)}." if flip and spot is not None else "")

    # 0DTE verdict
    nxt = [e for e in _events_ahead(inp, today, 7) if e.get("kind") in ("Data", "Fed")]
    soon = [e for e in nxt if date.fromisoformat(e["d"]) <= today + timedelta(days=1 if today.weekday() < 4 else 3)]
    short_g = spot is not None and flip is not None and spot < flip
    inverted = v9 is not None and v3 is not None and v9 > v3
    thin = spot is not None and flip is not None and not short_g and (spot - flip) / spot < 0.01
    oc = R if (short_g or inverted) else A if (thin or post_shock or soon) else G
    ohead = {R: "Small only, no flies", A: "Trade at half size", G: "Normal size"}[oc]
    why = []
    if short_g:
        why.append("dealers short gamma: moves run")
    elif thin:
        why.append("dealers long gamma but thin")
    if inverted:
        why.append("fear curve inverted")
    if nxt:
        why.append("Events: " + ", ".join(f"{_short(e['label'])} {_dow(e['d'])}" for e in nxt[:3]))
    if spot is None:                       # never "Normal size" because the price is missing
        oc, ohead = N, "Data not ready"
        why = [inp.get("price_why") or "no SPX close stored for this session"]
    osub = (lambda t: t[:1].upper() + t[1:])(". ".join(why)) + "." if why else "Long gamma, calm curve, no big events."

    # swing verdict
    eq = inp.get("equity") or {}
    ec = {"green": G, "amber": A, "yellow": A, "red": R}.get(str(eq.get("color", "")).lower(), N)
    shead = {G: "Buy setups OK", A: "Small starters only", R: "Watch, don't buy", N: "No gate data"}[ec]
    ssub = (f"Equity gate {eq.get('color', '?')} {eq.get('score', 0):+d}" if eq.get("score") is not None else "") + (
        f" for {eq['streak']} sessions" if eq.get("streak", 0) > 1 else "") + "."
    md = _f(eq.get("median_drawdown"))
    if md is not None:
        ssub += f" Typical stock {md:.0f}% from its high."

    # 0DTE rows
    v9d = v9 or v
    odte = []
    if flip is not None:
        odte.append({"c": G, "k": f"Above {_fmt(flip)}", "t": "Dealers long gamma: moves get faded. Flies and credit spreads OK after 10:00."})
        odte.append({"c": R, "k": f"Below {_fmt(flip)}", "t": "Dealers short gamma" + (" + CTA selling" if inp.get("cta_sell") and abs(_f(inp["cta_sell"]) - flip) <= 0.005 * (spot or 1) else "") + ": moves run. No flies; spreads only far out."})
    if v9d and spot:
        day = spot * v9d / 100 / math.sqrt(252)
        wk = inp.get("week") or {}
        cone = wk.get("cone") or []
        odte.append({"c": A, "k": "Normal day", "t": f"±{day:.0f} pts (VIX9D {v9d:.0f})." + (
            f" {wk.get('cone_day', 'Week')} range {_fmt(cone[0])}–{_fmt(cone[1])}." if len(cone) == 2 else "")})
    if nxt:
        parts = []
        for e in nxt[:3]:
            lab = _short(e["label"])
            parts.append(f"{lab} {_dow(e['d'])}: " + ("nothing new after 13:30" if e.get("kind") == "Fed" else "wait to 10:00"))
        odte.append({"c": A, "k": "Event days", "t": " · ".join(parts) + "."})
    if post_shock:
        odte.append({"c": A, "k": "History", "t": f"After shocks like this, a 2% day came within 5 sessions "
                     f"{HIST_BIG2['shock']}–{HIST_BIG2['deep']}% of the time (normal {HIST_BIG2['normal']}%) → half size."})
    else:
        odte.append({"c": G, "k": "History", "t": f"Normal weeks: a 2% day within 5 sessions {HIST_BIG2['normal']}% of the time."})

    # swing rows
    swing = []
    gate = _gate(inp.get("swing_gate"), today)
    if gate and gate["verdict"] != "NO DATA":
        swing.append({"c": gate["c"], "k": f"Tested Go/No-Go: {gate['verdict']}",
                      "t": f"{gate['head']}. {gate['odds_line']}"})
    if eq:
        hist = eq.get("recent") or []
        old = hist[-1]["score"] if len(hist) > 1 else None
        swing.append({"c": ec, "k": "Gate", "t": f"{str(eq.get('color', '')).title()} {eq.get('score', 0):+d}" + (
            f" (was {old:+d} on {_md(hist[-1]['date'])})" if old is not None and old != eq.get("score") else "") + "."})
        neg = [x["means"] for x in eq.get("votes") or [] if (x.get("value") or 0) < 0]
        if neg and ec != G:
            swing.append({"c": A, "k": "Turns better when", "t": "; ".join(neg[:3]) + " — these votes turn up."})
    vc = inp.get("vc") or {}
    steps = [b for b in vc.get("big_days") or [] if (b.get("leaves_1m") or "") > today.isoformat()]
    if steps:
        swing.append({"c": G, "k": "Tailwinds coming", "t": "Vol-control buying steps on " + ", ".join(_md(d) for d in sorted({b["leaves_1m"] for b in steps})) + " if days stay calm."})
    er = [(d, n) for d, n in sorted((inp.get("earnings") or {}).items()) if today.isoformat() < d <= (today + timedelta(days=7)).isoformat()]
    if er:
        swing.append({"c": R, "k": "Big earnings soon", "t": " · ".join(f"{', '.join(n[:4])} {_md(d)}" for d, n in er[:3]) + " — no new entries in those names before."})

    hist_big = [("Normal week", HIST_BIG2["normal"], not post_shock),
                ("After a shock", HIST_BIG2["shock"], post_shock and not deep),
                ("Shock + VIX far under realized", HIST_BIG2["deep"], deep)]
    lo = gexp is not None and gexp < 50
    hist_broken = [("Dealer gamma high", HIST_BROKEN["gex_high"], gexp is not None and not lo),
                   ("All weeks", HIST_BROKEN["all"], gexp is None),
                   (f"Dealer gamma low{f' ({gexp:.0f}th pct)' if lo else ''}", HIST_BROKEN["gex_low"], lo)]

    return {
        "asof": inp.get("asof"), "spot": spot,
        "verdicts": [{"c": mc, "k": "Market", "h": mhead, "s": msub},
                     {"c": oc, "k": "SPX 0DTE", "h": ohead, "s": osub},
                     {"c": ec, "k": "Week swing (stocks)", "h": shead, "s": ssub}],
        "checklist": ck, "counts": {"g": ng, "a": na, "r": nr},
        "ladder": ladder(inp), "key": flip,
        "odte": odte, "swing": swing, "calendar": calendar(inp, today),
        "vc_path": [{"d": p["date"], "x": p["exposure"]} for p in vc.get("path") or []],
        "vc_now": vc.get("exposure"),
        "hist_big": hist_big, "hist_broken": hist_broken,
        "rv5": _f(inp.get("rv5")), "rv21": rv21, "gap": gap, "gex_pct": gexp,
        "sources": inp.get("sources") or [],
        "heal": _heal(inp.get("heal")),
        "swing_gate": gate,
        "regime": _regime(inp.get("regime")),
        "thrust": inp.get("thrust"),
    }


def _gate(g: dict | None, today: date) -> dict | None:
    """2026-12-10: the Swing Go/No-Go card (trading_intel/market/swing_gate.py, rules frozen by the 12/10 test)."""
    if not g:
        return None
    from trading_intel.market import swing_gate

    return swing_gate.build(g, today)


def _regime(c: dict | None) -> dict | None:
    """2026-12-21: market regime score (4 pillars) + moving-average chips (trading_intel/market/regime_strip.py)."""
    if not c:
        return None
    from trading_intel.market import regime_strip

    return regime_strip.build(c)


def _heal(h: dict | None) -> dict | None:
    """2026-12-10: the market repair checklist block (trading_intel/market/heal_check.py)."""
    if not h:
        return None
    from trading_intel.market import heal_check

    return heal_check.build(h)


def thrust_read(session: Any, today: date) -> dict | None:  # noqa: ANN401
    """2026-12-21: the top-1,000 breadth line (breadth_snapshots, source top1000)."""
    from trading_intel.market import breadth_thrust
    from trading_intel.scheduler.jobs.exchange_breadth import thrust_line

    return breadth_thrust.read(thrust_line(session, today))


# ------------------------------------------------------------------ DB -> inputs (no vendor calls)
def collect(session: Any, today: date | None = None) -> dict:  # noqa: ANN401, C901, PLR0912, PLR0915
    """Every source in its own try: a failed source shows as grey 'no data', the rest still builds."""
    from sqlalchemy import func, select

    from trading_intel.mcp import em_tools as em

    today = today or eastern_today()
    inp: dict = {"sources": []}

    def note(name: str, ok: bool) -> None:
        inp["sources"].append({"name": name, "ok": ok})

    # 2026-12-23 one close: the newest FINISHED session's close or none (12/22 evening showed 12/21's 7,349 as "SPX now")
    from datetime import datetime, time

    from trading_intel.market import prices
    from trading_intel.timeutils import eastern_now

    day = prices.finished_session(eastern_now() if today == eastern_today() else datetime.combine(today, time(23, 59)))
    inp["asof"] = str(day)
    try:
        got = prices.closes(session, "SPX", 80, day)
        closes = [v for _, v in got["rows"]]
        inp["price_why"] = got["why"]
        if closes:
            inp.update(spot=closes[-1], rv5=_rv(closes, 5), rv21=_rv(closes, 21))
        note("SPX closes", bool(closes))
    except Exception:  # noqa: BLE001
        note("SPX closes", False)
    try:
        r = (em.get_vol_control_flow(session, "SPX") or {}).get("vol_control_read") or {}
        cm = r.get("calm_month") or {}
        inp["vc"] = {"exposure": _f(r.get("exposure_now")), "first_buy": cm.get("first_meaningful_buy"),
                     "path": [{"date": p["date"], "exposure": p["exposure"]} for p in cm.get("path") or []],
                     "big_days": [{"date": b["date"], "move": b["move_pct"], "leaves_1m": b["leaves_1m"]}
                                  for b in r.get("big_days") or []]}
        note("vol-control", True)
    except Exception:  # noqa: BLE001
        note("vol-control", False)
    try:
        cta = em.get_cta_levels(session, "SPX") or {}
        last = _f(cta.get("last"))
        inp["cta"] = {"score_100": cta.get("score_100")}
        fl = cta.get("flips") or []
        below = [f["flip"] for f in fl if f.get("now") == "long" and last and f["flip"] < last and (last - f["flip"]) / last < 0.05]
        above = [f["flip"] for f in fl if f.get("now") == "short" and last and f["flip"] > last]
        inp["cta_sell"] = max(below) if below else None
        inp["cta_buy"] = min(above) if above else None
        note("CTA replica", True)
    except Exception:  # noqa: BLE001
        note("CTA replica", False)
    try:
        from trading_intel.mcp import tools as t

        rows = (t.get_gamma_history(session, "SPX", days=5) or {}).get("rows") or []
        if rows:
            inp["gamma"] = {"flip": _f(rows[-1].get("gex_flip")), "net": _f(rows[-1].get("gex_total")),
                            "net_prev": _f(rows[-2].get("gex_total")) if len(rows) > 1 else None,
                            "flip_src": "gex_rolling (old flip_point)"}
        note("gamma history", bool(rows))
    except Exception:  # noqa: BLE001
        note("gamma history", False)
    try:
        # 2026-12-16 (one-read conflict 1): the flip is the HOUSE flip (defs D6 via sd_levels) when it is stored -
        # gex_rolling's old flip_point gave 7,266 on 12/15 vs the house 6,925. Net gamma stays from gamma history.
        from trading_intel.greeks.house_levels import house_levels_at_close

        hf = house_levels_at_close(session, "SPX", day=day)
        if hf and hf.get("flip") is not None and str(hf["ts"])[:10] == str(day):
            inp.setdefault("gamma", {})
            inp["gamma"]["flip"], inp["gamma"]["flip_src"] = _f(hf["flip"]), hf["source"]
    except Exception:  # noqa: BLE001 - no stored house flip: keep the gamma-history flip, labelled
        pass
    try:
        from trading_intel.market.week_map import build_from_db

        w = build_from_db(session, "week") or {}
        lv = w.get("levels") or {}
        days = w.get("days") or []
        last_day = days[-1] if days else {}
        inp["week"] = {"line": (lv.get("line") or {}).get("strike"),
                       "long_above": (lv.get("longs_above") or {}).get("strike"),
                       "long_below": (lv.get("longs_below") or {}).get("strike"),
                       "cone": last_day.get("cone") if last_day.get("cone") and last_day["cone"][0] != last_day["cone"][1] else [],
                       "cone_day": (last_day.get("label") or "").split(" ")[0]}
        note("week map", bool(w.get("found")))
    except Exception:  # noqa: BLE001
        note("week map", False)
    try:
        from trading_intel.mcp import extra_tools as et

        rows = [r for r in (et.get_vix(session, days=45) or {}).get("rows") or []]
        vr = [r for r in rows if r.get("vix") is not None]
        if vr:
            x = vr[-1]
            inp["vix"] = {k: x.get(k) for k in ("vix", "vix9d", "vix3m", "vvix")}
        hy = [(r["date"], _f(r.get("hy_oas"))) for r in rows if _f(r.get("hy_oas")) is not None]
        if hy:
            inp["credit"] = {"now": hy[-1][1], "peak": max(h for _, h in hy[-30:]),
                             "ago5": hy[-6][1] if len(hy) > 5 else None}
        note("VIX / credit", bool(vr))
    except Exception:  # noqa: BLE001
        note("VIX / credit", False)
    try:
        from trading_intel.mcp import extra_tools as et

        rows = (et.get_iv_tenor(session, symbols=["SPX"], tenor_dte=30, days=90) or {}).get("rows") or []
        rr = [_f(r.get("rr_25d")) for r in rows if _f(r.get("rr_25d")) is not None]
        if rr:
            rr = [x * 100 for x in rr]
            s = sorted(rr[-60:])
            inp["skew"] = {"now": rr[-1], "prev": rr[-2] if len(rr) > 1 else None,
                           "median": s[len(s) // 2], "peak": max(rr[-30:])}
        note("SPX skew", bool(rr))
    except Exception:  # noqa: BLE001
        note("SPX skew", False)
    try:
        from trading_intel.mcp import vol_tools as vt

        c = vt.get_implied_correlation(session, days=30) or {}
        ser = [_f(r.get("cor1m")) for r in c.get("series") or [] if _f(r.get("cor1m")) is not None]
        inp["corr"] = {"cor1m": c.get("cor1m"), "pct": c.get("cor1m_pctile"), "peak": max(ser) if ser else None}
        note("implied correlation", c.get("cor1m") is not None)
    except Exception:  # noqa: BLE001
        note("implied correlation", False)
    try:
        from trading_intel.api.breadth import build_breadth

        b = build_breadth(session) or {}
        inp["breadth"] = {k: b.get(k) for k in ("pct_above_200", "mcclellan_sum", "mcclellan_osc")}
        inp["bbl"] = b.get("bull_bear_line")
        note("breadth", bool(b.get("found")))
    except Exception:  # noqa: BLE001
        note("breadth", False)
    try:
        from trading_intel.mcp.equity_tools import equity_gate

        g = equity_gate(session, 15) or {}
        if g.get("found"):
            rec = g.get("recent") or []
            streak = 0
            for x in rec:
                if x.get("color") != g.get("color"):
                    break
                streak += 1
            inp["equity"] = {"color": g.get("color"), "score": g.get("score"), "votes": g.get("votes") or [],
                             "recent": rec, "streak": streak, **{k: (g.get("numbers") or {}).get(k) for k in
                                                                 ("median_drawdown", "pct_down_10", "nhnl_10d")}}
        note("equity gate", bool(g.get("found")))
    except Exception:  # noqa: BLE001
        note("equity gate", False)
    try:
        from trading_intel.mcp import extra_tools as et

        q = (et.get_squeezemetrics(session, days=3) or {}).get("latest") or {}
        inp["sqz"] = {"gex_pct": q.get("gex_pctile")}
        note("SqueezeMetrics", q.get("gex_pctile") is not None)
    except Exception:  # noqa: BLE001
        note("SqueezeMetrics", False)
    try:
        inp["events"] = json.loads(EVENTS_JSON.read_text(encoding="utf-8")).get("events") or []
        note("event calendar", True)
    except (OSError, ValueError):
        note("event calendar", False)
    try:
        from trading_intel.memory.models_equity import EquityBar

        last = session.execute(select(func.max(EquityBar.date)).where(EquityBar.market_cap.isnot(None))).scalar()
        big = [s for (s,) in session.execute(
            select(EquityBar.symbol).where(EquityBar.date == last, EquityBar.market_cap.isnot(None))
            .order_by(EquityBar.market_cap.desc()).limit(BIG_NAMES)).all()] if last else []
        ev = (em.get_earnings_calendar(session, None, days=15) or {}).get("events") or []
        out: dict[str, list[str]] = {}
        for e in ev:
            if e.get("symbol") in big:
                out.setdefault(str(e["date"])[:10], [])
                if e["symbol"] not in out[str(e["date"])[:10]]:
                    out[str(e["date"])[:10]].append(e["symbol"])
        inp["earnings"] = out
        note("big-name earnings", bool(big))
    except Exception:  # noqa: BLE001
        note("big-name earnings", False)
    try:
        from trading_intel.market import heal_data

        inp["heal"] = heal_data.collect(session, today)
        note("repair checklist", bool(inp["heal"].get("idx")))
    except Exception:  # noqa: BLE001
        note("repair checklist", False)
    try:
        inp["thrust"] = thrust_read(session, today)
    except Exception:  # noqa: BLE001 - the page still builds without the breadth line
        pass
    try:
        from trading_intel.market import regime_strip

        inp["regime"] = regime_strip.collect(session, today)
        note("regime score", inp["regime"].get("day") is not None)
    except Exception:  # noqa: BLE001
        note("regime score", False)
    try:
        from trading_intel.market import swing_gate_data

        inp["swing_gate"] = swing_gate_data.collect(session, today)
        note("swing go/no-go (FRED + S&P)", bool(inp["swing_gate"].get("series")))
    except Exception:  # noqa: BLE001
        note("swing go/no-go (FRED + S&P)", False)
    return inp
