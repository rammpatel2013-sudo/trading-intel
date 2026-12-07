"""Book read (2026-12-07, X-harvest 2026-12-06 plan steps 1.4 / 2.5 / 2.6 / 2.7 / 2.8). Descriptors only (rule 4).

Mithil 12/07: "build whole list". Plan: project doc claude/x7d-vs-alma-20261206.md §6/§7.

1.4 FLIP    dealer gamma ($ per 1% move) of the whole SIGNED book (pos_book_daily, all expiries, the next session's
            expiry left out - as VolSignals shows it) on a spot ladder, Black-Scholes at each contract's own IV; the
            flip = where that curve crosses zero nearest spot. Scored against VolSignals' sign-change level
            (labels.VS_FLIP; Mithil's rule: within 5-10 pts is good, more is "too far").
2.5 LINE    the biggest dealer-short line, its gamma and its share of the dealers' NET short gamma. Over 100% = one
            contract carries the whole short (VS 12/3: Dec 31 7,250P -$1.60bn of -$1.45bn).
2.6 LEVELS  dealer gamma at named index levels (50-day / 200-day average, the flip, the biggest line, the biggest
            dealer-long strike above spot): negative = hedging goes WITH the move (faster), positive = AGAINST it.
2.8 FED     next FOMC decision day (scripts/cvxmap/events.json): what the 0DTE straddle prices for it vs how each
            2026 Fed day moved against what was priced, and the dealer gamma at spot going in.
2.7 CALM    rule calm-v0 (fixed before any score): in today's 0DTE book, dealer gamma at spot per minute (the Flow
            panel's F1: naive start-of-day OI + today's measured trades), fires the first minute 13:00-15:15 ET it is
            >= +$1bn per 1% after being <= 0 earlier in the session (customers sold the at-the-money options late -
            VolSignals 11/30 and 12/01: index then sat in < 20 pts from 2:00 to 3:30). Scored next morning: the
            30-minute ranges after the fire vs the morning's (09:45-12:15). Pass = <= 0.6 of the morning.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.positions import book_data as D
from trading_intel.positions import labels as LB
from trading_intel.positions import vs_reads as V

LADDER_PCT = 5.0  # spot ladder +-5% ...
LADDER_STEP = 5.0  # ... every 5 index points
CALM_RULE = "calm-v0"
CALM_MIN_USD = 1.0e9
CALM_FROM, CALM_TO = 13 * 60, 15 * 60 + 15
CALM_PASS = 0.6
EVENTS = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "events.json"

# 2026 FOMC decision days before December (federalreserve.gov calendar; the same seven VolSignals tabled 12/04)
FED_2026 = (
    date(2026, 1, 28),
    date(2026, 3, 18),
    date(2026, 4, 29),
    date(2026, 6, 17),
    date(2026, 7, 29),
    date(2026, 9, 16),
    date(2026, 10, 28),
)
# VolSignals 12/04 Exhibit 4 - the 0DTE straddle at the prior close, % of the index. Used only when our own book has no
# straddle for that day (our 08:35 books start 2026-08); marked "VS" in the card.
VS_FED_PRICED = {
    date(2026, 1, 28): 0.49,
    date(2026, 3, 18): 0.86,
    date(2026, 4, 29): 0.57,
    date(2026, 6, 17): 0.73,
    date(2026, 7, 29): 0.78,
    date(2026, 9, 16): 0.81,
    date(2026, 10, 28): 0.62,
}


# ── maths (pure) ────────────────────────────────────────────────────────
def _g(spot: float, k: float, iv: float | None, t: float) -> float:
    if not iv or t <= 0 or spot <= 0 or k <= 0:
        return 0.0
    sd = iv * math.sqrt(t)
    d1 = (math.log(spot / k) + 0.5 * sd * sd) / sd
    return math.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi) / (spot * sd)


def dealer_gamma_at(positions: dict[tuple, float], ivs: dict[tuple, float | None], spot: float, asof: date,
                    skip_upto: date | None = None) -> float:
    """Dealer gamma $ per 1% at ``spot``: sum of -customer contracts x gamma x 100 x S^2 x 1%. Expiries on or before
    ``skip_upto`` (the next session's) are left out."""
    tot = 0.0
    for key, pos in positions.items():
        root, exp, k, _cp = key
        if not pos or exp <= asof or (skip_upto and exp <= skip_upto):
            continue
        tot += -pos * _g(spot, k, ivs.get(key), V.t_years(exp, asof, root)) * 100.0 * spot * spot * 0.01
    return tot


def curve(positions: dict, ivs: dict, spot: float, asof: date, skip_upto: date | None,
          pct: float = LADDER_PCT, step: float = LADDER_STEP) -> list[tuple[float, float]]:
    lo, hi = spot * (1 - pct / 100.0), spot * (1 + pct / 100.0)
    x = math.floor(lo / step) * step
    out = []
    while x <= hi:
        out.append((x, dealer_gamma_at(positions, ivs, x, asof, skip_upto)))
        x += step
    return out


def zero_cross(cv: list[tuple[float, float]], spot: float) -> float | None:
    """The sign change nearest spot (linear between ladder points); None when the curve never changes sign."""
    best = None
    for (x0, y0), (x1, y1) in zip(cv, cv[1:], strict=False):
        if y0 == 0:
            z = x0
        elif y0 * y1 < 0:
            z = x0 + (x1 - x0) * (0 - y0) / (y1 - y0)
        else:
            continue
        if best is None or abs(z - spot) < abs(best - spot):
            best = z
    return None if best is None else round(best, 1)


def interp(cv: list[tuple[float, float]], x: float) -> float | None:
    for (x0, y0), (x1, y1) in zip(cv, cv[1:], strict=False):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 > x0 else y0
    return None


def biggest_line(rows: list[dict], skip_upto: date | None) -> dict | None:
    """2.5: the most dealer-short contract and its share of the dealers' NET short gamma (can pass 100%)."""
    use = [r for r in rows if r.get("mm_gamma_usd_1pct") is not None and not (skip_upto and r["expiry"] <= skip_upto)]
    if not use:
        return None
    net = sum(float(r["mm_gamma_usd_1pct"]) for r in use)
    short = sum(float(r["mm_gamma_usd_1pct"]) for r in use if r["mm_gamma_usd_1pct"] < 0)
    r = min(use, key=lambda x: float(x["mm_gamma_usd_1pct"]))
    g = float(r["mm_gamma_usd_1pct"])
    if g >= 0:
        return None
    share_net = None if net >= 0 else round(100.0 * g / net)
    return {
        "contract": f"{r['expiry']} {float(r['strike']):g}{r['cp']}",
        "strike": float(r["strike"]),
        "cust_pos": round(float(r.get("cust_pos") or 0)),
        "gamma_bn": round(g / 1e9, 2),
        "net_bn": round(net / 1e9, 2),
        "rest_bn": round((net - g) / 1e9, 2),
        "share_of_net_pct": share_net,
        "share_of_short_pct": round(100.0 * g / short) if short < 0 else None,
        "read": (
            f"One contract carries {share_net}% of the dealers' net short gamma - price near {float(r['strike']):g} matters more than usual"
            if share_net is not None and share_net >= 50
            else f"Biggest dealer-short line: {r['expiry']} {float(r['strike']):g}{r['cp']}"
        ),
    }


def level_rows(cv: list[tuple[float, float]], named: dict[str, float]) -> list[dict]:
    """2.6: gamma at each named level, sorted high to low; + = dealers lean against moves there, - = with them."""
    out = []
    for name, x in named.items():
        if not x:
            continue
        g = interp(cv, float(x))
        if g is None:
            continue
        out.append({"level": round(float(x), 1), "name": name, "gamma_bn": round(g / 1e9, 2),
                    "hedging": "against the move (slows it)" if g > 0 else "with the move (speeds it up)"})
    return sorted(out, key=lambda r: -r["level"])


def fed_rows(closes: dict[date, float], priced: dict[date, tuple[float, str]]) -> list[dict]:
    """2.8 history: each 2026 Fed day, priced % vs close-to-close %, and the ratio."""
    ds = sorted(closes)
    out = []
    for d in FED_2026:
        prev = [x for x in ds if x < d]
        if d not in closes or not prev:
            continue
        mv = 100.0 * (closes[d] / closes[prev[-1]] - 1.0)
        p, src = priced.get(d, (VS_FED_PRICED.get(d), "VS"))
        out.append({"date": d.isoformat(), "priced_pct": None if p is None else round(p, 2), "src": src,
                    "move_pct": round(mv, 2), "ratio": None if not p else round(abs(mv) / p, 2)})
    return out


def fed_summary(hist: list[dict]) -> dict:
    n = len(hist)
    down = sum(1 for r in hist if r["move_pct"] < 0)
    big = sum(1 for r in hist if (r["ratio"] or 0) > 1.5)
    rs = sorted(r["ratio"] for r in hist if r["ratio"] is not None)
    return {"n": n, "lower": down, "over_1_5x": big, "median_ratio": None if not rs else rs[len(rs) // 2]}


# ── calm-v0 (pure) ──────────────────────────────────────────────────────
def _otm_iv(k: float, s: float, ci: float, pi: float) -> float:
    a, b = (ci, pi) if k >= s else (pi, ci)
    return a if a > 0 else (b if b > 0 else 0.0)


def _g_usd(s: float, k: float, sg: float, t: float) -> float:
    if not (s > 0 and k > 0 and sg > 0 and t > 0):
        return 0.0
    sq = sg * math.sqrt(t)
    d1 = (math.log(s / k) + 0.5 * sg * sg * t) / sq
    return 100 * math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (s * sq) * s * s * 0.01


def f1_row(o: dict, oi: dict[float, tuple[float, float]]) -> tuple[int, float, float] | None:
    """One minute of the cockpit minute log -> (minute, spot, dealer gamma $/1%) - same maths as the Flow panel F1."""
    t = str(o.get("t") or "")[:5]
    s = o.get("x")
    if not s or len(t) < 5:
        return None
    m = int(t[:2]) * 60 + int(t[3:5])
    ty = max(960 - m, 1) / 525600
    z = lambda a, i: (a[i] if a and i < len(a) and a[i] is not None else 0) or 0  # noqa: E731
    tot = 0.0
    for i, k in enumerate(o.get("k") or []):
        k = float(k)
        g = _g_usd(float(s), k, _otm_iv(k, float(s), z(o.get("ci"), i), z(o.get("pi"), i)), ty)
        cb, cs, pb, ps = z(o.get("cvb"), i), z(o.get("cvs"), i), z(o.get("pvb"), i), z(o.get("pvs"), i)
        c_oi, p_oi = oi.get(k, (0.0, 0.0))
        tot += (c_oi - p_oi) * g + (-(cb - cs) - (pb - ps)) * g
    return m, float(s), tot


def calm_fire(series: list[tuple[int, float, float]]) -> dict | None:
    """First minute in [13:00, 15:15] with gamma >= +$1bn after a minute <= 0 since 09:45; None = no fire."""
    lo = None
    for m, s, g in series:
        if m < 9 * 60 + 45:
            continue
        lo = g if lo is None else min(lo, g)
        if CALM_FROM <= m <= CALM_TO and g >= CALM_MIN_USD and lo <= 0:
            return {"minute": m, "time": f"{m // 60:02d}:{m % 60:02d}", "spot": s, "gamma_bn": round(g / 1e9, 2)}
    return None


def _ranges(path: list[tuple[int, float]], a: int, b: int, win: int = 30) -> list[float]:
    out, t = [], a
    while t + win <= b:
        xs = [p for m, p in path if t <= m < t + win]
        if len(xs) >= win // 2:
            out.append(max(xs) - min(xs))
        t += win
    return out


def calm_score(fire: dict | None, path: list[tuple[int, float]]) -> dict:
    """Score a fire (or the same afternoon window when it did not fire, as the baseline)."""
    am = _ranges(path, 9 * 60 + 45, 12 * 60 + 15)
    start = (fire["minute"] + 5) if fire else 14 * 60
    pm = _ranges(path, start, min(start + 90, 15 * 60 + 45))
    if not am or not pm:
        return {"fired": bool(fire), "result": "no data"}
    ratio = round((sum(pm) / len(pm)) / (sum(am) / len(am)), 2) if sum(am) else None
    return {"fired": bool(fire), "fire": fire, "am_30m_pts": round(sum(am) / len(am), 1),
            "after_30m_pts": round(sum(pm) / len(pm), 1), "ratio": ratio,
            "result": None if ratio is None else ("calm" if ratio <= CALM_PASS else "not calm")}


# ── DB / files ──────────────────────────────────────────────────────────
def _next_session(d: date) -> date:
    from trading_intel.timeutils import is_trading_session

    k = d + timedelta(days=1)
    while not is_trading_session(k):
        k += timedelta(days=1)
    return k


def _closes(session: Session, since: date, upto: date) -> dict[date, float]:
    q = text("SELECT date, close FROM quotes_daily WHERE symbol = 'SPX' AND date >= :a AND date <= :b AND close IS NOT NULL")
    out = {}
    try:
        for d, c in session.execute(q, {"a": since, "b": upto}):
            out[d if isinstance(d, date) else date.fromisoformat(str(d)[:10])] = float(c)
    except Exception:  # noqa: BLE001
        session.rollback()
    return out


def _sma(closes: dict[date, float], upto: date, n: int) -> float | None:
    xs = [closes[d] for d in sorted(closes) if d <= upto][-n:]
    return round(sum(xs) / n, 1) if len(xs) == n else None


def _straddle_pct(session: Session, day: date, expiry: date, spot: float | None) -> float | None:
    """0DTE-style ATM straddle (mid) for ``expiry`` from the 08:35 book of ``day``, % of spot."""
    if not spot:
        return None
    q = text("""SELECT strike, cp, max(bid_price) b, max(ask_price) a FROM oi_chain_eod
                 WHERE symbol = 'SPX' AND source IN ('convex_am', 'convex_am_set') AND ts >= :d AND ts < :d1
                   AND expiry = :e AND strike BETWEEN :lo AND :hi GROUP BY strike, cp""")
    try:
        rows = session.execute(q, {"d": day, "d1": day + timedelta(days=1), "e": expiry,
                                   "lo": spot - 50, "hi": spot + 50}).all()
    except Exception:  # noqa: BLE001
        session.rollback()
        return None
    by: dict[float, dict] = defaultdict(dict)
    for k, cp, b, a in rows:
        if b and a and a >= b > 0:
            by[float(k)][cp] = (float(b) + float(a)) / 2.0
    ks = [k for k, v in by.items() if "C" in v and "P" in v]
    if not ks:
        return None
    k = min(ks, key=lambda x: abs(x - spot))
    return round(100.0 * (by[k]["C"] + by[k]["P"]) / spot, 2)


def next_fed(today: date, path: Path = EVENTS) -> date | None:
    try:
        ev = json.loads(path.read_text(encoding="utf-8")).get("events") or []
    except (OSError, ValueError):
        return None
    ds = sorted(date.fromisoformat(e["d"]) for e in ev if e.get("kind") == "Fed" and e.get("d") >= today.isoformat())
    return ds[0] if ds else None


def book_read(session: Session, day: date | None = None, *, events: Path = EVENTS) -> dict[str, Any]:
    from trading_intel.timeutils import eastern_today

    day = day or eastern_today()
    ds = V.pos_dates(session, day, 1)
    if not ds:
        return {"found": False, "why": "no position book yet"}
    d = ds[0] if isinstance(ds[0], date) else date.fromisoformat(str(ds[0])[:10])
    nxt = _next_session(d)
    pos, rows = V.load_positions(session, d)
    book = V.next_book(session, d)
    ivs = {k: V.iv_dec(v.get("iv")) for k, v in book.items()}
    spot = D.close_on(session, d)
    if not spot or not pos:
        return {"found": False, "why": "missing spot or positions", "book_date": d.isoformat()}
    cv = curve(pos, ivs, spot, d, nxt)
    flip = zero_cross(cv, spot)
    at_spot = interp(cv, spot)
    closes = _closes(session, d - timedelta(days=420), d)
    line = biggest_line(rows, nxt)
    # biggest dealer-long strike above spot (summed calls + puts, next-session expiry out)
    sg: dict[float, float] = defaultdict(float)
    for r in rows:
        if r.get("mm_gamma_usd_1pct") is not None and r["expiry"] > nxt:
            sg[float(r["strike"])] += float(r["mm_gamma_usd_1pct"])
    up = [(k, v) for k, v in sg.items() if k > spot and v > 0]
    named = {"50-day average": _sma(closes, d, 50), "200-day average": _sma(closes, d, 200), "flip": flip,
             "biggest dealer-short line": line["strike"] if line else None,
             "biggest dealer-long strike above": max(up, key=lambda x: x[1])[0] if up else None, "close": spot}
    vs_flip = LB.VS_FLIP.get(d)
    out: dict[str, Any] = {
        "found": True,
        "book_date": d.isoformat(),
        "for_session": nxt.isoformat(),
        "spot": round(spot, 2),
        "expiry_left_out": nxt.isoformat(),
        "gamma_at_spot_bn": None if at_spot is None else round(at_spot / 1e9, 2),
        "flip": flip,
        "flip_vs": vs_flip,
        "flip_vs_gap": None if (vs_flip is None or flip is None) else round(flip - vs_flip, 1),
        "curve": [(x, round(g / 1e9, 3)) for x, g in cv],
        "line": line,
        "levels": level_rows(cv, named),
        "note": "Signed book (pos_book_daily), all expiries except the next session's, Black-Scholes at each contract's "
                "own IV from the next 08:35 book. + gamma = dealers lean against moves, - = they chase them. Descriptor only.",
    }
    fed = next_fed(day, events)
    if fed is not None:
        hist = fed_rows(closes, {})
        for r in hist:  # our own straddle where the book has it
            fd = date.fromisoformat(r["date"])
            p = _straddle_pct(session, fd, fd, closes.get(max([x for x in closes if x < fd], default=fd)))
            if p is not None:
                r.update(priced_pct=p, src="ours", ratio=round(abs(r["move_pct"]) / p, 2) if p else None)
        from trading_intel.timeutils import is_trading_session

        sessions_to = sum(1 for i in range(1, (fed - d).days + 1) if is_trading_session(d + timedelta(days=i)))
        out["fed"] = {
            "date": fed.isoformat(),
            "sessions_to_go": sessions_to,
            "priced_pct": _straddle_pct(session, day, fed, spot),
            "history": hist,
            "summary": fed_summary(hist),
            "gamma_at_spot_bn": out["gamma_at_spot_bn"],
            "read": ("Dealers are short gamma at the index going in: a move gets pushed further."
                     if (out["gamma_at_spot_bn"] or 0) < 0 else
                     "Dealers are long gamma at the index going in: moves get leaned on."),
        }
    return out


def calm_for_day(session: Session, day: date, data_dir: Path) -> dict:
    """calm-v0 fire + score for a finished session from the cockpit minute log + the 08:35 0DTE book."""
    fp = data_dir / f"flow_{day.strftime('%Y%m%d')}.ndjson"
    if not fp.exists():
        return {"day": day.isoformat(), "result": "no minute log"}
    book = D.load_book(session, day)
    oi: dict[float, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for (_root, exp, k, cp), v in book.items():
        if exp == day:
            oi[k][0 if cp == "C" else 1] += v["oi"]
    series, path = [], []
    with open(fp, encoding="utf-8") as fh:
        for line in fh:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("s") != "SPX":
                continue
            r = f1_row(o, {k: (v[0], v[1]) for k, v in oi.items()})
            if r and 9 * 60 + 30 <= r[0] <= 16 * 60:
                series.append(r)
                path.append((r[0], r[1]))
    if len(series) < 200:
        return {"day": day.isoformat(), "result": "short minute log", "minutes": len(series)}
    fire = calm_fire(series)
    sc = calm_score(fire, path)
    from trading_intel.timeutils import eastern_now

    sc.update(day=day.isoformat(), rule=CALM_RULE, scored_at=eastern_now().isoformat(timespec="seconds"))
    return sc
