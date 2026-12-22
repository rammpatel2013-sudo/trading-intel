"""DB loaders for the OI-anchored position book (2026-11-22). Read-only SQL; the math is in book.py.

Alignment (verified 2026-11-21 on the Dec 31 7,250P): the 08:35 SPX book in ``oi_chain_eod`` dated D
(source ``convex_am`` = PM SPXW, ``convex_am_set`` = AM SPX monthlies) carries OI as of D-1's close. So the OI
change made by session T = OI(book of the next session) - OI(book of T), and the tape of T is ``tas_prints``
with trade_date = T.

2026-12-19 (Mithil "yes" - hedge split / vanna audit, project doc claude/hedge-split-vanna-audit-20261219.md):
- the 08:35 pull failed on 12/16 (index_walls_am ran 44 min, wrote 0 rows, logged ok) so 12/16 had no book and no
  position row. The 16:00 closing book of the same day (``convex_eod`` / ``convex_eod_set``) carries the SAME OI
  (OI is published once a day; 12/17: 15,186 of 15,186 contracts equal), so it stands in when the 08:35 book is
  missing (its IV is the close, not the pre-open mark).
- ``close_ivs``: each contract's CLOSING IV for session d (closing book -> optionsdata full chain -> last resort the
  next 08:35 book, flagged). The 08:35 IVs are pre-open marks: 0.1-0.4 vol pts off the close on good days, 1.5-11
  on bad ones (11/30 -> 12/01 call/put gap 15 pts).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.positions.book import QUOTE_WEIGHT

BOOK_SOURCES = {"convex_am": "SPXW", "convex_am_set": "SPX"}
EOD_SOURCES = {"convex_eod": "SPXW", "convex_eod_set": "SPX"}
OD_SOURCES = {"od_full:SPXW": "SPXW", "od_full:SPX": "SPX", "od_full:SPXO": "SPXO"}
MIN_IV_ROWS = 1000  # fewer contracts with an IV than this = that source did not land for the day

_BOOK_SQL = """
SELECT source, expiry, strike, cp, max(oi) AS oi, max(iv) AS iv, max(gamma) AS gamma
  FROM oi_chain_eod
 WHERE symbol = 'SPX' AND source IN ('convex_am', 'convex_am_set') AND ts >= :d AND ts < :d1
 GROUP BY source, expiry, strike, cp
"""


def book_dates(session: Session, since: date) -> list[date]:
    """Sessions that have a book: the 08:35 one, or (when that pull failed) the same day's closing book."""
    q = text(
        "SELECT DISTINCT date(ts) FROM oi_chain_eod WHERE symbol = 'SPX' AND source IN ('convex_am', 'convex_eod') "
        "AND ts >= :s ORDER BY 1"
    )
    out = []
    for (d,) in session.execute(q, {"s": since}):
        out.append(d if isinstance(d, date) else date.fromisoformat(str(d)[:10]))
    return out


def _src_rows(session: Session, d: date, sources: dict[str, str]):  # noqa: ANN202
    q = text(
        "SELECT source, expiry, strike, cp, max(oi) AS oi, max(iv) AS iv, max(gamma) AS gamma FROM oi_chain_eod "
        "WHERE symbol = 'SPX' AND source IN (" + ", ".join(f"'{k}'" for k in sources) + ") "  # noqa: S608 - fixed names
        "AND ts >= :d AND ts < :d1 GROUP BY source, expiry, strike, cp"
    )
    try:
        return list(session.execute(q, {"d": d, "d1": d + timedelta(days=1)}))
    except Exception:  # noqa: BLE001
        session.rollback()
        return []


def _exp(x) -> date:  # noqa: ANN001
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def load_book(session: Session, d: date) -> dict[tuple, dict]:
    """{(root, expiry, strike, cp): {"oi", "iv", "gamma"}} for the 08:35 book dated d; when that pull is missing, the
    same day's 16:00 closing book (same OI)."""
    out = {}
    rows, roots = list(session.execute(text(_BOOK_SQL), {"d": d, "d1": d + timedelta(days=1)})), BOOK_SOURCES
    if not rows:
        rows, roots = _src_rows(session, d, EOD_SOURCES), EOD_SOURCES
    for r in rows:
        m = r._mapping
        if m["cp"] not in ("C", "P") or m["expiry"] is None:
            continue
        exp = _exp(m["expiry"])
        out[(roots[m["source"]], exp, float(m["strike"]), m["cp"])] = {
            "oi": float(m["oi"] or 0.0),
            "iv": m["iv"],
            "gamma": m["gamma"],
        }
    return out


def _iv(x) -> float | None:  # noqa: ANN001
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v <= 0:
        return None
    return v / 100.0 if v > 3.0 else v


