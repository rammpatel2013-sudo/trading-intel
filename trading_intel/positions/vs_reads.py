"""VolSignals-style reads on our signed position book (2026-12-03, X-harvest items R3 / R5 / R6 / R7 / R8).

Mithil 11/30 "agree to full build"; 12/03 "build all". Plan: project doc claude/xharvest-build-plan-20261130.md.
All descriptors (rule 4): nothing here writes to ``signals``. Scores go to files under reports/vs_reads/.

R6 hedge_split   - how many ES dealers bought / sold from one session to the next, split into
                   price / vol / time / new trades (VS publishes the same four buckets every day).
R5 vol read      - the vol bucket uses each contract's OWN implied-vol change (fixed strike), not VIX / ATM;
                   plus the sticky-strike multiplier (fixed-strike change at the money / VIX change).
R8 levels        - test (biggest dealer-SHORT gamma strike near spot) / balance (dealer-LONG) on the 0DTE + 1DTE
                   book, fishbone flag (signs alternate = no read), red flag (stair-step of dealer-short calls
                   just above spot, each bigger than the last).
R7 vix_ladder    - VIX options in the money at each settle level two sessions before a VIX settlement; side
                   from OI change + IV change (no signed VIX tape). Flag >= 3,000 futures-equivalent.
R3 pin           - is a dealer-LONG 0DTE strike >= 3,000 contracts within 20 pts at 14:00 followed by a quiet
                   last two hours and a wider next day? Back-test only (scripts/pin_backtest_20261203.py).

Units: ES contracts. SPX option delta x 100 x S dollars / (ES $50 x S) = 2 ES per unit of delta per contract.
Dealers = the other side of customers: dealer option delta = -customer delta; to stay flat they HOLD
+customer delta in ES. "Dealers bought N ES" = that holding went up by N.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.positions import book_data as D

ES_PER_DELTA = 2.0          # ES contracts per SPX option contract per unit of delta
PIN_MIN_CONTRACTS = 3000.0  # VS: dealers long >= ~3,000 of a 0DTE strike
PIN_BAND_PTS = 20.0
VIX_FLAG = 3000.0           # VS: only VIX expiries with >= 3,000 futures in the money mattered (19 of 94)


# ── maths ───────────────────────────────────────────────────────────────
def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def iv_dec(iv: Any) -> float | None:  # noqa: ANN401
    """Vendor IV as a decimal (0.18). Values above 3 are taken as percent."""
    try:
        v = float(iv)
    except (TypeError, ValueError):
        return None
    if v != v or v <= 0:
        return None
    return v / 100.0 if v > 3.0 else v


def bs_delta(cp: str, spot: float, strike: float, iv: float | None, t_years: float) -> float:
    """Black-Scholes delta, r = q = 0. Expired / no time: intrinsic (1 / 0). No IV: 0.5 at the money, else 0/1."""
    if t_years <= 0 or not iv:
        itm = spot > strike if cp == "C" else spot < strike
        d = 1.0 if itm else 0.0
        if not iv and t_years > 0 and abs(spot - strike) / spot < 0.002:
            d = 0.5
        return d if cp == "C" else -d
    sd = iv * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + 0.5 * sd * sd) / sd
    return _ncdf(d1) if cp == "C" else _ncdf(d1) - 1.0


def t_years(expiry: date, asof: date, root: str = "SPXW") -> float:
    """Session-close to expiry. AM-settled monthly (root SPX) loses the last day's afternoon."""
    days = (expiry - asof).days
    if days <= 0:
        return 0.0
    return max(days - (0.27 if root == "SPX" else 0.0), 0.05) / 365.0


def dealer_es(positions: dict[tuple, float], ivs: dict[tuple, float | None], spot: float, asof: date) -> float:
    """ES contracts dealers hold to hedge: sum over contracts of customer position x delta x 2.
    ``positions`` = {(root, expiry, strike, cp): customer contracts (+ long)}; expired contracts count 0."""
    tot = 0.0
    for key, pos in positions.items():
        root, exp, k, cp = key
        if not pos or exp <= asof:
            continue
        tot += pos * bs_delta(cp, spot, k, ivs.get(key), t_years(exp, asof, root)) * ES_PER_DELTA
    return tot


VOL_MIN_DAYS = 2  # 2026-12-19: an option expiring within a day of d1 keeps its d0 IV in the vol bucket - its last-day IV
# is clock noise (12/17 close, Dec 18 quad-witching wings +25 vol pts OI-weighted = -13k ES of fake "vol" on the naive book)


