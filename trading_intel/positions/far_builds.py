"""Far-dated builds - created 2026-12-15. Record + flag, never sign.

Why (Mithil 12/15, VolSignals Exhibit 1 "Upside bought far out in time, week of Dec 7": June-27 calls 13-25% OTM
~29k + Jan/Feb call spreads ~21.7k): the full chain held every one of those trades, but nothing pointed at them.
The signed book (pos_book) stops at the 08:35 book's last expiry (~130 days), the tape missed whole far-dated legs
(Jan-15 8600C 4.2k, Jan-8 8300C 2.2k, Feb-26 8600C 4.25k: 0 lots on our tape, all in the chain's day volume), and
get_oi_changes only showed the newest session. Test record: project doc claude/far-upside-catch-test-20261215.md.

Read-time only (CLAUDE.md rule 8 - no new table, nothing copied). Per SPX contract and session T:
    volume, Convex buy / sell   oi_chain_eod row dated T (source cvx_full PM / cvx_full_set AM; its OI = T-1 close)
    OI made by T                OI of the next chain day's row - OI of T's row (None until that pull lands)
    tape lots / buy / sell      tas_prints of T (root SPX = AM, SPXW = PM), biggest single print
    ledger position             pos_full_ledger after T (running Convex net)
Flags (days to expiry >= FAR_DTE):
    upside      call >= OTM above the close that ADDED >= MIN_OI_ADD open interest
    far_put     put  >= OTM below the close that added >= MIN_OI_ADD
    block_open  any contract that traded >= BLOCK_VOL and opened >= BLOCK_OPEN_SHARE of it
    pending     the newest session: volume >= MIN_OI_ADD in a far upside call, OI not known yet
Sides are NOT signed here. Convex and the tape give the aggressor side; on far-dated blocks that is not who started
the trade (VolSignals check 11/23-12/09: June-27 9500C / 9000C / 8475C blocks were the opposite side 3 of 3, while
Jan-15 8000C, Mar-19 8100C, Mar-19 6950P and Sep-17 7000P matched). ``label_check`` keeps that score live.
Descriptors only (rule 4).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

FAR_DTE = 30
OTM = 0.07
MIN_OI_ADD = 2_000
BLOCK_VOL = 1_000
BLOCK_OPEN_SHARE = 0.5
PAIR_TOL = 0.15  # two legs of one expiry whose OI adds differ by <= 15% -> "possible spread"
FIN_TOL = 0.25  # call + put at one strike opening within 25% of each other -> financing (box / conversion)
LABEL_MIN_DTE = 120  # VS labels this far out are outside pos_book; score them on pos_full_ledger
SIDE_NOTE = (
    "Unsigned. Convex buy/sell and tape sides are the aggressor, not who started the trade; on far-dated "
    "blocks they were the opposite of VolSignals 3 of 3 times (June-27 calls) - see label_check."
)

_CHAIN = """
SELECT source, expiry, strike, cp, oi, volume, vol_buy, vol_sell
  FROM oi_chain_eod
 WHERE symbol = 'SPX' AND source IN ('cvx_full', 'cvx_full_set') AND ts >= :d AND ts < :d1
   AND expiry >= :emin
"""
_TAPE = """
SELECT root, expiry, strike, cp, sum(size), sum(CASE WHEN side = 'buy' THEN size ELSE 0 END),
       sum(CASE WHEN side = 'sell' THEN size ELSE 0 END), max(size)
  FROM tas_prints
 WHERE trade_date = :d AND root IN ('SPX', 'SPXW') AND expiry >= :emin
 GROUP BY root, expiry, strike, cp
