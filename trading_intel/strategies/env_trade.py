"""env_trade - created 2026-12-16 (Mithil 11:01 / 11:09 / 11:12 "Build"). Pure maths, no I/O.

Environment first, then one trade type per environment, then a checklist; a branch alerts only after it passes on
REAL 0DTE prices (paper, graded nightly). The 2-year model-priced test (research/env_trades_20261216, doc claude/env-trade-playbook-20261216.md;
bars sorted by time - fixed 12/16 13:40):
  - credit spreads lose in every environment, with the 50%/2x stop AND held to the close (-$24..-$88 a spread);
    on short-gamma days (SqueezeMetrics GEX < 0 at the prior close) much worse (held put spread -$404 vs -$24, 2026)
    because those days move 1.17 expected moves (median) vs 0.62 on long-gamma days;
  - the 1:3 rule search (6,614 rules, picked on 2025, judged on 2026) left ONE coherent family: buy a put debit
    spread when SPX breaks down. R1 = first 15-min close below the first-hour low (10:30-14:00) -> buy the 25-wide
    put spread with the long strike half an expected move below, risk = the debit, target +3x debit, else out 15:45:
    2025 96 days 36% win +$185 a trade (t 2.2); 2026 84 days 33% win +$150 (t 1.6); short-gamma days 2026 7 days
    71% win +$704. The mirror (break above -> call spread) LOSES both years (-$148 / -$109), the every-day put
    spread is flat (-$20 / +$15).
So v1 paper-trades every branch AND R1 on real quotes; R1 is the one rule with a 2-year edge, the rest stay
shadow until they pass PASS_RULE.

Branches (decided before 09:45 from data known then + live gamma at the entry):
  SKIP          Fed decision day (FOMC statement day)
  WAIT          spot within half an expected move of the 0DTE gamma flip (the transition IS the trigger)
  SELL_PREMIUM  long gamma at the prior close AND at spot: put + call credit spread, short strike 1 expected move out
  DIRECTIONAL   short gamma: no premium selling; debit spread in the direction of a first-hour break (10:30-13:00)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

VERSION = "v1-2026-12-16"
SIGNAL = "ENV_TRADE_PAPER"
WIDTH = 25.0
EM_K = 1.0                 # short strike = 1 remaining expected move from spot
COMMISSION = 1.20          # $ per contract per side (IBKR fixed + fees)
# FOMC policy-decision (statement) days. 2027 = the revised schedule of 2026-11-12 (Oct 27 has no decision).
FOMC_DAYS = frozenset({
    "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15", "2027-11-17",
})
# a branch earns alerts when, on real-price paper trades: n >= 30, average > 0 after costs, and the last 3 weekly
# results each beat zero (the regime-model chat's promotion rule), then Mithil says yes.
PASS_RULE = {"min_n": 30, "min_avg": 0.0, "weeks_positive": 3}


def em_points(spot: float, atm_iv: float, mins_to_close: float) -> float:
    """Remaining 1-sigma move to the close, index points (trading-time year, 390 min x 252)."""
    return spot * atm_iv * math.sqrt(max(mins_to_close, 0.0) / (390 * 252))


def environment(day: date, gex_prior_close: float | None, gamma_at_spot: float | None, spot: float,
                flip: float | None, em: float, size: str | None = None, front_ratio: float | None = None) -> dict:
    """Branch + the checklist behind it. ``gex_prior_close`` = SqueezeMetrics GEX ($), ``gamma_at_spot`` = live
    0DTE gamma at spot ($bn per 1%), ``flip`` = live 0DTE gamma flip, ``em`` = remaining expected move (points)."""
    checks = []

    def chk(name: str, ok: bool | None, text: str) -> None:
        checks.append({"name": name, "ok": ok, "text": text})

    fomc = day.isoformat() in FOMC_DAYS
    chk("Not a Fed decision day", not fomc, "Fed decision today - no 0DTE trade" if fomc else "no Fed decision today")
    prior_long = None if gex_prior_close is None else gex_prior_close > 0
    chk("Dealers long gamma at last close", prior_long,
        "unknown" if prior_long is None else ("long gamma at the close (moves damped)" if prior_long
                                              else "short gamma at the close (trend-day odds ~2.5x)"))
    spot_long = None if gamma_at_spot is None else gamma_at_spot > 0
    chk("Dealers long gamma at spot now", spot_long,
        "unknown" if spot_long is None else f"{gamma_at_spot:+.1f} $bn per 1% at spot")
    dist = None if flip is None or not em else abs(spot - flip) / em
    near = dist is not None and dist < 0.5
    chk("Price away from the gamma flip", None if dist is None else not near,
        "flip unknown" if dist is None else f"{abs(spot - flip):.0f} pts from the flip ({dist:.1f} expected moves)")
    calm = None if front_ratio is None else front_ratio <= 1.0
    chk("Front vol calm (VIX9D at or under VIX)", calm,
        "unknown" if front_ratio is None else f"VIX9D / VIX = {front_ratio:.2f}")
    chk("Size read not Large", None if size is None else size != "Large",
        "unknown" if size is None else f"size read {size}")
    if fomc:
        branch, why = "SKIP", "Fed decision day."
    elif near:
        branch, why = "WAIT", "Price is at the gamma flip: wait for it to pick a side, the crossing is the trigger."
    elif prior_long and spot_long:
        branch, why = "SELL_PREMIUM", "Dealers long gamma at the close and at spot: moves get damped, sell premium outside the expected move."
    elif prior_long is False or spot_long is False:
        branch, why = "DIRECTIONAL", "Dealers short gamma: no premium selling. Trade the break of a level in its direction."
    else:
        branch, why = "WAIT", "Gamma unknown."
    return {"version": VERSION, "branch": branch, "why": why, "checks": checks,
            "agree": sum(c["ok"] is True for c in checks), "of": sum(c["ok"] is not None for c in checks)}


def strike(x: float, step: float = 5.0) -> float:
    return step * round(x / step)


def credit_legs(spot: float, em: float, side: str) -> list[tuple[float, str, int]]:
    if side == "put":
        k = strike(spot - EM_K * em)
        return [(k, "P", -1), (k - WIDTH, "P", 1)]
    k = strike(spot + EM_K * em)
    return [(k, "C", -1), (k + WIDTH, "C", 1)]


# rules scored as "allowed" (on test) vs shadow: R1 + the MAP breaks that held up on 12/01-12/15 real quotes
RULES_ON = frozenset({"R1", "M1", "M2", "M2F", "M3", "M7", "M8"})
R1_OFFSET = 0.5           # R1 long strike = half a remaining expected move beyond spot, in the break's direction
R1_TARGET = 3.0           # take profit at +3x the debit paid (risk 1 to make 3); no stop - the debit is the risk


def debit_legs(spot: float, up: bool, em: float = 0.0) -> list[tuple[float, str, int]]:
    """25-wide debit spread in the break's direction, long strike R1_OFFSET expected moves beyond spot."""
    if up:
        a = strike(spot + R1_OFFSET * em)
        return [(a, "C", 1), (a + WIDTH, "C", -1)]
    a = strike(spot - R1_OFFSET * em)
    return [(a, "P", 1), (a - WIDTH, "P", -1)]