def vol_mix(iv0: dict, iv1: dict, d1: date) -> dict:
    """d1's IV where the contract still has VOL_MIN_DAYS+ to run after d1, else d0's."""
    out = {}
    for k in set(iv0) | set(iv1):
        v1 = iv1.get(k)
        out[k] = v1 if (v1 is not None and (k[1] - d1).days >= VOL_MIN_DAYS) or iv0.get(k) is None else iv0.get(k)
    return out


def split(p0: dict, p1: dict, iv0: dict, iv1: dict, s0: float, s1: float, d0: date, d1: date) -> dict:
    """Four-bucket attribution of the change in dealers' ES hedge from session d0's close to d1's close.
    Order: price (index move), vol (each contract's own IV change), time (one less day, expiries roll off),
    new trades (positions made in session d1). Each bucket = the change when only that input moves."""
    iv_mix = vol_mix(iv0, iv1, d1)
    a = dealer_es(p0, iv0, s0, d0)
    b = dealer_es(p0, iv0, s1, d0)
    c = dealer_es(p0, iv_mix, s1, d0)
    e = dealer_es(p0, iv_mix, s1, d1)
    f = dealer_es(p1, iv_mix, s1, d1)
    return {
        "from": d0.isoformat(), "to": d1.isoformat(), "spot_from": round(s0, 2), "spot_to": round(s1, 2),
        "es_from": round(a), "es_to": round(f),
        "price": round(b - a), "vol": round(c - b), "time": round(e - c), "new_trades": round(f - e),
        "total": round(f - a),
    }


def fixed_strike_change(iv0: dict, iv1: dict, s1: float, d1: date, *, days: tuple[int, int] = (20, 45),
                        band: float = 0.01) -> float | None:
    """Average same-strike IV change (vol points) for strikes within ``band`` of spot on the expiries
    20-45 days out - the vol change the vanna hedge actually sees (R5)."""
    ch = []
    for key, v1 in iv1.items():
        root, exp, k, cp = key
        v0 = iv0.get(key)
        if v0 is None or v1 is None or not days[0] <= (exp - d1).days <= days[1]:
            continue
        if abs(k / s1 - 1.0) <= band:
            ch.append((v1 - v0) * 100.0)
    return round(sum(ch) / len(ch), 2) if ch else None


# ── R8 levels on the 0DTE + 1DTE book ───────────────────────────────────
def strike_gamma(rows: list[dict]) -> dict[float, float]:
    """{strike: dealer gamma $ per 1%} summed over calls + puts (+ = dealers long, they calm moves)."""
    out: dict[float, float] = defaultdict(float)
    for r in rows:
        g = r.get("mm_gamma_usd_1pct")
        if g is not None:
            out[float(r["strike"])] += float(g)
    return dict(out)


def levels(rows: list[dict], spot: float, *, band_pct: float = 2.0, top: int = 3) -> dict:
    """Test / balance / fishbone / red flag from the 0DTE + 1DTE signed rows (pos_book_daily dicts)."""
    sg = {k: v for k, v in strike_gamma(rows).items() if abs(k / spot - 1.0) * 100 <= band_pct}
    if not sg:
        return {"spot": spot, "tests": [], "balance": [], "fishbone": False, "red_flag": None, "note": "no rows"}
    big = max(abs(v) for v in sg.values()) or 1.0
    sig = {k: v for k, v in sg.items() if abs(v) >= 0.15 * big}
    tests = sorted((k for k, v in sig.items() if v < 0), key=lambda k: sg[k])[:top]
    bal = sorted((k for k, v in sig.items() if v > 0), key=lambda k: -sg[k])[:top]
    near = sorted(k for k in sig if abs(k / spot - 1.0) <= 0.01)
    flips = sum(1 for a, b in zip(near, near[1:], strict=False) if (sig[a] > 0) != (sig[b] > 0))
    fishbone = len(near) >= 4 and flips >= len(near) - 1
    # red flag: dealer-short CALL strikes above spot within 1.5%, at least 3 in a row, each bigger than the last
    calls: dict[float, float] = defaultdict(float)
    for r in rows:
        if r.get("cp") == "C" and r.get("mm_gamma_usd_1pct") is not None:
            calls[float(r["strike"])] += float(r["mm_gamma_usd_1pct"])
    up = sorted(k for k in calls if spot < k <= spot * 1.015)
    stair, best = [], []
    for k in up:
        if calls[k] < 0 and (not stair or calls[k] < calls[stair[-1]]):
            stair.append(k)
        else:
            if len(stair) > len(best):
                best = stair
            stair = [k] if calls[k] < 0 else []
    if len(stair) > len(best):
        best = stair
    return {
        "spot": round(spot, 2),
        "tests": [{"strike": k, "mm_gamma_usd_1pct": round(sg[k])} for k in tests],
        "balance": [{"strike": k, "mm_gamma_usd_1pct": round(sg[k])} for k in bal],
        "fishbone": bool(fishbone),
        "red_flag": ({"strikes": best, "mm_gamma_usd_1pct": [round(calls[k]) for k in best]} if len(best) >= 3 else None),
        "read": ("fishbone: signs alternate near spot - no read" if fishbone else
                 "lose a test -> trade to the next balance; balance = where flows converge (late pin)"),
    }


