# ruff: noqa: E501, RUF001
"""price_map - the levels behind the SPX "big bar" card (2026-12-21, Mithil: options bar + chart bar, same height).

One price scale, two bars. OPTIONS: call wall, big put strikes, the day's straddle range, the house gamma flips.
CHART: 20 / 50 / 200-day averages, Fib lines of the last big move, yesterday's high / low / close / busiest price, an
open gap, volume by price (30 cash sessions). Where both sides sit within ~0.16% of each other = an "agree" zone.
Nothing new is stored: every number comes from its owner (sd_levels, oi_chain_eod walls, gex_term, quotes_daily,
bars_15m). SPX cash bars only, never ES minus a basis: the December roll moved that basis by 63 points.
Whether agree zones hold more often than any other price is NOT tested. Descriptor only (rule 4).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any

import structlog

from trading_intel.market.daily_bars import finished_sessions

log = structlog.get_logger(__name__)
TOL = 0.0016            # two levels this close (share of price) belong together
WIDE = 0.0040           # an agree zone is never wider than this
SESSIONS = 30           # volume by price
FIB_DAYS = 100
MAX_SIDE = 8


def item(lo: float, name: str, rank: int, hi: float | None = None) -> dict[str, Any]:
    return {"lo": float(lo), "hi": float(lo if hi is None else hi), "names": [name], "rank": rank}


# ---------------------------------------------------------------- pure
def fib_lines(bars: Sequence[Mapping]) -> dict[str, Any] | None:
    """38 / 50 / 62% lines of the biggest move in the last 100 sessions. High first, then the low after it = a drop
    (lines = how much was won back). When the high is fresh (last 5 sessions) = the rise into it (lines = pullback)."""
    b = list(bars)[-FIB_DAYS:]
    if len(b) < 20:
        return None
    ih = max(range(len(b)), key=lambda i: b[i]["high"])
    if len(b) - 1 - ih >= 5:
        il = min(range(ih, len(b)), key=lambda i: b[i]["low"])
        hi, lo, word = b[ih], b[il], "back"
    else:
        il = min(range(ih + 1), key=lambda i: b[i]["low"])
        hi, lo, word = b[ih], b[il], "pullback"
    h, low = float(hi["high"]), float(lo["low"])
    if h - low < 0.03 * h:
        return None
    px = (lambda f: low + f * (h - low)) if word == "back" else (lambda f: h - f * (h - low))
    a, z = (hi, lo) if word == "back" else (lo, hi)
    return {"lines": [(px(f), f"Fib {n}%") for f, n in ((.382, 38), (.5, 50), (.618, 62))],
            "from": a["day"], "to": z["day"], "drop": word == "back", "hi": h, "lo": low}


def averages(bars: Sequence[Mapping]) -> list[tuple[float, int]]:
    c = [float(b["close"]) for b in bars]
    return [(sum(c[-n:]) / n, n) for n in (20, 50, 200) if len(c) >= n]


def merge(items: Sequence[Mapping], tol: float) -> list[dict[str, Any]]:
    """Levels of ONE side within ``tol`` points share a line; best rank first in the name. Low to high."""
    out: list[dict[str, Any]] = []
    for x in sorted(items, key=lambda q: q["lo"]):
        if out and x["hi"] - out[-1]["lo"] <= tol:
            o = out[-1]
            o["hi"] = max(o["hi"], x["hi"])
            o["parts"].append(x)
            o["rank"] = min(o["rank"], x["rank"])
        else:
            out.append({"lo": x["lo"], "hi": x["hi"], "rank": x["rank"], "parts": [x]})
    for o in out:
        o["names"] = list(dict.fromkeys(n for p in sorted(o.pop("parts"), key=lambda q: q["rank"]) for n in p["names"]))
    return out


def agree(options: Sequence[Mapping], chart: Sequence[Mapping], spot: float, tol: float = TOL,
          wide: float = WIDE) -> list[dict[str, float]]:
    """Zones where an options level and a chart level sit together: chains of levels with gaps up to ``tol``, split
    at the widest gap when a chain runs past ``wide`` (both = share of price). High to low."""
    pts = sorted([(x["lo"], x["hi"], s) for s, side in (("o", options), ("c", chart)) for x in side])

    def split(p: list) -> list[list]:
        if len(p) < 2 or max(q[1] for q in p) - p[0][0] <= wide * spot:
            return [p]
        i = max(range(1, len(p)), key=lambda j: p[j][0] - p[j - 1][1])
        return split(p[:i]) + split(p[i:])

    runs: list[list] = []
    for p in pts:
        if runs and p[0] - max(q[1] for q in runs[-1]) <= tol * spot:
            runs[-1].append(p)
        else:
            runs.append([p])
    good = [r for run in runs for r in split(run) if {q[2] for q in r} == {"o", "c"}]
    return [{"lo": r[0][0], "hi": max(q[1] for q in r)} for r in reversed(good)]


def build(d: Mapping) -> dict[str, Any]:
    """The card's numbers from raw inputs: spot, straddle, rails, flips {book: price}, call_wall, puts [strikes], bars
    (daily, oldest first, finished sessions only), prior {high, low, close, poc, val, vah, day}, regime."""
    s = float(d["spot"])
    rails = d.get("rails") or [s - d["straddle"], s + d["straddle"]]
    reach = min(max(3.5 * (rails[1] - rails[0]) / 2, 0.012 * s), 0.025 * s)
    fl = {k: v for k, v in (d.get("flips") or {}).items() if v}
    opt = [item(rails[1], "Top of day range", 2), item(rails[0], "Range low", 2)]
    if d.get("call_wall"):
        opt.append(item(d["call_wall"], "Call wall", 1))
    opt += [item(x, "Big puts", 4) for x in [q for q in d.get("puts") or [] if s - reach <= q < s][:2]]
    opt += [item(fl[b], n, r) for b, n, r in (("all", "Main flip", 0), ("0dte", "Today’s flip", 1), ("week", "Week flip", 3)) if b in fl]
    bars, pr = d.get("bars") or [], d.get("prior") or {}
    day = pr.get("day")
    dn = f"{day:%a}" if day else "Last"
    ch = [item(v, f"{n}-day avg", 0 if n == 200 else 1) for v, n in averages(bars)]
    ch += [item(pr[k], f"{dn} {w}", r) for k, w, r in (("low", "low", 2), ("high", "high", 2), ("poc", "busiest price", 3)) if pr.get(k)]
    if pr.get("close") and abs(pr["close"] - s) > 0.0008 * s:
        ch.append(item(pr["close"], f"{dn} close", 4))
    if len(bars) > 1 and pr.get("low"):
        old = bars[-2]
        if pr["low"] > old["close"] + 0.001 * s or pr["high"] < old["close"] - 0.001 * s:
            ch.append(item(old["close"], f"{old['day']:%a} close (gap)", 3))
    fib = fib_lines(bars)
    ch += [item(v, n, 3) for v, n in (fib or {}).get("lines") or []]

    def pick(side: list) -> list:
        m = merge([x for x in side if abs(x["lo"] - s) <= reach], 0.0012 * s)
        return sorted(sorted(m, key=lambda x: (x["rank"], abs(x["lo"] - s)))[:MAX_SIDE], key=lambda x: -x["lo"])

    opt, ch = pick(opt), pick(ch)
    ends = [s, *rails, *(v for x in (*opt, *ch) for v in (x["lo"], x["hi"]))]
    pad = 0.03 * (max(ends) - min(ends))
    zs = agree(opt, ch, s)
    sw = sorted(fl[b] for b in ("all", "0dte") if b in fl)
    above = sum(s > v for v in fl.values())
    reg = d.get("regime")
    st = "mixed"
    if fl and above == len(fl) and reg != "neg":
        st = "calm"
    elif fl and above == 0 and reg != "pos":
        st = "hot"
    return {"spot": s, "straddle": float(d["straddle"]), "rails": [float(x) for x in rails], "options": opt, "chart": ch,
            "zones": zs, "floor": next((z for z in zs if z["hi"] < s), None),
            "ceiling": next((z for z in reversed(zs) if z["lo"] > s), None),
            "inside": next((z for z in zs if z["lo"] <= s <= z["hi"]), None),
            "lo": min(ends) - pad, "hi": max(ends) + pad, "switch": [sw[0], sw[-1]] if sw else None,
            "state": st, "flips_above": above, "flips_n": len(fl), "value": [pr["val"], pr["vah"]] if pr.get("val") else None,
            "prior_day": dn, "fib": fib, "volume": d.get("volume"), "expiring": d.get("expiring"), "live": bool(d.get("live"))}


# ---------------------------------------------------------------- loaders
def _daily(session: Any, day: date, m15: Mapping[date, list[dict]]) -> list[dict]:  # noqa: ANN401
    """Finished SPX sessions before ``day``. A session quotes_daily does not have yet is added from bars_15m, so the
    averages never stand a day behind."""
    from sqlalchemy import select

    from trading_intel.memory.models import QuoteDaily as Q

    rows = session.execute(select(Q.date, Q.high, Q.low, Q.close).where(Q.symbol == "SPX", Q.date < day)
                           .order_by(Q.date.desc()).limit(260)).all()
    out = {r[0]: {"day": r[0], "high": float(r[1]), "low": float(r[2]), "close": float(r[3])}
           for r in rows if None not in r}
    tail = finished_sessions((b for x in m15.values() for b in x), max(out) if out else None, day - timedelta(days=1))
    out |= {x["day"]: x for x in tail}
    return [out[x] for x in sorted(out)]


def expiring_share(session: Any, day: date) -> float | None:  # noqa: ANN401
    """Share (0-1) of SPX gamma that ends today: |net gamma| of today's expiry over the sum of |net gamma| of every
    expiry, in the last stored term structure before today."""
    from sqlalchemy import select

    from trading_intel.memory.models import GexTerm as G

    got = session.execute(select(G.ts, G.source).where(G.symbol == "SPX", G.ts < datetime.combine(day, time(0)))
                          .order_by(G.ts.desc()).limit(1)).first()
    if got is None or (day - got[0].date()).days > 5:
        return None
    rows = [(e, abs(g)) for e, g in session.execute(select(G.expiration, G.gex).where(
        G.symbol == "SPX", G.ts == got[0], G.source == got[1], G.expiration >= day)).all() if g is not None]
    tot = sum(g for _, g in rows)
    return sum(g for e, g in rows if e == day) / tot if tot else None


def _house_books(session: Any, day: date, at: datetime, today: date) -> dict[str, float]:  # noqa: ANN401
    from trading_intel.greeks import session_levels as sl

    got = sl.read(session, "SPX", now=at)
    if day < today and "for_session" in got:           # a replay must not read tonight's book
        got = sl.read(session, "SPX", as_of=day - timedelta(days=1))
    if not got.get("found") or got.get("for_session", day.isoformat()) != day.isoformat():
        return {}
    return {b: x["flip"] for b, x in got["books"].items() if b in ("0dte", "week", "month", "all") and x.get("flip")}


def load(session: Any, day: date, at: datetime, plan: Mapping) -> dict[str, Any]:  # noqa: ANN401
    """Everything for the card at ``at``; ``plan`` = the day plan (price, straddle left, morning rails, regime).
    A missing piece is left out and named in ``gaps``."""
    from trading_intel.auction import profile as pf
    from trading_intel.auction.context import load_bars
    from trading_intel.mcp.extra_tools import get_walls
    from trading_intel.timeutils import eastern_now

    gaps: list[str] = []

    def part(name: str, fn: Any, default: Any) -> Any:  # noqa: ANN401
        try:
            got = fn()
        except Exception as exc:  # one missing source must not cost the card
            session.rollback()
            log.warning("price_map.part_failed", part=name, error=str(exc)[:160])
            got = None
        if not got:
            gaps.append(name)
        return got or default

    raw = part("15-minute bars", lambda: load_bars(session, "SPX", at - timedelta(days=50)), [])
    raw = [b for b in raw if b["ts"] + timedelta(minutes=15) <= at]
    m15 = {x: v["rth"] for x, v in pf.split_sessions(raw).items()}
    bars = part("daily bars", lambda: _daily(session, day, m15), [])
    prior: dict[str, Any] = dict(bars[-1]) if bars else {}
    if prior and m15.get(prior["day"]):
        pp = pf.profile(m15[prior["day"]], 1.0)
        va = pf.value_area(pp) if pp else None
        prior |= {k: float(va[k]) for k in ("poc", "val", "vah")} if va else {}
    days = sorted(x for x in m15 if x <= day)[-SESSIONS:]
    p = pf.profile([b for x in days for b in m15[x]], 1.0) if days else None
    volume = {"base": float(p["base"]), "row": 1.0, "vol": [float(x) for x in p["vol"]], "since": days[0]} if p and p["volume"] > 0 else None
    s = float(plan["spot"])
    # get_walls always reads the newest book, so a replay of an old day goes without walls
    w = part("walls", lambda: get_walls(session, "SPX", spot_override=s) if day >= eastern_now().date() else None, {})
    puts = [x["strike"] for x in w.get("put_top_strikes") or [] if x["strike"] and x["strike"] < s]
    m = build({"spot": s, "straddle": plan["straddle"], "rails": plan.get("rails"), "regime": plan.get("regime"),
               "flips": part("gamma flips", lambda: _house_books(session, day, at, eastern_now().date()), {}),
               "call_wall": w.get("call_wall"), "puts": puts, "bars": bars, "prior": prior, "volume": volume,
               "expiring": part("gamma ending today", lambda: expiring_share(session, day), None), "live": at.time() >= time(9, 35)})
    return m | {"gaps": gaps}