def close_ivs(session: Session, d: date) -> tuple[dict[tuple, float], str | None]:
    """Each contract's CLOSING IV (decimal) for session d, keyed (root, expiry, strike, cp), and where it came from:
    "close" (convex_eod 16:00) -> "optionsdata close" (od_full) -> "next 08:35 (pre-open marks)" (only before 11/23,
    when the closing book was not stored yet). ({}, None) when none has the day."""
    for sources, label in ((EOD_SOURCES, "close"), (OD_SOURCES, "optionsdata close")):
        out = {}
        for r in _src_rows(session, d, sources):
            m = r._mapping
            v = _iv(m["iv"])
            if v is not None and m["cp"] in ("C", "P") and m["expiry"] is not None:
                out[(sources[m["source"]], _exp(m["expiry"]), float(m["strike"]), m["cp"])] = v
        if len(out) >= MIN_IV_ROWS:
            return out, label
    for k in range(1, 6):
        rows = _src_rows(session, d + timedelta(days=k), BOOK_SOURCES)
        out = {}
        for r in rows:
            m = r._mapping
            v = _iv(m["iv"])
            if v is not None and m["cp"] in ("C", "P") and m["expiry"] is not None:
                out[(BOOK_SOURCES[m["source"]], _exp(m["expiry"]), float(m["strike"]), m["cp"])] = v
        if len(out) >= MIN_IV_ROWS:
            return out, "next 08:35 (pre-open marks)"
    return {}, None


def spot_on(session: Session, d: date) -> float | None:
    for q in (
        "SELECT spot FROM oi_chain_daily WHERE symbol = 'SPX' AND ts >= :d AND ts < :d1 AND spot IS NOT NULL "
        "ORDER BY ts DESC LIMIT 1",
        "SELECT close FROM equity_bars WHERE symbol IN ('SPX', '^SPX', '^GSPC') AND date <= :d "
        "ORDER BY date DESC LIMIT 1",
    ):
        try:
            v = session.execute(text(q), {"d": d, "d1": d + timedelta(days=1)}).scalar()
        except Exception:
            session.rollback()
            continue
        if v:
            return float(v)
    return None


_CLOSE_SQL = (
    "SELECT close FROM quotes_daily WHERE symbol = 'SPX' AND date = :d AND close IS NOT NULL",
    "BARS",   # 2026-12-13: last SPX 1-min bar of d up to the close, from prices.minute_bars (house source order)
    "SELECT spot FROM oi_chain_daily WHERE symbol = 'SPX' AND ts >= :d AND ts < :d1 AND spot IS NOT NULL "
    "ORDER BY ts DESC LIMIT 1",
    "SELECT close FROM equity_bars WHERE symbol IN ('SPX', '^SPX', '^GSPC') AND date = :d AND close IS NOT NULL",
)


def close_on(session: Session, d: date) -> float | None:
    """SPX close of session ``d``. 2026-12-07 (X-harvest 1.1): the book row of session d is the position at d's CLOSE,
    so its gamma is worked out at d's close. 2026-12-11 FIX: every source must be dated d itself - the old fallback
    (``spot_on``: equity_bars ``date <= d``) took 12/09's 7,258 for the 12/10 row when the 08:39 run came before
    12/10's daily rows landed (12/10 closed 7,046.57). Order: quotes_daily, the last SPX 1-minute bar of d, the
    oi_chain_daily spot of d, equity_bars of d. None when d has no close anywhere yet (the next morning's run, which
    redoes the newest 3 sessions, prices it)."""
    args = {"d": d, "d1": d + timedelta(days=1), "dc": datetime.combine(d, time(16, 0, 59))}
    for q in _CLOSE_SQL:
        try:
            if q == "BARS":
                from trading_intel.market.prices import minute_bars

                bb = minute_bars(session, "SPX", datetime.combine(d, time(0)), args["dc"], inclusive_end=True)
                bb = [b for b in bb if b["close"] is not None]
                v = bb[-1]["close"] if bb else None
            else:
                v = session.execute(text(q), args).scalar()
        except Exception:
            session.rollback()
            continue
        if v:
            return float(v)
    return None


def atm_iv(book: dict[tuple, dict], spot: float | None) -> dict[tuple, float]:
    """{(root, expiry): ATM IV} = mean C/P IV at the strike nearest spot."""
    if not spot:
        return {}
    best: dict[tuple, tuple[float, list]] = {}
    for (root, exp, k, _cp), v in book.items():
        if v.get("iv") is None:
            continue
        key, dist = (root, exp), abs(k - spot)
        cur = best.get(key)
        if cur is None or dist < cur[0]:
            best[key] = (dist, [v["iv"]])
        elif dist == cur[0]:
            cur[1].append(v["iv"])
    return {k: sum(ivs) / len(ivs) for k, (_d, ivs) in best.items()}


def _case_weight() -> str:
    parts = " ".join(f"WHEN '{k}' THEN {w}" for k, w in QUOTE_WEIGHT.items())
    return f"CASE quote_loc {parts} ELSE 0.5 END"


