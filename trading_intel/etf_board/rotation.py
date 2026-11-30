"""Hidden rotation read for the ETF board (2026-11-23). Pure functions, tested in tests/etf_board/test_rotation.py.

[stated] Mithil 2026-11-23: the board is "to detect hidden rotation. Skew IV RV RS momentum, combined technical +
option + vol. volume flow".

Price side (technical): relative-rotation position vs SPY from daily closes -
  rs_ratio = 100 x (ETF / SPY) / its own 50-session average      (> 100 = stronger than the market lately)
  rs_mom   = 100 x rs_ratio / rs_ratio 10 sessions ago            (> 100 = getting stronger)
  quadrant: leading (>=100, >=100) / weakening (>=100, <100) / lagging (<100, <=100) / improving (<100, >100).
Three "under the surface" legs, each +1 (money / options leaning IN), -1 (leaning OUT) or 0 (no lean / no data):
  flow  - Buying | Selling $ today (BSR) and the 10-session build-up agree in sign
  vol   - ATM IV change over 5 sessions: falling >= 0.5 pt with IV not above realized = calm buying (+1);
          rising >= 0.5 pt = protection being paid for (-1)
  skew  - 25-delta put minus call IV (30d) change over ~5 sessions: down >= 0.5 pt = upside being bid (+1),
          up >= 0.5 pt = puts being bid (-1)
  breadth - (stock ETFs only, added 11/23) the holdings: 50-day MA slope breadth turning up / down over 10 sessions
          and whether recent breakouts are holding (etf_board/components.py)
Read: price says one thing, the legs say the other = HIDDEN.
  quiet buying  - lagging / improving AND >= 2 legs in (no leg out)
  quiet selling - leading / weakening AND >= 2 legs out (no leg in)
  confirmed in  - leading / improving AND >= 2 legs in
  confirmed out - lagging / weakening AND >= 2 legs out
  mixed         - anything else
Descriptor only (rule 4): no signal, nothing written to ``signals``; not scored yet.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

RS_AVG = 50
RS_MOM = 10
TAIL = (10, 8, 6, 4, 2, 0)  # sessions back for the chart tail (oldest first)
MOVE_PT = 0.5  # IV / skew change in vol points that counts as a lean

QUADRANTS = ("leading", "weakening", "lagging", "improving")
READS = {
    "quiet buying": "Price still behind the market, but money and options lean in - possible rotation INTO it.",
    "quiet selling": "Price still ahead of the market, but money and options lean out - possible rotation OUT of it.",
    "confirmed in": "Price and the money / options agree: rotating in.",
    "confirmed out": "Price and the money / options agree: rotating out.",
    "mixed": "No clear rotation - price and the money / options do not line up.",
}


def rs_series(closes: Sequence[float], ref: Sequence[float]) -> list[float | None]:
    """(rs_ratio, rs_mom) inputs: the ratio line ETF / SPY on aligned closes."""
    return [c / r if c and r else None for c, r in zip(closes, ref, strict=True)]


def _ratio_at(rs: Sequence[float | None], i: int) -> float | None:
    if i < RS_AVG - 1:
        return None
    win = [x for x in rs[i - RS_AVG + 1 : i + 1] if x is not None]
    if len(win) < RS_AVG * 0.8 or rs[i] is None:
        return None
    return 100 * rs[i] / (sum(win) / len(win))


def rrg(rs: Sequence[float | None]) -> dict:
    """rs_ratio / rs_mom now + the tail points (oldest first). Needs RS_AVG + RS_MOM + 10 sessions."""
    n = len(rs)
    out: dict = {"rs_ratio": None, "rs_mom": None, "quadrant": None, "tail": []}
    for back in TAIL:
        i = n - 1 - back
        a, b = _ratio_at(rs, i), _ratio_at(rs, i - RS_MOM)
        if a is None or b is None:
            continue
        out["tail"].append([round(a, 2), round(100 * a / b, 2)])
    if out["tail"] and TAIL[-1] == 0 and _ratio_at(rs, n - 1) is not None:
        out["rs_ratio"], out["rs_mom"] = out["tail"][-1]
        out["quadrant"] = quadrant(out["rs_ratio"], out["rs_mom"])
    return out


def quadrant(ratio: float, mom: float) -> str:
    # a steady drift keeps the ratio flat (mom exactly 100): a steady leader stays leading, a steady laggard lagging
    if ratio >= 100:
        return "leading" if mom >= 100 else "weakening"
    return "improving" if mom > 100 else "lagging"


def rel_ret(closes: Sequence[float], ref: Sequence[float], n: int = 20) -> float | None:
    """ETF return minus SPY return over n sessions (fraction)."""
    if len(closes) <= n or not closes[-n - 1] or not ref[-n - 1]:
        return None
    return (closes[-1] / closes[-n - 1] - 1) - (ref[-1] / ref[-n - 1] - 1)


def _sign(x: float | None, cut: float) -> int:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return 0
    return 1 if x >= cut else -1 if x <= -cut else 0


def legs(row: dict, skew_now: float | None, skew_then: float | None) -> dict:
    """flow / vol / skew legs (+1 in, -1 out, 0 none) from a board row + the compass skew25 pair, plus the
    component-breadth leg (etf_board/components.py) when the row has one (ETFs that hold stocks)."""
    b, bld = row.get("bsr"), row.get("building")
    flow = 0
    if b is not None and bld is not None and (b > 0) == (bld > 0) and b != 0 and bld != 0:
        flow = 1 if b > 0 else -1
    vol = 0
    d_iv = row.get("iv_chg_5d")  # vol points
    if d_iv is not None:
        iv = row.get("iv")
        rv = row.get("price_vol")  # daily % sigma (20d)
        iv_pct = iv * 100 if iv is not None and abs(iv) < 3 else iv
        rv_ann = rv * math.sqrt(252) if rv is not None else None
        if d_iv <= -MOVE_PT and (iv_pct is None or rv_ann is None or iv_pct <= rv_ann * 1.25):
            vol = 1
        elif d_iv >= MOVE_PT:
            vol = -1
    skew = 0
    if skew_now is not None and skew_then is not None:
        d = (skew_now - skew_then) * (100 if abs(skew_now) < 1 and abs(skew_then) < 1 else 1)
        skew = -_sign(d, MOVE_PT)
    out = {"flow": flow, "vol": vol, "skew": skew}
    if row.get("cb_leg") is not None:
        out["breadth"] = int(row["cb_leg"])
    return out


def read(quad: str | None, lg: dict) -> str:
    ins = sum(1 for v in lg.values() if v > 0)
    outs = sum(1 for v in lg.values() if v < 0)
    if quad in ("lagging", "improving") and ins >= 2 and outs == 0:
        return "quiet buying"
    if quad in ("leading", "weakening") and outs >= 2 and ins == 0:
        return "quiet selling"
    if quad in ("leading", "improving") and ins >= 2:
        return "confirmed in"
    if quad in ("lagging", "weakening") and outs >= 2:
        return "confirmed out"
    return "mixed"


def score(lg: dict, quad: str | None) -> int:
    """-5..+5 for sorting: the legs (3, or 4 with breadth) + 1 when RS is leading / improving, -1 lagging / weakening."""
    s = sum(lg.values())
    if quad in ("leading", "improving"):
        s += 1
    elif quad in ("lagging", "weakening"):
        s -= 1
    return s


# ---------------------------------------------------------------- paper track (2026-11-23)
HORIZONS = (5, 10, 20)
LEAN = {"quiet buying": 1, "confirmed in": 1, "quiet selling": -1, "confirmed out": -1}


def track(calls: Sequence[tuple], closes: dict, spy: dict, dates: Sequence) -> dict:
    """Score stored calls (date, symbol, read) by the ETF's return minus SPY's over 5 / 10 / 20 sessions.

    ``dates`` = session dates (ascending); ``closes`` {symbol: {date: close}}; ``spy`` {date: close}. A call counts
    at horizon h only once h sessions have passed. "right" = excess return in the read's direction (in-reads up,
    out-reads down vs SPY). "all ETF-days" = every stored call incl. mixed, the base rate to beat."""
    idx = {d: i for i, d in enumerate(dates)}
    out: dict = {}
    for read in (*READS, "all ETF-days"):
        out[read] = {h: {"n": 0, "avg_excess_pct": None, "right_pct": None} for h in HORIZONS}
    acc: dict = {(r, h): [] for r in out for h in HORIZONS}
    for d, sym, read in calls:
        i = idx.get(d)
        c = closes.get(sym) or {}
        if i is None or read not in READS or d not in c or d not in spy:
            continue
        for h in HORIZONS:
            if i + h >= len(dates):
                continue
            e = dates[i + h]
            if e not in c or e not in spy or not c[d] or not spy[d]:
                continue
            ex = (c[e] / c[d] - 1) - (spy[e] / spy[d] - 1)
            acc[(read, h)].append(ex)
            acc[("all ETF-days", h)].append(ex)
    for (read, h), xs in acc.items():
        if not xs:
            continue
        lean = LEAN.get(read, 1)
        out[read][h] = {"n": len(xs), "avg_excess_pct": round(100 * sum(xs) / len(xs), 2),
                        "right_pct": round(100 * sum(1 for x in xs if x * lean > 0) / len(xs), 1)}
    return out