"""
_LEDGER = """
SELECT settle, expiry, strike, cp, pos FROM pos_full_ledger WHERE trade_date = :d AND expiry >= :emin
"""
_DAYS = """
SELECT DISTINCT ts FROM oi_chain_eod WHERE symbol = 'SPX' AND source = 'cvx_full' AND ts >= :a AND ts < :b
"""


def _d(x: Any) -> date:
    if isinstance(x, datetime):
        return x.date()
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def _settle(src: str) -> str:
    return "AM" if src.endswith("_set") else "PM"


def chain_days(session: Session, around: date, span: int = 10) -> list[date]:
    """Full-chain days within +-span calendar days of ``around``, sorted."""
    a = datetime.combine(around - timedelta(days=span), datetime.min.time())
    b = datetime.combine(around + timedelta(days=span + 1), datetime.min.time())
    return sorted({_d(t) for (t,) in session.execute(text(_DAYS), {"a": a, "b": b})})


def newest_day(session: Session) -> date | None:
    v = session.execute(
        text("SELECT max(ts) FROM oi_chain_eod WHERE symbol = 'SPX' AND source = 'cvx_full'")
    ).scalar()
    return None if v is None else _d(v)


def _chain(session: Session, d: date, emin: date) -> dict[tuple, dict]:
    t0 = datetime.combine(d, datetime.min.time())
    out: dict[tuple, dict] = {}
    args = {"d": t0, "d1": t0 + timedelta(days=1), "emin": emin}
    for src, exp, k, cp, oi, vol, vb, vs in session.execute(text(_CHAIN), args):
        key = (_settle(src), _d(exp), float(k), str(cp).upper()[:1])
        row = {"oi": oi, "vol": float(vol or 0), "vb": float(vb or 0), "vs": float(vs or 0)}
        old = out.get(key)  # duplicate rows per contract: keep the one carrying the volume split
        if old is None or (row["vb"] + row["vs"], row["vol"]) > (old["vb"] + old["vs"], old["vol"]):
            out[key] = row
    return out


def _tape(session: Session, d: date, emin: date) -> dict[tuple, dict]:
    out: dict[tuple, dict] = {}
    try:
        rows = session.execute(text(_TAPE), {"d": d, "emin": emin}).all()
    except Exception:
        session.rollback()
        return out
    for root, exp, k, cp, s, b, sl, mx in rows:
        key = ("AM" if root == "SPX" else "PM", _d(exp), float(k), str(cp).upper()[:1])
        out[key] = {"lots": float(s or 0), "buy": float(b or 0), "sell": float(sl or 0),
                    "max": float(mx or 0)}
    return out


def _ledger(session: Session, d: date, emin: date) -> dict[tuple, float]:
    try:
        rows = session.execute(text(_LEDGER), {"d": d, "emin": emin}).all()
    except Exception:
        session.rollback()
        return {}
    return {(s, _d(e), float(k), c): float(p or 0) for s, e, k, c, p in rows}


def _spot(session: Session, d: date) -> float | None:
    from trading_intel.positions.book_data import close_on

    try:
        return close_on(session, d)
    except Exception:
        session.rollback()
        return None


def classify(
    day: date,
    spot: float,
    chain: dict[tuple, dict],
    chain_next: dict[tuple, dict] | None,
    tape: dict[tuple, dict],
    ledger: dict[tuple, float],
) -> dict[str, list[dict]]:
    """Pure. ``chain_next`` = the next chain day's rows (None = OI made by ``day`` not known yet)."""
    out: dict[str, list[dict]] = {"upside": [], "far_put": [], "block_open": [], "pending": []}
    for key, r in chain.items():
        settle, exp, k, cp = key
        dte = (exp - day).days
        if dte < FAR_DTE:
            continue
        oi0 = r["oi"]
        add = None
        if chain_next is not None:
            nxt = chain_next.get(key)
            if nxt is None:  # contract missing from the next pull: unknown, not a close
                continue
            add = float(nxt.get("oi") or 0) - float(oi0 or 0)
        mny = k / spot - 1.0
        up = cp == "C" and mny >= OTM
        dn = cp == "P" and mny <= -OTM
        t = tape.get(key, {"lots": 0.0, "buy": 0.0, "sell": 0.0, "max": 0.0})
        rec = {
            "contract": f"{exp} {k:g}{cp} {settle}",
            "expiry": str(exp),
            "strike": k,
            "cp": cp,
            "settle": settle,
            "dte": dte,
            "pct_from_spot": round(100 * mny, 1),
            "volume": r["vol"],
            "convex_buy_minus_sell": r["vb"] - r["vs"],
            "oi_before": None if oi0 is None else float(oi0),
            "oi_added": add,
            "tape_lots": t["lots"],
            "tape_buy_minus_sell": t["buy"] - t["sell"],
            "tape_seen_pct": round(100 * t["lots"] / r["vol"]) if r["vol"] else None,
            "biggest_print": t["max"],
            "ledger_pos": ledger.get(key),
        }
        if add is None:
            if up and r["vol"] >= MIN_OI_ADD:
                out["pending"].append(rec)
            continue
        if up and add >= MIN_OI_ADD:
            out["upside"].append(rec)
        elif dn and add >= MIN_OI_ADD:
            out["far_put"].append(rec)
        elif r["vol"] >= BLOCK_VOL and add >= BLOCK_OPEN_SHARE * r["vol"]:
            out["block_open"].append(rec)
    out["financing"] = _drop_financing(out)
    for v in out.values():
        v.sort(key=lambda x: -(x["oi_added"] if x["oi_added"] is not None else x["volume"]))
    return out