def load_tape(session: Session, d: date) -> dict[tuple, dict]:
    """Single-leg customer flow of session d per contract: quote-weighted buy / sell, prints, clips (100-1,000 lots).
    Spread legs (counted via pos_packages) and financing / box prints are left out."""
    q = text(f"""
SELECT root, expiry, strike, cp,
       sum(CASE WHEN side = 'buy' THEN size * {_case_weight()} ELSE 0 END) AS buy,
       sum(CASE WHEN side = 'sell' THEN size * {_case_weight()} ELSE 0 END) AS sell,
       count(*) AS prints,
       sum(CASE WHEN size BETWEEN 100 AND 1000 THEN 1 ELSE 0 END) AS clips,
       sum(size * price * 100) AS premium
  FROM tas_prints
 WHERE trade_date = :d AND root IN ('SPX', 'SPXW') AND cp IN ('C', 'P')
   AND (spread_leg IS NULL OR spread_leg = false) AND (is_financing IS NULL OR is_financing = false)
 GROUP BY root, expiry, strike, cp""")
    out = {}
    for r in session.execute(q, {"d": d}):
        m = r._mapping
        if m["expiry"] is None or m["strike"] is None:
            continue
        exp = (
            m["expiry"]
            if isinstance(m["expiry"], date)
            else date.fromisoformat(str(m["expiry"])[:10])
        )
        out[(m["root"], exp, float(m["strike"]), m["cp"])] = {
            "buy": float(m["buy"] or 0),
            "sell": float(m["sell"] or 0),
            "prints": int(m["prints"] or 0),
            "clips": int(m["clips"] or 0),
            "premium": float(m["premium"] or 0),
        }
    return out


def load_packages(session: Session, d: date) -> list[dict]:
    q = text(
        "SELECT pkg_key, structure, cp, dear_root, dear_expiry, dear_strike, cheap_root, cheap_expiry, "
        "cheap_strike, lots, net, side, action FROM pos_packages WHERE symbol = 'SPX' AND trade_date = :d "
        "AND (source IS NULL OR source NOT IN ('structure', 'repeat'))"  # repeat = habit rows (2026-12-22), no side
    )
    try:
        rows = [dict(r._mapping) for r in session.execute(q, {"d": d})]
    except Exception:
        session.rollback()
        return []
    for r in rows:
        for k in ("dear_expiry", "cheap_expiry"):
            if r[k] is not None and not isinstance(r[k], date):
                r[k] = date.fromisoformat(str(r[k])[:10])
    return rows


def package_legs(pkgs: list[dict]) -> dict[tuple, list[float]]:
    """{contract: [customer bought, customer sold]} from package legs (dear leg = side, cheap leg = opposite).
    Ratio packages ('ratio1x2') carry the cheap leg at lots x ratio (2026-11-23)."""
    from trading_intel.positions.packages import ratio_of

    out: dict[tuple, list[float]] = {}
    for p in pkgs:
        s, lots = int(p["side"] or 0), float(p["lots"] or 0)
        if not s or not lots:
            continue
        r = ratio_of(p.get("structure"))
        for key, sign, n in (
            ((p["dear_root"], p["dear_expiry"], float(p["dear_strike"]), p["cp"]), s, lots),
            ((p["cheap_root"], p["cheap_expiry"], float(p["cheap_strike"]), p["cp"]), -s, lots * r),
        ):
            a = out.setdefault(key, [0.0, 0.0])
            a[0 if sign > 0 else 1] += n
    return out


def big_0dte_prints(session: Session, d: date, min_size: int = 1000) -> list[dict]:
    q = text(
        "SELECT ts, root, expiry, strike, cp, side, price, size FROM tas_prints WHERE trade_date = :d "
        "AND expiry = :d AND root IN ('SPX', 'SPXW') AND size >= :n "
        "AND (is_financing IS NULL OR is_financing = false)"
    )
    return [dict(r._mapping) for r in session.execute(q, {"d": d, "n": min_size})]


def load_state(session: Session, before: date) -> tuple[date | None, dict[tuple, dict]]:
    """The newest stored book row per contract strictly before ``before`` (the state to continue from)."""
    last = session.execute(
        text("SELECT max(date) FROM pos_book_daily WHERE date < :d"), {"d": before}
    ).scalar()
    if last is None:
        return None, {}
    if not isinstance(last, date):
        last = date.fromisoformat(str(last)[:10])
    q = text(
        "SELECT root, expiry, strike, cp, oi, cust_pos, known, seed_oi, gamma, player_slug FROM pos_book_daily "
        "WHERE date = :d"
    )
    out = {}
    for r in session.execute(q, {"d": last}):
        m = r._mapping
        exp = (
            m["expiry"]
            if isinstance(m["expiry"], date)
            else date.fromisoformat(str(m["expiry"])[:10])
        )
        out[(m["root"], exp, float(m["strike"]), m["cp"])] = dict(m)
    return last, out
