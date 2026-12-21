"""flow_lean.py - created 2026-12-04. "Which way do the rule-following funds lean?" + the 63-session flow calendar.

Mithil 12/04 ("Build all", after the Options Insight / Cem Karsan video and our CTA / vol-control / realized-vol
roll-off playbook, memory areas/spx-daily-flow-playbook.md): one pre-open read that stacks the players who trade on
rules, not on price, and a calendar of WHEN they trade.

Five layers, each -> state g (helps) / a (caution) / r (hurts) / n (nothing either way), a one-line plain read:
  1 Vol-control funds   target-vol book (flows/vol_control_read): exposure now and the buying if days stay calm
                        (0.5% moves) over the next 21 sessions; "back-loaded" when the biggest step waits for a
                        3%+ day to leave the 1-month window.                       +1 when meaningful buying is due.
  2 CTA trend funds     flows/cta flip levels + the $ for a +-2% close. +1 when the nearest flip sits above within
                        2.5% and a +2% day buys at least 1.5x what a -2% day sells; -1 for the mirror.
  3 Dealer hedges       the biggest customer-long put line within 45 days (positions/lines.big_lines): price ABOVE
                        it = dealers buy back hedges as it decays (support, +1), BELOW = dealers short gamma there,
                        drops speed up (-1). Shown with the next monthly OPEX and its trading-time-weighted sessions.
  4 Calm gate           VIX - realized vol (21d). <= -9 pts = calm priced before it came (r, -1), -5..-9 amber;
                        >= +5 = fear priced above real moves (g, no score: it is a gate, not a direction).
  5 Front stress        VIX9D / VIX. >= 1.05 = short-dated fear bid (r, -1); 1.00-1.05 amber.
Headline: score >= 2 lean up, <= -2 lean down, else no clear lean; it always carries the gate "while daily ranges stay
under 1% and VIX9D stays under VIX" (the intraday switches on the cockpit watch exactly that).

Trading-time weights (Cem: Thanksgiving to mid-January holds ~30% less volume-weighted time; dealer decay and
vol-control buying land in fewer real trading hours): measured, not assumed - SPY volume / its prior 20-session
median, grouped by calendar slot: "half" (day after Thanksgiving, Dec 24, Jul 3 before a weekday 4th),
"yearend" (Dec 22 - Jan 3), "normal" = 1. Defaults 0.45 / 0.75 until 5 samples exist.

Calendar (63 sessions = the 3-month window): cumulative calm-path vol-control buying, the day each 3%+ move leaves
the 1-month and 3-month windows, monthly / quarterly OPEX, VIX expiration, month-end and quarter-end (JPM JHEQX
collar roll), and the half / year-end sessions with their weight.

Pure functions + one DB collector (collect). Descriptor only (rule 4): $ are on assumed fund sizes - read the
direction and the dates, not the amount.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from trading_intel.expiry_clock import monthly_opex, vix_expiry_for
from trading_intel.timeutils import eastern_today, is_trading_session

HORIZON = 63
WEIGHT_DEFAULT = {"normal": 1.0, "half": 0.45, "yearend": 0.75}
WEIGHT_CLAMP = (0.25, 1.0)
MIN_SAMPLES = 5
CTA_NEAR_PCT = 2.5
CTA_TILT = 1.5
LINE_DAYS = 45
GAP_RED, GAP_AMBER, GAP_GREEN = -9.0, -5.0, 5.0
R9D_RED, R9D_AMBER = 1.05, 1.00
MEANINGFUL = 0.02   # share of assumed vol-control AUM that counts as real buying (same as vol_control_read)
RANGE_GATE_PCT = 1.0


# ---------------------------------------------------------------- calendar maths
def thanksgiving(y: int) -> date:
    d = date(y, 11, 1)
    while d.weekday() != 3:
        d += timedelta(days=1)
    return d + timedelta(days=21)


def slot_of(d: date) -> str:
    if d == thanksgiving(d.year) + timedelta(days=1) or (d.month == 12 and d.day == 24):
        return "half"
    if d.month == 7 and d.day == 3 and date(d.year, 7, 4).weekday() in (1, 2, 3, 4):
        return "half"
    if (d.month == 12 and d.day >= 22) or (d.month == 1 and d.day <= 3):
        return "yearend"
    return "normal"


def weights_from_history(dates: Sequence[date], vols: Sequence[float | None]) -> dict[str, Any]:
    """SPY volume vs its prior 20-session median, median per slot -> {"normal": 1, "half": x, "yearend": y, "n": {}}."""
    ratios: dict[str, list[float]] = {"half": [], "yearend": []}
    v = [float(x) if x else 0.0 for x in vols]
    for i in range(20, len(v)):
        sl = slot_of(dates[i])
        if sl == "normal" or v[i] <= 0:
            continue
        base = [x for x in v[i - 20:i] if x > 0]
        if len(base) >= 10:
            ratios[sl].append(v[i] / statistics.median(base))
    out: dict[str, Any] = {"normal": 1.0, "n": {k: len(x) for k, x in ratios.items()}}
    for k, xs in ratios.items():
        out[k] = (round(min(max(statistics.median(xs), WEIGHT_CLAMP[0]), WEIGHT_CLAMP[1]), 3)
                  if len(xs) >= MIN_SAMPLES else WEIGHT_DEFAULT[k])
    return out


def sessions_after(d: date, n: int) -> list[date]:
    out = []
    while len(out) < n:
        d += timedelta(days=1)
        if is_trading_session(d):
            out.append(d)
    return out


def effective(asof: date, until: date, weights: dict[str, Any]) -> tuple[int, float]:
    """(sessions, trading-time-weighted sessions) after asof up to and including until."""
    n, w, d = 0, 0.0, asof
    while d < until:
        d += timedelta(days=1)
        if is_trading_session(d):
            n += 1
            w += float(weights.get(slot_of(d), 1.0))
    return n, round(w, 1)


def _last_session_of_month(y: int, m: int) -> date:
    d = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
    while not is_trading_session(d):
        d -= timedelta(days=1)
    return d


def events(start: date, end: date) -> dict[str, list[tuple[str, str]]]:
    """{iso date: [(kind, label)]} for start < d <= end. kinds: qopex, opex, vix, qend, mend."""
    out: dict[str, list[tuple[str, str]]] = {}
    y, m = start.year, start.month
    while date(y, m, 1) <= end:
        q = m in (3, 6, 9, 12)
        for kind, d, lab in (("qopex" if q else "opex", monthly_opex(y, m), "quarterly OPEX" if q else "monthly OPEX"),
                             ("vix", vix_expiry_for(y, m), "VIX expiry"),
                             ("qend" if q else "mend", _last_session_of_month(y, m),
                              "quarter-end · JPM collar roll" if q else "month-end")):
            if start < d <= end:
                out.setdefault(d.isoformat(), []).append((kind, lab))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def support_window_end(asof: date) -> date:
    """End of the expiry-decay support window: the next monthly OPEX; from Thanksgiving to year-end it runs through the
    January OPEX (Cem: the Dec / Jan / quarterly open interest decays out together, Thanksgiving to mid-January)."""
    if asof >= thanksgiving(asof.year) and asof.month in (11, 12):
        return monthly_opex(asof.year + 1, 1)
    d = monthly_opex(asof.year, asof.month)
    if d <= asof:
        d = monthly_opex(asof.year + (asof.month == 12), 1 if asof.month == 12 else asof.month + 1)
    return d


# ---------------------------------------------------------------- the read
def _md(d: str | date | None) -> str:
    s = d.isoformat() if isinstance(d, date) else (d or "")
    return f"{int(s[5:7])}/{int(s[8:10])}" if len(s) >= 10 else s


def _bn(v: float | None) -> str:
    return "–" if v is None else f"{'−' if v < 0 else '+'}${abs(v) / 1e9:.0f}bn"


def _layer(key: str, name: str, state: str, score: float, value: str, line: str, short: str = "") -> dict[str, Any]:
    """short = the few-word verdict shown in bold; value = the numbers; line = the plain explanation."""
    return {"key": key, "name": name, "state": state, "score": score, "value": value, "line": line,
            "short": short or {"g": "helps", "r": "hurts", "a": "caution", "n": "no push"}.get(state, "")}


def vc_layer(vc: dict[str, Any], path: list[dict], aum: float) -> dict[str, Any]:
    exp = vc.get("exposure_now")
    p21 = path[:21]
    if not p21 or exp is None:
        return _layer("vc", "Vol-control funds", "n", 0, "–", "no read")
    end = p21[-1]["flow_usd"]
    steps = [(p21[i]["flow_usd"] - (p21[i - 1]["flow_usd"] if i else 0.0), p21[i]["date"]) for i in range(len(p21))]
    big, big_d = max(steps)
    outs = [b for b in vc.get("big_days") or [] if b.get("leaves_1m") and b["leaves_1m"] == big_d]
    value = f"{100 * exp:.0f}% invested · if calm {_bn(end)} by {_md(p21[-1]['date'])}"
    if end <= MEANINGFUL * aum:
        return _layer("vc", "Vol-control funds", "n", 0, value, "little buying due even if days stay calm",
                      "little buying due")
    if outs and big >= 0.3 * end:
        o = outs[0]
        line = (f"buying if days stay small, back-loaded: biggest step {_md(big_d)} when the "
                f"{_md(o['date'])} {o['move_pct']:+.1f}% day drops out of the 1-month window")
        short = f"buy if calm · biggest step {_md(big_d)}"
    else:
        line, short = "buying if days stay small, spread over the month", "buy if calm"
    return _layer("vc", "Vol-control funds", "g", 1, value, line, short)


def cta_layer(cta: dict[str, Any], spot: float, k: float) -> dict[str, Any]:
    flips = [(float(f["flip"]) * k, f["window"], f.get("now")) for f in cta.get("flips") or [] if f.get("flip")]
    mv = {float(m["move_pct"]): float(m["flow_usd"]) for m in cta.get("key_moves") or []}
    up, dn = mv.get(2.0), mv.get(-2.0)
    if not flips or up is None or dn is None or not spot:
        return _layer("cta", "CTA trend funds", "n", 0, "–", "no read")
    above = sorted((f for f in flips if f[0] > spot), key=lambda f: f[0])
    below = sorted((f for f in flips if f[0] <= spot), key=lambda f: -f[0])
    na, nb = (above[0] if above else None), (below[0] if below else None)
    da = (na[0] / spot - 1) * 100 if na else None
    db = (1 - nb[0] / spot) * 100 if nb else None
    value = (f"+2% day {_bn(up)} · −2% day {_bn(dn)}" + (f" · flip {na[0]:,.0f} (+{da:.1f}%)" if na else "")
             + (f" · flip {nb[0]:,.0f} (−{db:.1f}%)" if nb else ""))
    if da is not None and da <= CTA_NEAR_PCT and up >= CTA_TILT * abs(dn):
        return _layer("cta", "CTA trend funds", "g", 1, value,
                      f"a close above {na[0]:,.0f} adds trend buying - rallies get chased more than drops get sold",
                      f"chase above {na[0]:,.0f}")
    if db is not None and db <= CTA_NEAR_PCT and abs(dn) >= CTA_TILT * up:
        return _layer("cta", "CTA trend funds", "r", -1, value,
                      f"a close below {nb[0]:,.0f} adds trend selling - drops get pushed more than rallies get bought",
                      f"sell below {nb[0]:,.0f}")
    return _layer("cta", "CTA trend funds", "n", 0, value, "no flip close enough to matter either way", "no flip near")


def dealer_layer(lines: Sequence[dict], spot: float, asof: date, weights: dict[str, Any]) -> dict[str, Any]:
    end = support_window_end(asof)
    nxt = monthly_opex(asof.year, asof.month)
    if nxt <= asof:
        nxt = monthly_opex(asof.year + (asof.month == 12), 1 if asof.month == 12 else asof.month + 1)
    n, w = effective(asof, nxt, weights)
    tail = f"next monthly OPEX {_md(nxt)}: {n} sessions" + (f" ({w:g} in real trading time)" if abs(w - n) >= 0.5 else "")
    puts = [x for x in lines if x.get("cp") == "P" and (x.get("cust") or 0) > 0
            and 0 <= (date.fromisoformat(str(x["expiry"])[:10]) - asof).days <= LINE_DAYS]
    if not puts or not spot:
        return _layer("dealer", "Dealer hedges", "n", 0, tail, "no big customer-long put line inside 45 days",
                      "no big put line")
    x = puts[0]
    kk = float(x["strike"])
    who = f" ({x['player']})" if x.get("player") and not str(x["player"]).startswith("auto-") else ""
    value = f"{kk:,.0f} put line{who} · expires {_md(x['expiry'])} · {tail}"
    if spot > kk:
        return _layer("dealer", "Dealer hedges", "g", 1, value,
                      f"price above the {kk:,.0f} put line: as it decays dealers buy back hedges - support until "
                      f"{_md(min(end, date.fromisoformat(str(x['expiry'])[:10])))}",
                      f"support above {kk:,.0f} to {_md(min(end, date.fromisoformat(str(x['expiry'])[:10])))}")
    return _layer("dealer", "Dealer hedges", "r", -1, value,
                  f"price below the {kk:,.0f} put line: dealers are short gamma there and sell into drops",
                  f"below {kk:,.0f}: drops speed up")


def calm_layer(vix: float | None, rv21: float | None) -> dict[str, Any]:
    if vix is None or rv21 is None:
        return _layer("calm", "Calm gate (VIX vs real moves)", "n", 0, "–", "no read")
    gap = vix - rv21
    value = f"VIX {vix:.1f} vs realized {rv21:.1f} = {gap:+.1f} pts"
    if gap <= GAP_RED:
        return _layer("calm", "Calm gate (VIX vs real moves)", "r", -1, value,
                      "calm priced before it came - the next week is usually not quiet; hedges are cheap",
                      "calm priced early · hedges cheap")
    if gap <= GAP_AMBER:
        return _layer("calm", "Calm gate (VIX vs real moves)", "a", 0, value,
                      "options priced below real moves - buying protection is cheap, selling it pays little",
                      "options cheap vs real moves")
    if gap >= GAP_GREEN:
        return _layer("calm", "Calm gate (VIX vs real moves)", "g", 0, value,
                      "fear priced above real moves - selling premium is paid well", "fear overpriced")
    return _layer("calm", "Calm gate (VIX vs real moves)", "n", 0, value, "normal gap", "normal")


def front_layer(vix: float | None, vix9d: float | None) -> dict[str, Any]:
    if not vix or not vix9d:
        return _layer("front", "Front stress (VIX9D ÷ VIX)", "n", 0, "–", "no read")
    r = vix9d / vix
    value = f"{vix9d:.1f} ÷ {vix:.1f} = {r:.2f}"
    if r >= R9D_RED:
        return _layer("front", "Front stress (VIX9D ÷ VIX)", "r", -1, value,
                      "next-week fear above the month - stress is near, dips can keep going", "fear bid now")
    if r >= R9D_AMBER:
        return _layer("front", "Front stress (VIX9D ÷ VIX)", "a", 0, value,
                      "short-dated fear bid - watch it; above 1.05 stops buying dips", "front end bid · watch")
    return _layer("front", "Front stress (VIX9D ÷ VIX)", "g", 0, value, "front end calm", "front end calm")


def calendar(asof: date, path: list[dict], big_days: Sequence[dict], weights: dict[str, Any],
             n: int = HORIZON) -> list[dict]:
    days = sessions_after(asof, n)
    ev = events(asof, days[-1]) if days else {}
    by = {p["date"]: p["flow_usd"] for p in path}
    out, prev = [], 0.0
    for d in days:
        k = d.isoformat()
        cum = by.get(k)
        tags = list(ev.get(k, []))
        for b in big_days:
            if b.get("leaves_1m") == k:
                tags.append(("out1m", f"{_md(b['date'])} {b['move_pct']:+.1f}% leaves 1M"))
            if b.get("leaves_3m") == k:
                tags.append(("out3m", f"{_md(b['date'])} {b['move_pct']:+.1f}% leaves 3M"))
        sl = slot_of(d)
        out.append({"date": k, "cum": cum, "step": None if cum is None else cum - prev, "slot": sl,
                    "w": float(weights.get(sl, 1.0)), "tags": tags})
        prev = cum if cum is not None else prev
    return out


def assemble(asof: date, spot: float, k: float, vc: dict[str, Any], path: list[dict], cta: dict[str, Any],
             lines: Sequence[dict], vix: dict[str, Any], weights: dict[str, Any], aum: float,
             index_used: str = "SPX") -> dict[str, Any]:
    layers = [vc_layer(vc, path, aum), cta_layer(cta, spot, k), dealer_layer(lines, spot, asof, weights),
              calm_layer(vix.get("vix"), vc.get("rv21")), front_layer(vix.get("vix"), vix.get("vix9d"))]
    score = sum(x["score"] for x in layers)
    if score >= 2:
        head, tone = "Rule-following funds lean UP", ("lean up", "g")
    elif score <= -2:
        head, tone = "Rule-following funds lean DOWN", ("lean down", "r")
    else:
        head, tone = "No clear lean from the rule-following funds", ("no lean", "n")
    end = support_window_end(asof)
    gate = f"Holds only while daily ranges stay under {RANGE_GATE_PCT:g}% and VIX9D stays under VIX."
    cta_f = next((x for x in layers if x["key"] == "cta"), {})
    flip_up = next((f for f in sorted((float(f["flip"]) * k for f in cta.get("flips") or [] if f.get("flip")))
                    if f > spot), None)
    if score >= 2:
        day = ("Day trade: favour longs at put-side support; avoid shorting under the trend flip"
               + (f" {flip_up:,.0f}." if flip_up else "."))
    elif score <= -2:
        day = "Day trade: favour shorts at call-side resistance; dips can run - don't catch them early."
    else:
        day = "Day trade: no flow tailwind - trade only clear walls, smaller size."
    calm = next(x for x in layers if x["key"] == "calm")
    swing = f"Swing: the expiry-decay support window runs to {_md(end)} - set expiries inside it, lighten or hedge into it."
    if calm["state"] in ("r", "a"):
        swing += " Options are priced under real moves: buying calls / spreads is cheap, selling puts pays little."
    elif calm["state"] == "g":
        swing += " Fear is priced above real moves: selling puts is paid well."
    cal = calendar(asof, path, vc.get("big_days") or [], weights)
    return {"asof": asof.isoformat(), "spot": round(spot, 2), "index_used": index_used, "scale": round(k, 4),
            "score": score, "headline": head, "tone": tone, "gate": gate, "day": day, "swing": swing,
            "window_end": end.isoformat(), "layers": layers, "calendar": cal,
            "weights": {kk: v for kk, v in weights.items() if kk != "n"}, "weight_n": weights.get("n", {}),
            "cta_line": cta_f.get("line"),
            "caveat": "Descriptor, not a signal: $ on assumed fund sizes - read the direction and the dates."}


# ---------------------------------------------------------------- DB
def index_closes(session: Any) -> tuple[str, float, list[date], list[float]]:  # noqa: ANN401
    """(symbol, SPX per unit, dates, closes): SPX closes, or SPY when the SPX rows lag it. 2026-12-20: split out of
    collect() so the roll-off watch reads the same series."""
    from trading_intel.mcp import em_tools as em

    sd, sc = em._index_series(session, "SPX")
    yd, yc = em._index_series(session, "SPY")
    idx, k, dates, closes = "SPX", 1.0, sd, sc
    if yd and (not sd or yd[-1] > sd[-1]):
        common = sorted(set(sd) & set(yd))
        if common:
            c = common[-1]
            k = sc[sd.index(c)] / yc[yd.index(c)]
        idx, dates, closes = "SPY", yd, yc
    return idx, k, dates, closes


def collect(session: Any, *, today: date | None = None) -> dict[str, Any] | None:  # noqa: ANN401
    """DB -> the lean dict. Uses SPX closes, or SPY x (SPX/SPY) when SPX quotes lag SPY (SPX rows are not refreshed
    every evening). None when there is too little history."""
    from sqlalchemy import select

    from trading_intel.config import get_settings
    from trading_intel.flows import vol_control_read as vcr
    from trading_intel.mcp import em_tools as em
    from trading_intel.memory.models import QuoteDaily, VixData
    from trading_intel.positions import lines as pl

    st = get_settings()
    aum = float(st.VOL_CONTROL_AUM)
    idx, k, dates, closes = index_closes(session)
    if len(closes) < 70:
        return None
    vc = vcr.read(dates, closes, aum_usd=aum) or {}
    path = vcr.calm_path(dates, closes, HORIZON, aum_usd=aum)
    cta = em.get_cta_levels(session, idx)
    bl = pl.big_lines(session, None, symbol="SPX", top=8) or {}
    lines = [{"expiry": x["expiry"], "strike": x["strike"], "cp": x["cp"], "oi": x.get("oi"),
              "cust": x.get("customer_position"), "player": x.get("player")} for x in bl.get("lines") or []]
    row = session.execute(select(VixData.date, VixData.vix, VixData.vix9d).where(VixData.vix.is_not(None))
                          .order_by(VixData.date.desc()).limit(1)).first()
    vix = {"vix": float(row[1]) if row and row[1] else None, "vix9d": float(row[2]) if row and row[2] else None,
           "date": row[0].isoformat() if row else None}
    hv = session.execute(select(QuoteDaily.date, QuoteDaily.volume).where(QuoteDaily.symbol == "SPY")
                         .order_by(QuoteDaily.date.desc()).limit(4000)).all()
    hv = list(reversed(hv))
    weights = weights_from_history([r[0] for r in hv], [r[1] for r in hv])
    asof = dates[-1]
    out = assemble(asof, closes[-1] * k, k, vc, path, cta, lines, vix, weights, aum, idx)
    out["vix_date"] = vix["date"]
    out["lines_date"] = bl.get("date")
    out["built"] = (today or eastern_today()).isoformat()
    return out


# ---------------------------------------------------------------- the calendar strip (inline SVG, no script)
def strip_svg(cal: Sequence[dict], pal: dict[str, str], w: int = 360, h: int = 190, cls: str = "",
              font: int = 11) -> str:
    """Bars = calm-path vol-control buying (cumulative $bn); shaded columns = half / year-end sessions (darker =
    less trading time); dashed lines = a 3%+ day leaving the 1-month (solid colour) / 3-month window; marks under
    the axis: OPEX (diamond, big = quarterly), V = VIX expiry, Q = quarter-end collar roll. pal keys: ink mut rule
    buy buy2 out1 out3 opex hol."""
    if not cal:
        return ""
    vals = [c["cum"] for c in cal if c.get("cum") is not None]
    hi = max([1.0] + [v / 1e9 for v in vals]) * 1.15
    lo = min([0.0] + [v / 1e9 for v in vals])
    # roll-off marks: neighbours (<= 3 sessions apart, same window) share one label; labels go on up to 3 rows
    groups: list[list] = []                                   # [kind, first i, last i, [labels]]
    for i, c in enumerate(cal):
        for kind, lab in c["tags"]:
            if kind not in ("out1m", "out3m"):
                continue
            short_lab = lab.rsplit(" leaves", 1)[0]
            g = next((g for g in groups if g[0] == kind and i - g[2] <= 3), None)
            if g:
                g[2] = i
                g[3].append(short_lab)
            else:
                groups.append([kind, i, i, [short_lab]])
    rows_n = 3 if len(groups) > 2 else max(1, len(groups))
    pl, pr, pt, pb = int(10 + font * 3.4), 6, 8 + (font + 3) * rows_n, 40
    iw, ih = w - pl - pr, h - pt - pb
    n = len(cal)
    cw = iw / n
    X = lambda i: pl + cw * i  # noqa: E731
    Y = lambda v: pt + ih * (hi - v) / (hi - lo)  # noqa: E731
    o = [f'<svg class="{cls}" viewBox="0 0 {w} {h}" role="img" aria-label="Flow calendar: vol-control buying if days '
         f'stay calm, window roll-offs, OPEX, VIX expiry and quarter-end over the next {n} sessions" '
         f'font-size="{font}">']
    for i, c in enumerate(cal):                                   # holiday / year-end shading
        if c.get("w", 1.0) < 0.999:
            op = round(min(0.55, (1 - c["w"]) * 0.9), 2)
            o.append(f'<rect x="{X(i):.1f}" y="{pt}" width="{cw:.1f}" height="{ih}" fill="{pal["hol"]}" '
                     f'fill-opacity="{op}"/>')
    raw = (hi - lo) / 4
    step = next(x for x in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000) if x >= raw)
    t = step
    while t < hi:
        o.append(f'<line x1="{pl}" x2="{w - pr}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" stroke="{pal["rule"]}" '
                 f'stroke-width=".6"/><text x="{pl - 3}" y="{Y(t) + 3.5:.1f}" text-anchor="end" fill="{pal["mut"]}">'
                 f'${t}bn</text>')
        t += step
    steps = [c.get("step") or 0.0 for c in cal]
    top_steps = sorted(range(n), key=lambda i: -steps[i])[:2] if any(s > 0 for s in steps) else []
    for i, c in enumerate(cal):
        v = c.get("cum")
        if v is None:
            continue
        y0, y1 = Y(max(0.0, v / 1e9)), Y(min(0.0, v / 1e9))
        col = pal["buy"] if i in top_steps else pal["buy2"]
        o.append(f'<rect x="{X(i) + cw * .12:.1f}" y="{y0:.1f}" width="{cw * .76:.1f}" height="{max(.8, y1 - y0):.1f}" '
                 f'rx="1" fill="{col}"/>')
    o.append(f'<line x1="{pl}" x2="{w - pr}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{pal["mut"]}" stroke-width=".8"/>')
    ends = [-1e9] * rows_n                                        # right edge used on each label row
    cwid = font * 0.58
    for kind, i0, i1, labs in groups:
        col = pal["out1"] if kind == "out1m" else pal["out3"]
        dash = "" if kind == "out1m" else ' stroke-dasharray="3 2"'
        for i in range(i0, i1 + 1):
            if any(k == kind for k, _ in cal[i]["tags"]):
                x = X(i) + cw / 2
                o.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{pt - 2}" y2="{pt + ih}" stroke="{col}" '
                         f'stroke-width="1.3"{dash}/>')
        txt = " · ".join(labs)
        tw = len(txt) * cwid
        x0 = X(i0) + cw / 2
        left = x0 + 2 if x0 + 2 + tw <= w - pr else max(pl, x0 - 2 - tw)
        r = next((r for r in range(rows_n) if ends[r] + 6 <= left), None)
        if r is None:
            r = min(range(rows_n), key=lambda q: ends[q])
        ends[r] = left + tw
        o.append(f'<text x="{left:.1f}" y="{6 + font + (font + 3) * r}" fill="{col}">{txt}</text>')
    ym = pt + ih + 9                                              # event marks under the axis
    for i, c in enumerate(cal):
        x = X(i) + cw / 2
        for kind, _lab in c["tags"]:
            if kind in ("opex", "qopex"):
                r = 4.5 if kind == "qopex" else 3.2
                o.append(f'<path d="M{x:.1f} {ym - r:.1f}L{x + r:.1f} {ym:.1f}L{x:.1f} {ym + r:.1f}L{x - r:.1f} {ym:.1f}Z" '
                         f'fill="{pal["opex"]}"/>')
            elif kind == "vix":
                o.append(f'<text x="{x:.1f}" y="{ym + 4:.1f}" text-anchor="middle" fill="{pal["out3"]}" '
                         f'font-weight="700">V</text>')
            elif kind == "qend":
                o.append(f'<text x="{x:.1f}" y="{ym + 4:.1f}" text-anchor="middle" fill="{pal["ink"]}" '
                         f'font-weight="700">Q</text>')
    first_of_month = [i for i, c in enumerate(cal) if i == 0 or c["date"][5:7] != cal[i - 1]["date"][5:7]]
    for i in first_of_month:                                      # date ticks: first session + each new month
        anc = "start" if i == 0 else "middle"
        o.append(f'<text x="{X(i) + (0 if i == 0 else cw / 2):.1f}" y="{h - 4}" text-anchor="{anc}" '
                 f'fill="{pal["mut"]}">{_md(cal[i]["date"])}</text>')
    o.append(f'<text x="{w - pr}" y="{h - 4}" text-anchor="end" fill="{pal["mut"]}">{_md(cal[-1]["date"])}</text>')
    o.append("</svg>")
    return "".join(o)


def legend_text() -> str:
    return ("Bars = buying by vol-control funds if days stay calm (darkest = the biggest steps). Shaded = half days and "
            "year-end days (less trading time). Lines = a 3%+ day leaving the 1-month (solid) / 3-month (dashed) "
            "window (labels = the big day and its move). ◆ OPEX (big = quarterly) · V VIX expiry · Q quarter-end "
            "(JPM collar roll).")