def _drop_financing(out: dict[str, list[dict]]) -> list[dict]:
    """A call and a put at the same expiry + strike that both opened about the same size (within FIN_TOL) are
    conversion / reversal / box legs (financing, no view): moved out of the flag lists."""
    recs = [r for k in ("upside", "far_put", "block_open") for r in out[k]]
    by = {(r["expiry"], r["settle"], r["strike"], r["cp"]): r for r in recs}
    drop = set()
    for (e, st, k, cp), r in by.items():
        o = by.get((e, st, k, "P" if cp == "C" else "C"))
        x, y = r["oi_added"] or 0.0, (o or {}).get("oi_added") or 0.0
        if o is not None and x > 0 and y > 0 and abs(x - y) <= FIN_TOL * max(x, y):
            drop.add(id(r))
    for k in ("upside", "far_put", "block_open"):
        out[k] = [r for r in out[k] if id(r) not in drop]
    return [r for r in recs if id(r) in drop]


def pairs(recs: list[dict]) -> list[str]:
    """Legs of one expiry + side whose OI adds match within PAIR_TOL -> 'possible spread' text.
    Closest sizes pair first; a leg is used once."""
    cand = []
    for i, a in enumerate(recs):
        for j in range(i + 1, len(recs)):
            b = recs[j]
            if a["expiry"] != b["expiry"] or a["cp"] != b["cp"]:
                continue
            x, y = a["oi_added"] or 0.0, b["oi_added"] or 0.0
            if x > 0 and y > 0 and abs(x - y) <= PAIR_TOL * max(x, y):
                cand.append((abs(x - y) / max(x, y), i, j))
    out, used = [], set()
    for _, i, j in sorted(cand):
        if i in used or j in used:
            continue
        a, b = recs[i], recs[j]
        lo, hi = sorted((a["strike"], b["strike"]))
        out.append(f"{a['expiry']} {lo:g}/{hi:g}{a['cp']} ~{min(a['oi_added'], b['oi_added']):,.0f}")
        used |= {i, j}
    return out


