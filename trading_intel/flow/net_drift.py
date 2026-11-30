"""Intraday net drift (created 2026-11-25).

Net drift = running signed option premium through the session, calls and puts apart: aggressor-buy notional
minus aggressor-sell notional, cumulative by minute, with the underlying on the same clock (the Unusual Whales
"Net Drift (Premium)" view). Default scope = same-day expiry, OTM at the print's own spot, financing prints out.

Read on 11/25 (UW vs ours, 09:30-10:29, 0DTE OTM, $M): QQQ calls +5.65 / +4.44, puts -4.27 / -3.21 (match);
SPX puts -3.40 / -4.33 (match), SPX calls +4.85 / -0.63 (sign differs, not the $5k floor - open). So treat SPX
calls with care until scored. Doc: claude/netdrift-strike-candles-20261125.md.

Divergence (descriptor, rule 4): over the last ``window`` minutes spot fell while call drift rose and put drift
fell -> "bull_div"; spot rose while call drift fell and put drift rose -> "bear_div".

Owner tables only: ``tas_prints`` (the tape) and ``flowchart_15s`` (Convex's own value_call_bs / value_put_bs,
shown as a second line when banked). Nothing stored - computed on read (DB rule: one truth).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from trading_intel.flow.roots import root_family
from trading_intel.positions.packages import to_et

DIV_WINDOW = 30  # minutes
DIV_MIN_USD = 1_000_000.0  # each drift leg must move at least this much inside the window
RTH = (time(9, 30), time(16, 15))  # the tape also holds GTH / pre / post prints filed to this session


def _side_sign(side: str | None) -> int:
    s = (side or "").lower()
    return 1 if s == "buy" else -1 if s == "sell" else 0


def build_series(prints: Iterable[dict], *, otm_only: bool = True) -> list[dict]:
    """Per-minute rows from prints (dicts: ts ET, cp, strike, side, notional, size, spot), oldest first.

    Row: minute "HH:MM", spot (last print spot in the minute), call / put = cumulative signed $ so far,
    call_min / put_min = that minute's signed $, net_contracts = bullish contracts that minute
    (calls bought - calls sold - puts bought + puts sold).
    """
    rows: list[dict] = []
    cur: dict | None = None
    cc = pc = 0.0
    for p in sorted(prints, key=lambda r: r["ts"]):
        sg = _side_sign(p.get("side"))
        cp = (p.get("cp") or "").upper()
        k, spot = p.get("strike"), p.get("spot")
        if cp not in ("C", "P"):
            continue
        if otm_only and (k is None or spot is None or (cp == "C" and k <= spot) or (cp == "P" and k >= spot)):
            continue
        m = f"{p['ts']:%H:%M}"
        if cur is None or cur["minute"] != m:
            cur = {"minute": m, "spot": None, "call": cc, "put": pc, "call_min": 0.0, "put_min": 0.0,
                   "net_contracts": 0}
            rows.append(cur)
        usd = sg * float(p.get("notional") or 0.0)
        n = sg * int(p.get("size") or 0)
        if cp == "C":
            cc += usd
            cur["call_min"] += usd
            cur["net_contracts"] += n
        else:
            pc += usd
            cur["put_min"] += usd
            cur["net_contracts"] -= n
        cur["call"], cur["put"] = cc, pc
        if spot:
            cur["spot"] = float(spot)
    last_spot = None
    for r in rows:  # carry spot forward through minutes with no spot
        r["spot"] = r["spot"] if r["spot"] is not None else last_spot
        last_spot = r["spot"]
    return rows


def _minutes(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


def divergences(rows: list[dict], *, window: int = DIV_WINDOW, min_usd: float = DIV_MIN_USD) -> list[dict]:
    """Minutes where a divergence STARTS (not repeated while it lasts)."""
    out: list[dict] = []
    active: str | None = None
    j = 0
    for i, r in enumerate(rows):
        t = _minutes(r["minute"])
        while j < i and _minutes(rows[j]["minute"]) < t - window:
            j += 1
        a = rows[j]
        kind = None
        if r["spot"] is not None and a["spot"] is not None and i > j:
            ds, dc, dp = r["spot"] - a["spot"], r["call"] - a["call"], r["put"] - a["put"]
            if ds < 0 and dc >= min_usd and dp <= -min_usd:
                kind = "bull_div"
            elif ds > 0 and dc <= -min_usd and dp >= min_usd:
                kind = "bear_div"
        if kind and kind != active:
            out.append({"minute": r["minute"], "kind": kind, "spot": r["spot"],
                        "call_chg": round(r["call"] - a["call"]), "put_chg": round(r["put"] - a["put"])})
        active = kind
    return out


def load_prints(
    session: Session, symbol: str, day: date, *, expiry: str = "0dte", rth_only: bool = True
) -> list[dict]:
    roots = root_family(symbol)
    sql = (
        "SELECT ts, cp, strike, side, notional, size, spot FROM tas_prints "
        "WHERE trade_date = :d AND root IN :roots AND coalesce(is_financing, false) = false"
    )
    if expiry == "0dte":
        sql += " AND expiry = :d"
    q = text(sql).bindparams(bindparam("roots", expanding=True))
    out = []
    for ts, cp, k, side, notional, size, spot in session.execute(q, {"d": day, "roots": list(roots)}):
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        et = to_et(ts, day)
        if rth_only and (et.date() != day or not RTH[0] <= et.time() <= RTH[1]):
            continue
        out.append({"ts": et, "cp": cp, "strike": k, "side": side, "notional": notional,
                    "size": size, "spot": spot})
    return out


def load_convex(session: Session, symbol: str, day: date) -> list[dict]:
    """Convex flowchart value_call_bs / value_put_bs (its own buy-minus-sell premium) by minute, if banked."""
    q = text(
        "SELECT ts, value_call_bs, value_put_bs FROM flowchart_15s WHERE symbol = :s AND trade_date = :d "
        "ORDER BY ts"
    )
    rows: dict[str, dict] = {}
    for ts, vc, vp in session.execute(q, {"s": symbol.upper(), "d": day}):
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        rows[f"{ts:%H:%M}"] = {"minute": f"{ts:%H:%M}", "call": vc, "put": vp}
    return list(rows.values())


def _at(rows: list[dict], until: str | None) -> dict | None:
    pick = None
    for r in rows:
        if until and r["minute"] > until:
            break
        pick = r
    return pick


def net_drift(
    session: Session,
    symbol: str = "SPX",
    day: date | None = None,
    *,
    expiry: str = "0dte",
    otm_only: bool = True,
    until: str | None = None,
) -> dict:
    """Series + summary for one symbol-day. ``until`` = "HH:MM" ET cut-off for the summary (series is full)."""
    from trading_intel.timeutils import eastern_today

    day = day or eastern_today()
    rows = build_series(load_prints(session, symbol, day, expiry=expiry), otm_only=otm_only)
    try:
        convex = load_convex(session, symbol, day)
    except Exception:  # noqa: BLE001 - second source is optional
        convex = []
    last = _at(rows, until)
    out = {
        "symbol": symbol.upper(),
        "date": day.isoformat(),
        "scope": {"expiry": expiry, "otm_only": otm_only, "roots": list(root_family(symbol))},
        "found": bool(rows),
        "until": until or (rows[-1]["minute"] if rows else None),
        "calls_usd": round(last["call"]) if last else 0,
        "puts_usd": round(last["put"]) if last else 0,
        "spot": last["spot"] if last else None,
        "lean": None,
        "divergences": divergences([r for r in rows if not until or r["minute"] <= until]),
        "series": rows,
        "convex": convex,
        "note": "aggressor buy - sell notional; descriptor only. SPX calls differed in sign from UW on 11/25.",
    }
    if last:
        bull = last["call"] - last["put"]
        out["lean"] = "bullish" if bull > 1e6 else "bearish" if bull < -1e6 else "balanced"
    return out