def score_levels(lv: dict, path: list[tuple[int, float]], band: float = 5.0) -> list[dict]:
    """First touch of each level in the session's minute path, and whether price came back >= band to the
    side it came from within 30 minutes (held) or closed 3 minutes beyond it by more than band (broke)."""
    out = []
    for kind in ("tests", "balance"):
        for x in lv.get(kind) or []:
            k = float(x["strike"])
            res = {"kind": kind[:-1] if kind == "tests" else "balance", "strike": k, "touched": False, "result": "untouched"}
            prev = None
            for i, (_m, p) in enumerate(path):
                if prev is not None and (min(prev, p) <= k <= max(prev, p) or abs(p - k) <= 1.0):
                    side = 1 if prev > k else -1
                    res["touched"] = True
                    res["t"] = f"{_m // 60:02d}:{_m % 60:02d}"
                    res["result"] = "no read"
                    after = path[i: i + 31]
                    beyond = [q for _t, q in after if (q - k) * side < -band]
                    back = [q for _t, q in after if (q - k) * side >= band]
                    if len(beyond) >= 3:
                        res["result"] = "broke"
                    elif back:
                        res["result"] = "held"
                    break
                prev = p
            out.append(res)
    return out


# ── R7 VIX expiry ladder ────────────────────────────────────────────────
def vix_ladder(rows: list[dict], *, levels_: range = range(12, 41)) -> list[dict]:
    """``rows`` = [{"strike", "kind" call/put, "oi", "side"}] where side = +1 customers net long, -1 short,
    0 unknown. Per settle level: in-the-money contracts and the dealers' side (dealers = -customers).
    1 VIX option = 1 future (multiplier 100 both)."""
    out = []
    for L in levels_:
        cl = sum(r["oi"] for r in rows if r["kind"] == "call" and r["strike"] < L)
        pl = sum(r["oi"] for r in rows if r["kind"] == "put" and r["strike"] > L)
        dealer = sum(-r["side"] * r["oi"] * (1 if r["kind"] == "call" else -1) for r in rows
                     if (r["kind"] == "call" and r["strike"] < L) or (r["kind"] == "put" and r["strike"] > L))
        out.append({"settle": L, "itm_calls": round(cl), "itm_puts": round(pl), "dealer_futures": round(dealer),
                    "flag": abs(dealer) >= VIX_FLAG})
    return out


# ── DB loaders ──────────────────────────────────────────────────────────
def pos_dates(session: Session, upto: date, n: int = 2) -> list[date]:
    q = text("SELECT DISTINCT date FROM pos_book_daily WHERE symbol = 'SPX' AND date <= :d ORDER BY date DESC LIMIT :n")
    return [r[0] for r in session.execute(q, {"d": upto, "n": n})]


def load_positions(session: Session, d: date) -> tuple[dict[tuple, float], list[dict]]:
    q = text("""SELECT root, expiry, strike, cp, cust_pos, gamma, mm_gamma_usd_1pct, spot
                  FROM pos_book_daily WHERE symbol = 'SPX' AND date = :d""")
    pos, rows = {}, []
    for r in session.execute(q, {"d": d}):
        m = dict(r._mapping)
        exp = m["expiry"] if isinstance(m["expiry"], date) else date.fromisoformat(str(m["expiry"])[:10])
        m["expiry"] = exp
        rows.append(m)
        if m["cust_pos"]:
            pos[(m["root"], exp, float(m["strike"]), m["cp"])] = float(m["cust_pos"])
    return pos, rows


