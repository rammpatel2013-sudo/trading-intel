"""Position-book reads (2026-11-30, X-harvest R2 + R4). Computed on read from owner tables - nothing stored.

R2 quiet builds: strikes where open interest GREW by a lot in a session although no single print was big -
someone building a line in small clips (11/30: the Dec 7,450 calls +2,692 never showed on a big-trade list).
Rule: OI change >= ``QUIET_MIN_OI``, at least one print on our tape, and the largest single print in that contract
that session <= ``QUIET_MAX_PRINT`` lots. OI growth with NO print on our tape is listed apart (``unseen_on_tape``):
on 11/27 three of four hits had no print at all - cheap far-OTM lines under the $5k tape floor.

R4 big lines: the few contracts that carry most of the dealers' SHORT gamma in the position book
(``pos_book_daily``, dealers = minus customers). For each: its share of all dealer short gamma, gamma $ per 1%,
the ES contracts dealers must trade per 1% move because of it, OI and the day's OI change; ``alert`` when its OI
fell >= 10% in the session (a sale of the line = dealers buy back the hedge). VolSignals check 11/27: the
Dec-31 7,250 put = ~30% of dealer short gamma (ours 29%).

Descriptor only (rule 4). Sides come from the position book's own estimate (see positions/book.py) - the
``confidence`` column says how much of each line was measured.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

QUIET_MIN_OI = 1500.0
QUIET_MAX_PRINT = 100
ES_MULT = 50.0
OI_DROP_ALERT = -0.10


def latest_day(session: Session, symbol: str = "SPX", day: date | None = None) -> date | None:
    q = "SELECT max(date) FROM pos_book_daily WHERE symbol = :s" + (" AND date <= :d" if day else "")
    d = session.execute(text(q), {"s": symbol, "d": day}).scalar()
    return date.fromisoformat(d[:10]) if isinstance(d, str) else d


def quiet_builds(session: Session, day: date | None = None, *, symbol: str = "SPX",
                 min_oi: float = QUIET_MIN_OI, max_print: int = QUIET_MAX_PRINT) -> dict:
    day = latest_day(session, symbol, day)
    if day is None:
        return {"found": False, "reason": "no pos_book_daily rows"}
    lines = session.execute(text(
        "SELECT root, expiry, strike, cp, oi, d_oi, tape_buy, tape_sell, cust_pos, confidence, spot "
        "FROM pos_book_daily WHERE symbol = :s AND date = :d AND d_oi >= :m ORDER BY d_oi DESC"),
        {"s": symbol, "d": day, "m": min_oi}).all()
    if not lines:
        return {"found": True, "date": day.isoformat(), "rows": [], "n_checked": 0}
    roots = sorted({r[0] for r in lines})
    q = text("SELECT root, expiry, strike, cp, count(*), max(size), sum(size) FROM tas_prints "
             "WHERE trade_date = :d AND root IN :roots GROUP BY root, expiry, strike, cp"
             ).bindparams(bindparam("roots", expanding=True))
    tape = {(r[0], str(r[1])[:10], float(r[2]), r[3]): (int(r[4]), int(r[5] or 0), int(r[6] or 0))
            for r in session.execute(q, {"d": day, "roots": roots})}
    out: list[dict] = []
    unseen: list[dict] = []   # OI grew but our tape has no print at all (under the $5k floor, or a capture gap)
    for root, exp, k, cp, oi, d_oi, tb, ts, pos, conf, spot in lines:
        n, biggest, vol = tape.get((root, str(exp)[:10], float(k), cp), (0, 0, 0))
        if biggest > max_print:
            continue
        tb, ts = float(tb or 0), float(ts or 0)
        (out if n else unseen).append({
            "root": root, "expiry": str(exp)[:10], "strike": float(k), "cp": cp, "oi": oi, "oi_added": d_oi,
            "prints": n, "biggest_print": biggest, "tape_contracts": vol,
            "tape_side": "bought" if tb > 1.2 * ts and tb else "sold" if ts > 1.2 * tb and ts else "mixed / unseen",
            "customer_position": pos, "measured": conf,
            "pct_from_spot": round((float(k) / spot - 1.0) * 100.0, 2) if spot else None,
        })
    return {"found": True, "date": day.isoformat(), "rule": f"OI +{min_oi:,.0f} or more, no print over {max_print} lots",
            "n_checked": len(lines), "rows": out, "unseen_on_tape": unseen,
            "note": "rows = built in small clips we saw; unseen_on_tape = OI grew with no print on our tape "
                    "(prints under the $5k tape floor, or a capture gap) - not proof of a quiet build"}


def big_lines(session: Session, day: date | None = None, *, symbol: str = "SPX", top: int = 8) -> dict:
    day = latest_day(session, symbol, day)
    if day is None:
        return {"found": False, "reason": "no pos_book_daily rows"}
    rows = session.execute(text(
        "SELECT root, expiry, strike, cp, oi, d_oi, cust_pos, confidence, mm_gamma_usd_1pct, spot, player_slug "
        "FROM pos_book_daily WHERE symbol = :s AND date = :d AND mm_gamma_usd_1pct IS NOT NULL"),
        {"s": symbol, "d": day}).all()
    short = [r for r in rows if r[8] < 0]
    total_short = sum(r[8] for r in short)
    total_long = sum(r[8] for r in rows if r[8] > 0)
    if not short:
        return {"found": True, "date": day.isoformat(), "lines": [], "dealer_short_gamma_usd_1pct": 0.0}
    out = []
    for root, exp, k, cp, oi, d_oi, pos, conf, g, spot, slug in sorted(short, key=lambda r: r[8])[:top]:
        prev = (oi or 0) - (d_oi or 0)
        chg = (d_oi / prev) if prev and d_oi is not None else None
        out.append({
            "root": root, "expiry": str(exp)[:10], "strike": float(k), "cp": cp,
            "share_of_short_gamma_pct": round(g / total_short * 100.0, 1),
            # VolSignals quotes the share of NET dealer gamma; both bases side by side ([stated] 11/30)
            "share_of_net_gamma_pct": (round(g / (total_short + total_long) * 100.0, 1)
                                       if total_short + total_long < 0 else None),
            "dealer_gamma_usd_1pct": g,
            "es_per_1pct": round(g / (spot * ES_MULT)) if spot else None,
            "oi": oi, "oi_change": d_oi, "oi_change_pct": round(chg * 100.0, 1) if chg is not None else None,
            "customer_position": pos, "measured": conf, "player": slug,
            "alert": bool(chg is not None and chg <= OI_DROP_ALERT),
        })
    return {
        "found": True, "date": day.isoformat(),
        "dealer_short_gamma_usd_1pct": total_short, "dealer_long_gamma_usd_1pct": total_long,
        "net_usd_1pct": total_short + total_long,
        "top_share_pct": out[0]["share_of_short_gamma_pct"],
        "top_share_net_pct": out[0]["share_of_net_gamma_pct"], "lines": out,
        "alerts": [f"{x['expiry']} {x['strike']:.0f}{x['cp']} OI {x['oi_change_pct']:+.0f}%" for x in out if x["alert"]],
        "note": "dealers = minus customers in the position book; share_of_short = of all dealer short gamma, "
                "share_of_net = of the net book (None when dealers are net long gamma); es_per_1pct = futures dealers trade per 1% move "
                "(negative = they sell into a fall / buy into a rise is the SHORT-gamma side)",
    }
