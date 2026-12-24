"""One-page market read (2026-12-16, Mithil: "connecting all pieces of info to give a simple read", "need to read on
phone n live cockpit").

Five reads we already had, each answering its own question, put on ONE page under ONE bottom line:
  1 Dealers + vanna      house gamma flip (defs D6 via sd_levels), walls, hedge split vol bucket -> ES per vol point
  2 Vol internals        same-strike reaction vs our own fitted beta (vol/surface_reaction), wings, IV vs RV,
                         implied correlation, the "no put bid" streak (spot_vol regime)
  3 Safe to trade?       market / 0DTE / swing verdicts (market/trade_safety)
  4 Risk story           is it there / why / where / what drives it / what ends it - built here from 1-3
  5 Next-day call        size + trend-day odds (signals NEXT_DAY_CALL) and the auction read (auction_read.json)
plus one level ladder in SPX points, the rules the live page checks every minute, and the places our own pages
still disagree. Rule 4 (Mithil 08/10 market-synthesis design): describe how the pieces INTERACT, never average them
into one number; it is a read on risk and range, not a price call (vol signals tested as risk, not direction -
claude/vix-beta-reaction-test-20261210.md).

Pure functions: ``assemble(inputs)`` takes plain dicts (built by scheduler/jobs/one_read.py) and returns the page
data. No DB, no clock, no vendor.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

VERSION = "v1-2026-12-16"
RED, AMBER, GREEN, GREY = "r", "a", "g", "n"


def _f(x: Any) -> float | None:  # noqa: ANN401
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _p(x: Any, nd: int = 0) -> str:  # noqa: ANN401
    v = _f(x)
    if v is None:
        return "–"
    return f"{v:,.{nd}f}"


def _sg(x: Any, nd: int = 1) -> str:  # noqa: ANN401
    v = _f(x)
    return "–" if v is None else f"{v:+.{nd}f}"


# ── the pieces ──────────────────────────────────────────────────────────────────────────────────────────
def dealers(inp: Mapping) -> dict[str, Any]:
    h = inp.get("house") or {}
    spot = _f(inp.get("spot"))
    flip = _f(h.get("flip"))
    short = spot is not None and flip is not None and spot < flip
    au = ((inp.get("auction") or {}).get("ES") or {}).get("levels") or {}
    hs = inp.get("hedge") or {}
    # 2026-12-19: vanna = the naive book sized to VolSignals (VolSignals is the truth for now); the old
    # vol-bucket / same-strike-change ratio used the signed book (<10% of OI, wrong sign vs VS 6 of 6) - dropped.
    per_pt = _f(hs.get("vanna_vs_es_per_pt"))
    vb = _f(hs.get("vol_vs"))
    skipped = hs.get("skipped") or []
    rows = [["Gamma flip (house)", (_p(flip) + ("" if spot is None else " · spot under it" if short else " · spot over it")) if flip else "–"],
            ["Net gamma (auction book)", f"{_sg(au.get('net_bn'), 1)} $bn per 1%" if au.get("net_bn") is not None else "–"],
            ["Walls", f"{_p(au.get('call_wall'))} call · {_p(au.get('put_wall'))} put" if au.get("call_wall") else "–"],
            ["Vanna (sized to VolSignals)", (f"vol −1 pt → dealers {'buy' if per_pt < 0 else 'sell'} ~{abs(per_pt):,.0f} ES"
                                             if per_pt is not None else "–")],
            ["Last vol bucket", (f"{_sg(vb, 0)} ES ({str(hs.get('from', '?'))[5:]}→{str(hs.get('to', '?'))[5:]})"
                                 + (" · book missing " + ", ".join(x[5:] for x in skipped) if skipped else ""))
             if vb is not None else "–"]]
    return {"id": "dealers", "n": 1, "title": "Dealers + vanna", "src": "house flip · auction levels · hedge split",
            "verdict": "Price n/a" if spot is None else
                       ("Moves run - dealers amplify" if short else "Moves damped - dealers absorb") if flip else "Flip n/a",
            "c": (RED if short else GREEN) if flip and spot is not None else GREY, "rows": rows,
            "short": short if flip and spot is not None else None,
            "flip": flip, "es_per_vol_pt": per_pt}


def vol_internals(inp: Mapping) -> dict[str, Any]:
    r = inp.get("reaction") or {}
    rv = inp.get("rv_iv") or {}
    sk = inp.get("skew") or {}
    reg = inp.get("regime") or {}
    w = r.get("wings") or {}
    ratio = _f(r.get("ratio"))
    ivrv = _f(rv.get("iv_rv_ratio"))
    cor, cpct = _f(sk.get("cor1m")), _f(sk.get("cor1m_pctile_252d"))
    streak = nobid_streak(reg.get("history") or [])
    put_bid = r.get("wing") == "put wing bid" or (ratio is not None and ratio > 1.3)
    weak = (ratio is not None and ratio < 0.85) or r.get("wing") == "put wing offered"
    if put_bid:
        verdict, c = "Hedges being bought", RED
    elif weak:
        verdict, c = "No panic hedging", AMBER
    else:
        verdict, c = "Vol reacting normally", GREY
    rows = [["Same-strike vol vs expected", f"{_sg(r.get('actual'), 1)} vs {_sg(r.get('expected'), 1)}"
             + (f" ({ratio:.0%})" if ratio is not None else "")],
            ["Downside wing (10Δ put strike)", f"{_sg(w.get('put10'), 1)} · {r.get('wing') or '–'}"],
            ["Upside wing (25Δ call strike)", f"{_sg(w.get('call25'), 1)}" + (" · bid" if r.get("call_wing_bid") else "")],
            ["Options vs real moves (IV/RV)", f"{_p(ivrv, 2)} · " + ("cheap" if ivrv is not None and ivrv < 0.9 else
                                                                   "rich" if ivrv is not None and ivrv > 1.2 else "fair")],
            ["Stocks moving as one (COR1M)", f"{_p(cor, 1)} · {_ord(cpct * 100)} pct of the year" if cor is not None and cpct is not None else _p(cor, 1)],
            ["'Down, no put bid' days in a row", str(streak)]]
    return {"id": "vol", "n": 2, "title": "Vol internals", "src": "surface reaction · RV/IV · index skew · regime",
            "verdict": verdict, "c": c, "rows": rows, "put_bid": put_bid, "weak": weak, "ratio": ratio,
            "corr_hi": cpct is not None and cpct >= 0.8, "streak": streak, "word": r.get("word")}


def _ord(x: float) -> str:
    n = int(round(x))
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def nobid_streak(hist: Sequence[Mapping]) -> int:
    n = 0
    for h in reversed(list(hist)):
        if h.get("name") in ("de-grossing", "controlled demolition"):
            n += 1
        else:
            break
    return n


def safety(inp: Mapping) -> dict[str, Any]:
    s = inp.get("safety") or {}
    v = {x.get("k"): x for x in s.get("verdicts") or []}
    m, o, w = v.get("Market") or {}, v.get("SPX 0DTE") or {}, v.get("Week swing (stocks)") or {}
    cnt = s.get("counts") or {}
    heal = s.get("heal") or {}
    sg = s.get("swing_gate") or {}
    cmap = {"r": RED, "a": AMBER, "g": GREEN}
    rows = [["Market", m.get("h") or "–"], ["SPX 0DTE", o.get("h") or "–"],
            ["Week swing", (sg.get("verdict") or "") + (" · " + w.get("h") if w.get("h") else "")],
            ["Repair checklist", f"{heal.get('pass', '–')} of {heal.get('n', '–')} pass"],
            ["Next help", next((c.get("text") for c in s.get("calendar") or [] if c.get("c") == "g"), "–")]]
    return {"id": "safety", "n": 3, "title": "Safe to trade?", "src": "safety page",
            "verdict": f"{m.get('h') or '–'} · {cnt.get('g', 0)} green, {cnt.get('r', 0)} red",
            "c": cmap.get(m.get("c"), GREY), "rows": rows, "odte": o.get("h"), "odte_c": cmap.get(o.get("c"), GREY)}


def next_day(inp: Mapping) -> dict[str, Any]:
    nd = inp.get("next_day") or {}
    es = (inp.get("auction") or {}).get("ES") or {}
    sc = (es.get("scenarios") or {})
    tells = [t.get("name") for t in ((es.get("structure") or {}).get("tells") or []) if t.get("name")]
    size = nd.get("size") or nd.get("size_read")
    rows = [["Size read", f"{size}" + (f" · ~{_p(nd.get('range_pct'), 2)}% range" if nd.get("range_pct") else "") if size else "next-day call not in yet"],
            ["Trend day odds", f"{nd['trend_odds']}%" if nd.get("trend_odds") is not None else "–"],
            ["Direction", nd.get("direction") or "no edge"],
            ["Auction tells", ", ".join(tells[:2]) or "–"],
            ["Auction lean / move", f"{es.get('lean') or (sc.get('move') or '–')}"]]
    return {"id": "next", "n": 5, "title": "Next-day call + auction", "src": "next-day call · auction read",
            "verdict": nd.get("headline") or (es.get("headline") or "–").split(". ")[0].rstrip(".") , "c": AMBER, "rows": rows,
            "size": size, "trend_odds": nd.get("trend_odds"), "direction": nd.get("direction")}


def risk_story(d: Mapping, v: Mapping, s: Mapping, inp: Mapping, lad: Sequence[Mapping]) -> dict[str, Any]:
    mr = inp.get("market_read") or {}
    reg = (mr.get("regime") or {})
    there = s.get("c") == RED or reg.get("state", "").startswith("bear")
    why = []
    if d.get("short"):
        why.append("dealers amplify")
    if v.get("corr_hi"):
        why.append("stocks move as one")
    if reg.get("state"):
        why.append(reg["state"].split(" (")[0])
    below = [x for x in lad if x["side"] == "below"][:2]
    drive = ("selling, not hedging" if v.get("weak") else "hedging demand" if v.get("put_bid") else "two-way")
    ends = ("puts bid, then a vol crush" if v.get("weak") else "vol crush after the hedges")
    if d.get("flip"):
        ends += f" · or SPX back over {_p(d['flip'])}"
    rows = [["Is it there?", "yes" if there else "low"], ["Why?", " + ".join(why[:3]) or "–"],
            ["Where?", " · ".join(f"{_p(x['p'])} {x['short']}" for x in below) or "–"],
            ["What drives it?", drive], ["What ends it?", ends]]
    return {"id": "risk", "n": 4, "title": "Risk story", "src": "1-3 + market read",
            "verdict": "Risk is there" if there else "Risk is low", "c": RED if there else GREEN, "rows": rows}


# ── ladder (SPX points) ─────────────────────────────────────────────────────────────────────────────────
def ladder(inp: Mapping, d: Mapping) -> list[dict]:
    spot = _f(inp.get("spot"))
    es = (inp.get("auction") or {}).get("ES") or {}
    basis = _f(inp.get("basis")) or _f(es.get("basis")) or 0.0
    lv = es.get("levels") or {}
    out: list[dict] = []

    def add(p: Any, short: str, note: str, kind: str) -> None:  # noqa: ANN401
        v = _f(p)
        if v is not None:
            out.append({"p": round(v, 1), "short": short, "note": note, "kind": kind})

    add(d.get("flip"), "gamma flip (house)", "over it = dealers damp moves", "flip")
    add(lv.get("call_wall"), "call wall", "first lid", "wall")
    add(lv.get("put_wall"), "put wall", "last floor", "wall")
    sc = es.get("scenarios") or {}
    if (sc.get("line") or {}).get("lo") is not None:
        add(float(sc["line"]["lo"]) - basis, "the line", "below = counter-auction", "line")
    if sc.get("pivot") is not None:
        add(float(sc["pivot"]) - basis, "pivot", "yesterday's close area", "pivot")
    ep = inp.get("es_prior") or {}
    if ep.get("vwap") is not None:
        add(float(ep["vwap"]) - basis, "yesterday VWAP", "over it = buyers back", "vwap")
    wk = (es.get("comps") or {}).get("this_week") or {}
    if wk.get("poc") is not None:
        add(float(wk["poc"]) - basis, "week POC", "busiest price this week", "value")
    s = inp.get("safety") or {}
    for x in s.get("ladder") or []:
        if "CTA selling" in (x.get("label") or ""):
            add(x.get("p"), "CTA sells", "trend funds sell under it", "cta")
        if "Bull/Bear" in (x.get("label") or ""):
            add(x.get("p"), "Bull/Bear Line", "Norseman −10% line", "bbl")
    sig = _f(lv.get("sigma"))
    if spot and sig:
        add(spot + sig, "+1σ today", "options' one-day range", "sigma")
        add(spot - sig, "−1σ today", "options' one-day range", "sigma")
    out.sort(key=lambda x: -x["p"])
    merged: list[dict] = []
    for x in out:
        if merged and abs(merged[-1]["p"] - x["p"]) <= 3:
            merged[-1]["short"] += " + " + x["short"]
            continue
        merged.append(dict(x))
    for x in merged:
        x["side"] = "above" if spot is None or x["p"] >= spot else "below"
    if spot and sig:
        merged = [x for x in merged if abs(x["p"] - spot) <= 4.5 * sig]
    return merged


# ── where our own pages still disagree (checked every build) ─────────────────────────────────────────────
def conflicts(inp: Mapping, d: Mapping) -> list[dict]:
    out = [{"what": "Not in yet", "val": x, "why": "left out of this page, not filled with an older day"}
           for x in inp.get("late") or []]
    es = (inp.get("auction") or {}).get("ES") or {}
    lv = es.get("levels") or {}
    flips = (lv.get("flips") or {})
    sig = _f(lv.get("sigma")) or 50.0
    hf = _f(d.get("flip"))
    desk = _f(flips.get("book"))
    if hf is not None and desk is not None and abs(hf - desk) > 0.5 * sig:
        out.append({"what": "Gamma flip: house vs auction desk", "val": f"{_p(hf)} vs {_p(desk)}",
                    "why": "auction page still runs its own flip maths"})
    old = _f(((inp.get("gamma_old") or {}).get("flip")))
    if hf is not None and old is not None and abs(hf - old) > sig:
        out.append({"what": "Old nightly flip (gex_rolling) still stored", "val": f"{_p(old)} vs house {_p(hf)}",
                    "why": "pages now read the house flip; the old column is kept for history"})
    return out


# ── the bottom line ─────────────────────────────────────────────────────────────────────────────────────
def bottom(d: Mapping, v: Mapping, s: Mapping, n: Mapping, inp: Mapping, lad: Sequence[Mapping]) -> dict[str, Any]:
    if inp.get("price_why") or d.get("short") is None:     # 2026-12-23: no close or no flip of that day = no headline
        why = inp.get("price_why") or "no gamma flip for this close"
        return {"state": "nodata", "title": "Data not ready: no read.", "c": GREY,
                "text": f"{why[:1].upper() + why[1:]}. No headline is given until it is in; an older one is never shown in its place."}
    r = inp.get("reaction") or {}
    mv = _f(r.get("move_pct")) or 0.0
    short, corr_hi = bool(d.get("short")), bool(v.get("corr_hi"))
    down = mv <= -0.5 or v.get("streak", 0) >= 2
    up = mv >= 0.5
    vw = next((x for x in lad if x["kind"] == "vwap"), None)
    line = next((x for x in lad if x["kind"] == "line"), None)
    if short and v.get("put_bid") and corr_hi and down:
        state, title, c = "panic", "Panic risk: hedges are being bought.", RED
        body = "Dealers make moves bigger, stocks move as one and the downside is being paid for."
    elif down and v.get("weak") and (short or corr_hi):
        state, title, c = "bleed", "Slow bleed, not panic.", RED if short and corr_hi else AMBER
        parts = []
        if short:
            parts.append("dealers make moves bigger")
        if corr_hi:
            parts.append("stocks move as one")
        body = (" and ".join(parts)).capitalize() + ", but nobody is paying up for protection."
    elif up and v.get("ratio") is not None and v["ratio"] < 0.85:
        state, title, c = "fearkept", "Bounce, but fear kept.", AMBER
        body = "Price rose but same-strike vol fell less than usual: hedges stay on."
    elif not short and not corr_hi:
        state, title, c = "calm", "Calm: dealers absorb moves.", GREEN
        body = "Spot is over the house flip and stocks are not moving as one."
    else:
        state, title, c = "mixed", "Mixed: respect both sides.", AMBER
        body = "The pieces point different ways; trade smaller."
    lean = ""
    if vw and state in ("bleed", "panic", "mixed"):
        lean = f" Leaning lower while SPX stays under {_p(vw['p'])} (yesterday's VWAP)."
    floor = f" Floor {_p(line['p'])}." if line else ""
    change = []
    if state != "panic":
        change.append("puts get bid (worse)")
    if d.get("flip") and short:
        change.append(f"SPX gets back over {_p(d['flip'])} (better)")
    text = body + lean + floor + (" It changes if " + " or ".join(change) + "." if change else "")
    return {"state": state, "title": title, "text": text, "c": c}


def chips(inp: Mapping, s: Mapping, n: Mapping) -> list[dict]:
    lv = ((inp.get("auction") or {}).get("ES") or {}).get("levels") or {}
    sig, st = _f(lv.get("sigma")), _f((lv.get("atm") or {}).get("straddle"))
    out = []
    if n.get("size"):
        out.append({"k": "Size", "v": f"{n['size']}" + (f" · ±{sig:.0f}" if sig else ""), "c": RED if n["size"] == "Large" else AMBER})
    elif sig:
        out.append({"k": "Range", "v": f"±{sig:.0f} pts (1σ)" + (f" · straddle {st:.0f}" if st else ""), "c": AMBER})
    if n.get("trend_odds") is not None:
        out.append({"k": "Trend-day odds", "v": f"{n['trend_odds']}%", "c": AMBER})
    out.append({"k": "Direction", "v": n.get("direction") or "no edge", "c": GREY})
    if s.get("odte"):
        out.append({"k": "0DTE", "v": s["odte"], "c": s.get("odte_c", GREY)})
    return out


def nasdaq(inp: Mapping) -> dict[str, Any] | None:
    nq = (inp.get("auction") or {}).get("NQ") or {}
    if not nq:
        return None
    sc = nq.get("scenarios") or {}
    line = (sc.get("line") or {}).get("lo")
    return {"headline": nq.get("headline"), "lean": nq.get("lean"), "line": line, "last": nq.get("last"),
            "agree": None}


def assemble(inp: Mapping) -> dict[str, Any]:
    d = dealers(inp)
    v = vol_internals(inp)
    s = safety(inp)
    n = next_day(inp)
    lad = ladder(inp, d)
    rk = risk_story(d, v, s, inp, lad)
    b = bottom(d, v, s, n, inp, lad)
    es = (inp.get("auction") or {}).get("ES") or {}
    lv = es.get("levels") or {}
    line = next((x for x in lad if x["kind"] == "line"), None)
    vw = next((x for x in lad if x["kind"] == "vwap"), None)
    nq = nasdaq(inp)
    if nq and line:
        nq["agree"] = (nq.get("lean") or "") == (es.get("lean") or "")
    return {
        "version": VERSION, "asof": inp.get("asof"), "built": inp.get("built"), "spot": inp.get("spot"),
        "bottom": b, "chips": chips(inp, s, n), "panels": [d, v, s, rk, n], "ladder": lad, "nasdaq": nq,
        "conflicts": conflicts(inp, d),
        "live": {"basis": _f(inp.get("basis")) or _f(es.get("basis")), "line": line["p"] if line else None,
                 "vwap_prior": vw["p"] if vw else None, "flip": d.get("flip"), "sigma": _f(lv.get("sigma")),
                 "close": _f(inp.get("spot"))},
        "note": "A read on risk and range, not a price call. Vol signals were tested as risk, not direction (12/10).",
        "sources": inp.get("sources") or {},
    }