def next_book(session: Session, d: date) -> dict[tuple, dict]:
    """The first 08:35 book after session d (its IVs are d's close read pre-open)."""
    for k in range(1, 6):
        b = D.load_book(session, d + timedelta(days=k))
        if b:
            return b
    return {}


def _skipped(d0: date, d1: date) -> list[str]:
    """Trading sessions strictly between d0 and d1 (each one is a position-book day that is missing)."""
    from trading_intel.timeutils import is_trading_session

    out, k = [], d0 + timedelta(days=1)
    while k < d1:
        if is_trading_session(k):
            out.append(k.isoformat())
        k += timedelta(days=1)
    return out


def hedge_split(session: Session, upto: date | None = None) -> dict[str, Any]:
    """R6 + R5 for the newest pair of position-book sessions <= upto.

    2026-12-19 fix (claude/hedge-split-vanna-audit-20261219.md): IVs are each session's CLOSING IVs
    (book_data.close_ivs), never the next morning's 08:35 marks and never another day's book; a skipped session is
    said (``skipped``) instead of hidden; asking for a day with no book yet says so (``note``). ``vol_vs`` = the vol
    bucket on the naive book sized to VolSignals (labels.VANNA_VS_SCALE) - VolSignals is the truth for now; ``vol``
    (signed book) is kept for the background score."""
    from trading_intel.positions import labels as LB
    from trading_intel.positions import vanna_book as VB
    from trading_intel.timeutils import eastern_today

    ds = pos_dates(session, upto or eastern_today(), 2)
    if len(ds) < 2:
        return {"found": False, "why": "need two position-book sessions"}
    d1, d0 = D._exp(ds[0]), D._exp(ds[1])
    p0, _ = load_positions(session, d0)
    p1, _ = load_positions(session, d1)
    iv0, src0 = D.close_ivs(session, d0)
    iv1, src1 = D.close_ivs(session, d1)
    s0, s1 = D.spot_on(session, d0), D.spot_on(session, d1)
    if not (s0 and s1 and p0 and p1):
        return {"found": False, "why": "missing spot or positions", "from": str(d0), "to": str(d1)}
    if not (iv0 and iv1):
        return {"found": False, "why": "no closing IVs for " + " / ".join(str(d) for d, iv in ((d0, iv0), (d1, iv1))
                                                                         if not iv), "from": str(d0), "to": str(d1)}
    out = split(p0, p1, iv0, iv1, s0, s1, d0, d1)
    fs = fixed_strike_change(iv0, iv1, s1, d1)
    vix = _vix_change(session, d0, d1)
    nb0 = VB.books(VB.load_rows(session, d0))["naive"]
    nb1 = VB.books(VB.load_rows(session, d1))["naive"]
    iv_mix = vol_mix(iv0, iv1, d1)
    k = LB.VANNA_VS_SCALE
    vol_vs = round(k * (dealer_es(nb0, iv_mix, s1, d0) - dealer_es(nb0, iv0, s1, d0)))
    per_pt = round(k * VB.es_per_vol_pt(nb1, iv1, s1, d1))
    skipped = _skipped(d0, d1)
    note = None
    if upto is not None and d1 < upto:
        note = (f"no position book for {upto.isoformat()} yet - each session's book is built the next session's "
                f"morning at 08:35; this is {d0.isoformat()} -> {d1.isoformat()}")
    out.update(found=True, fixed_strike_vol_chg=fs, vix_chg=vix,
               sticky_multiplier=(round(fs / vix, 2) if (fs is not None and vix) else None),
               iv_src={"from": src0, "to": src1}, skipped=skipped, note=note,
               vol_vs=vol_vs, vanna_vs_es_per_pt=per_pt, vanna_scale=k,
               read=("Dealers %s %s ES (signed book): price %+d, vol %+d, time %+d, new trades %+d. "
                     % ("bought" if out["total"] >= 0 else "sold", f"{abs(out['total']):,}", out["price"], out["vol"],
                        out["time"], out["new_trades"]))
               + ("" if fs is None or vix is None else
                  "Same-strike vol moved %+.2f pts vs VIX %+.2f. " % (fs, vix))
               + "Vol bucket sized to VolSignals: %+d ES; now %s." % (vol_vs, VB.plain(per_pt))
               + (" Missing book: " + ", ".join(skipped) + " (two sessions in one step)." if skipped else ""),
               units="ES contracts; + = dealers bought", note_src="signed position book (pos_book_daily); descriptor only")
    return out