def fly_legs(center: float, spot: float, wing: float = 20.0) -> list[tuple[float, str, int]]:
    """Long butterfly (1 / -2 / 1) at ``center``: calls when the centre is at or above spot, puts below."""
    c = strike(center)
    cp = "C" if c >= spot else "P"
    return [(c - wing, cp, 1), (c, cp, -2), (c + wing, cp, 1)]


def fill(legs: Sequence[tuple[float, str, int]], quotes: dict, opening: bool) -> float | None:
    """Cash per 1 lot in index points (+ = we receive). Buy at the ask, sell at the bid. None if a leg is missing."""
    cash = 0.0
    for k, cp, q in legs:
        qt = quotes.get((k, cp))
        if not qt or qt[0] is None or qt[1] is None:
            return None
        bid, ask = qt
        buying = (q > 0) == opening          # opening: buy the longs, sell the shorts; closing: the reverse
        cash += -ask * abs(q) if buying else bid * abs(q)
    return cash


def settle(legs: Sequence[tuple[float, str, int]], close: float) -> float:
    """Cash at expiry (+ = we receive) for the legs we hold."""
    return sum(q * max(0.0, (close - k) if cp == "C" else (k - close)) for k, cp, q in legs)


def dollars(points: float, legs: int, sides: int) -> float:
    return round(100 * points - COMMISSION * legs * sides, 2)


def first_break(bars: Sequence[dict]) -> dict | None:
    """First 15-minute close beyond the first-hour range, between 10:30 and 14:00. ``bars`` carry ts (end time)."""
    fh = [b for b in bars if (b["ts"].hour, b["ts"].minute) <= (10, 30)]
    if not fh:
        return None
    hi, lo = max(b["high"] for b in fh), min(b["low"] for b in fh)
    for b in bars:
        hm = (b["ts"].hour, b["ts"].minute)
        if (10, 30) < hm <= (14, 0) and (b["close"] > hi or b["close"] < lo):
            return {"ts": b["ts"], "up": b["close"] > hi, "spot": b["close"], "hi": hi, "lo": lo, "mid": (hi + lo) / 2}
    return None


def scorecard(trades: Sequence[dict], weeks: Sequence[float] = ()) -> dict:
    """Per-branch running score from paper trades (each {"branch","pnl"}) and the last weekly totals."""
    out: dict = {}
    for b in sorted({t["branch"] for t in trades}):
        p = [t["pnl"] for t in trades if t["branch"] == b and t.get("pnl") is not None]
        if not p:
            continue
        n, avg = len(p), sum(p) / len(p)
        out[b] = {"n": n, "avg": round(avg, 1), "total": round(sum(p), 1), "win": round(100 * sum(x > 0 for x in p) / n),
                  "worst": round(min(p), 1),
                  "passes": n >= PASS_RULE["min_n"] and avg > PASS_RULE["min_avg"]}
    return out