def far_builds(session: Session, day: date | None = None) -> dict[str, Any]:
    """Flags for session ``day`` (default: the newest session whose OI change is known)."""
    newest = newest_day(session)
    if newest is None:
        return {"found": False, "reason": "no SPX full-chain rows"}
    days = chain_days(session, day or newest)
    pending: list[dict] = []
    if day is None:
        day = days[-2] if len(days) >= 2 else days[-1]
        if day != newest:  # the newest session: OI change lands with the next pull
            sp = _spot(session, newest)
            if sp is not None:
                em = newest + timedelta(days=FAR_DTE)
                c = _chain(session, newest, em)
                pending = classify(newest, sp, c, None, _tape(session, newest, em), {})["pending"]
    if day not in days:
        return {"found": False, "reason": f"no SPX full chain on {day}"}
    later = [x for x in days if x > day]
    emin = day + timedelta(days=FAR_DTE)
    spot = _spot(session, day)
    if spot is None:
        return {"found": False, "reason": f"no SPX close for {day}"}
    chain = _chain(session, day, emin)
    nxt = _chain(session, later[0], emin) if later else None
    res = classify(day, spot, chain, nxt, _tape(session, day, emin), _ledger(session, day, emin))
    res["pending"] = res["pending"] + pending
    return {
        "found": True,
        "session": str(day),
        "pending_session": str(newest) if pending else None,
        "oi_from": str(later[0]) if later else None,
        "spot": spot,
        "rules": {"min_days_to_expiry": FAR_DTE, "otm_pct": 100 * OTM, "min_oi_added": MIN_OI_ADD,
                  "block_volume": BLOCK_VOL, "block_open_share": BLOCK_OPEN_SHARE},
        **{k: v[:40] for k, v in res.items() if k != "financing"},
        "financing_left_out": len(res.get("financing", [])),
        "possible_spreads": pairs(res["upside"] + res["far_put"] + res["block_open"]),
        "unseen_on_tape": [r["contract"] for r in res["upside"] + res["far_put"] + res["block_open"]
                           if (r["tape_seen_pct"] or 0) < 25],
        "side_note": SIDE_NOTE,
    }


def label_check(session: Session) -> list[dict]:
    """VolSignals labels too far out for pos_book, against pos_full_ledger's running Convex net."""
    from trading_intel.positions import labels as LB

    out = []
    for lb in LB.LABELS:
        if (lb.expiry - lb.as_of).days < LABEL_MIN_DTE:
            continue
        q = text("SELECT sum(pos) FROM pos_full_ledger WHERE trade_date = :d AND expiry = :e "
                 "AND strike = :k AND cp = :c")
        try:
            v = session.execute(q, {"d": lb.as_of, "e": lb.expiry, "k": float(lb.strike),
                                    "c": lb.cp}).scalar()
        except Exception:
            session.rollback()
            v = None
        out.append({"as_of": str(lb.as_of), "contract": f"{lb.expiry} {lb.strike:g}{lb.cp}",
                    "volsignals": lb.cust, "ledger_pos": None if v is None else round(float(v)),
                    "same_side": None if v is None or not lb.cust else float(v) * lb.cust > 0})
    return out


def card(res: dict[str, Any]) -> str | None:
    """Plain Telegram text, None when nothing is flagged."""
    if not res.get("found"):
        return None
    up, dn, bo, pe = res["upside"], res["far_put"], res["block_open"], res["pending"]
    if not (up or dn or bo or pe):
        return None

    def line(r: dict) -> str:
        add = r["oi_added"]
        size = f"OI +{add:,.0f}" if add is not None else f"vol {r['volume']:,.0f}"
        seen = r["tape_seen_pct"]
        am = " AM" if r["settle"] == "AM" else ""
        return (f"• {r['expiry']} {r['strike']:g}{r['cp']}{am} ({r['pct_from_spot']:+.0f}%, {r['dte']}d) "
                f"{size} · tape {seen if seen is not None else 0}%")

    lines = [f"<b>Far-dated builds — session {res['session']}</b> (SPX {res['spot']:,.0f})"]
    for title, rows in (("Upside calls", up), ("Far puts", dn), ("Block opens", bo),
                        (f"{res.get('pending_session') or 'Newest'}: OI not in yet", pe)):
        if rows:
            lines.append(f"<b>{title}</b>")
            lines += [line(r) for r in rows[:6]]
    if res.get("possible_spreads"):
        lines.append("Possible spreads: " + "; ".join(res["possible_spreads"][:4]))
    lines.append("Side not signed (aggressor ≠ who started it on far-dated blocks).")
    return "\n".join(lines)