def _vix_change(session: Session, d0: date, d1: date) -> float | None:
    try:
        rows = session.execute(text("SELECT date, vix FROM vix_data WHERE date IN (:a, :b)"), {"a": d0, "b": d1}).all()
    except Exception:
        session.rollback()
        return None
    m = {r[0]: r[1] for r in rows if r[1] is not None}
    return round(float(m[d1]) - float(m[d0]), 2) if d0 in m and d1 in m else None


def test_balance(session: Session, day: date | None = None) -> dict[str, Any]:
    """R8 for the next session: the newest position book's 0DTE + 1DTE rows."""
    from trading_intel.timeutils import eastern_today, is_trading_session

    ds = pos_dates(session, day or eastern_today(), 1)
    if not ds:
        return {"found": False}
    d = ds[0]
    nxt, k = [], d
    while len(nxt) < 2:
        k += timedelta(days=1)
        if is_trading_session(k):
            nxt.append(k)
    _, rows = load_positions(session, d)
    rows = [r for r in rows if r["expiry"] in nxt]
    spot = next((float(r["spot"]) for r in rows if r.get("spot")), None) or D.spot_on(session, d)
    if not spot:
        return {"found": False, "why": "no spot"}
    lv = levels(rows, spot)
    lv.update(found=True, book_date=d.isoformat(), for_session=nxt[0].isoformat(), expiries=[x.isoformat() for x in nxt],
              note="test = biggest dealer-SHORT gamma strike within 2% (hedging pushes price away until it breaks); "
                   "balance = dealer-LONG (flows converge, late pin). Signed book, descriptor only; scored nightly.")
    return lv


def vix_expiry(session: Session, day: date | None = None, *, lookback: int = 20) -> dict[str, Any]:
    """R7: next VIX settlement, ITM ladder by settle level. Side per strike from the last ``lookback`` sessions:
    OI up with IV up = customers bought (+1), OI up with IV down = customers sold (-1) (oi-flow-direction rule)."""
    from trading_intel.timeutils import eastern_today

    day = day or eastern_today()
    exp = session.execute(text("SELECT min(expiration) FROM vix_expirations WHERE expiration >= :d"), {"d": day}).scalar()
    if exp is None:
        exp = session.execute(text("SELECT min(expiration) FROM vix_options_chain WHERE expiration >= :d"), {"d": day}).scalar()
    if exp is None:
        return {"found": False, "why": "no VIX expiration ahead"}
    hist = session.execute(text("""SELECT ts, strike, opt_kind, oi, oi_change, iv FROM vix_options_chain
                                    WHERE expiration = :e AND ts <= :d AND ts >= :s ORDER BY ts"""),
                           {"e": exp, "d": day, "s": day - timedelta(days=lookback * 2)}).all()
    if not hist:
        return {"found": False, "expiration": str(exp), "why": "no VIX chain rows"}
    last_ts = max(r[0] for r in hist)
    by: dict[tuple, list] = defaultdict(list)
    for ts, k, kind, oi, d_oi, iv in hist:
        by[(float(k), kind)].append((ts, oi, d_oi, iv))
    rows = []
    for (k, kind), xs in by.items():
        xs.sort()
        lean = 0.0
        for (_t0, _o0, _c0, iv0), (_t1, _o1, c1, iv1) in zip(xs, xs[1:], strict=False):
            if c1 and iv0 is not None and iv1 is not None and c1 > 0:
                lean += c1 if iv1 > iv0 else (-c1 if iv1 < iv0 else 0.0)
        cur = [x for x in xs if x[0] == last_ts]
        if not cur or not cur[0][1]:
            continue
        rows.append({"strike": k, "kind": kind, "oi": float(cur[0][1]),
                     "side": (1 if lean > 0 else (-1 if lean < 0 else 0))})
    sessions_left = len([1 for i in range(1, (exp - day).days + 1)
                         if (day + timedelta(days=i)).weekday() < 5])
    lad = vix_ladder(rows)
    return {"found": True, "expiration": str(exp), "chain_date": str(last_ts), "sessions_to_settle": sessions_left,
            "card_day": sessions_left <= 2, "ladder": lad,
            "flagged": [x for x in lad if x["flag"]],
            "note": ("dealer_futures > 0 = dealers long VIX futures-equivalent in the money at that settle ('vega to "
                     "buy': VS 6/6 S&P lower on settlement day), < 0 = 'vega to sell' (9/13 S&P lower the day before). "
                     "Side is inferred from OI + IV changes - our VIX tape is not signed. Descriptor only.")}
