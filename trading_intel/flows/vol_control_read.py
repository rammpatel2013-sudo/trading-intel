"""Vol-control read (2026-11-30, McElligott round 2, Q2). Computed on read from daily closes - nothing stored.

What Nomura's vol-control notes quote, on our own closes (checked 11/19: his 1-month RV 23.2 / ours 23.15,
3-month 15.4 / 15.61 - plain close-to-close RV on the prior close):

* RV21 / RV63 and where each sits in its own history (percentile over every day we hold);
* a simple target-vol book: exposure = target / max(RV21, EWMA 0.94, EWMA 0.97), capped at ``W_MAX``;
* "calm month": every day from here moves ``CALM_PCT`` -> RV21 and exposure on each of the next 21 sessions;
* "one shock day": a +-5% close tomorrow -> exposure change (the SAME for +5% and -5%);
* the roll-off clock: every |move| >= 3% day still inside the 21- or 63-session window and the session it
  leaves on. Until the big days leave the 1-month window there is no large vol-control buying.

Lesson from 11/20-11/27 (doc claude/mcelligott-round2-20261130.md): vol control is blind to direction - the
+4.6% day on 11/23 cut leverage as much as a -4.6% day would; exposure fell ~27% into a +5.6% rally week.
Descriptor only (rule 4); AUM / target are assumptions - read the direction and the dates, rank the $.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, timedelta

from trading_intel.timeutils import is_trading_session

TARGET_VOL = 0.10
W_MAX = 1.5
BIG_MOVE = 0.03
CALM_PCT = 0.005   # a "calm" day = a 0.5% move (about 8 vol)
SHOCK = 0.05


def _rets(closes: Sequence[float]) -> list[float]:
    c = [float(x) for x in closes]
    return [math.log(b / a) for a, b in zip(c[:-1], c[1:]) if a > 0 and b > 0]


def rv(rets: Sequence[float], n: int) -> float | None:
    """Close-to-close realized vol of the last ``n`` returns, annualized (sample std, like the notes)."""
    r = list(rets[-n:])
    if len(r) < n:
        return None
    m = sum(r) / n
    return math.sqrt(sum((x - m) ** 2 for x in r) / (n - 1) * 252.0)


def ewma_vol(rets: Sequence[float], lam: float) -> float | None:
    if len(rets) < 21:
        return None
    v = rets[0] ** 2
    for x in rets[1:]:
        v = lam * v + (1.0 - lam) * x * x
    return math.sqrt(v * 252.0)


def exposure(rets: Sequence[float]) -> float | None:
    vols = [v for v in (rv(rets, 21), ewma_vol(rets, 0.94), ewma_vol(rets, 0.97)) if v]
    if not vols:
        return None
    return min(TARGET_VOL / max(vols), W_MAX)


def percentile(rets: Sequence[float], n: int) -> float | None:
    """Share of all past days whose RV(n) was at or below today's."""
    now = rv(rets, n)
    if now is None or len(rets) < n + 60:
        return None
    below = total = 0
    s = sum(rets[:n])
    s2 = sum(x * x for x in rets[:n])
    for i in range(n, len(rets) + 1):
        var = max((s2 - s * s / n) / (n - 1), 0.0)
        total += 1
        below += math.sqrt(var * 252.0) <= now + 1e-12
        if i < len(rets):
            s += rets[i] - rets[i - n]
            s2 += rets[i] ** 2 - rets[i - n] ** 2
    return below / total * 100.0


def sessions_after(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if is_trading_session(d):
            n -= 1
    return d


def big_days(dates: Sequence[date], closes: Sequence[float], *, window: int = 63) -> list[dict]:
    """|close-to-close| >= 3% days still inside the window, with the session each one leaves RV21 / RV63."""
    out = []
    n = len(closes)
    for i in range(max(1, n - window), n):
        move = closes[i] / closes[i - 1] - 1.0
        if abs(move) < BIG_MOVE:
            continue
        age = n - 1 - i   # sessions since that day (0 = today)
        row = {"date": dates[i].isoformat(), "move_pct": round(move * 100.0, 2), "sessions_ago": age,
               "leaves_3m": sessions_after(dates[-1], 63 - age).isoformat()}
        row["leaves_1m"] = sessions_after(dates[-1], 21 - age).isoformat() if age < 21 else None
        out.append(row)
    return out


def calm_path(dates: Sequence[date], closes: Sequence[float], n: int = 21, *,
              aum_usd: float = 350e9) -> list[dict]:
    """Every session from here moves CALM_PCT (alternating sign): RV21, exposure and cumulative flow on each of the
    next ``n`` sessions. 2026-12-04: split out of read() so the flow calendar can run 63 sessions (3-month window);
    read() still uses 21 and its output is unchanged."""
    r = _rets(closes)
    w = exposure(r)
    if w is None:
        return []
    out, path, day = [], list(r), dates[-1]
    for k in range(1, n + 1):
        path.append(CALM_PCT if k % 2 else -CALM_PCT)
        wk = exposure(path)
        day = sessions_after(day, 1)
        out.append({"session": k, "date": day.isoformat(), "rv21": round(rv(path, 21) * 100.0, 2),
                    "exposure": round(wk, 4), "flow_usd": (wk - w) * aum_usd})
    return out


def read(dates: Sequence[date], closes: Sequence[float], *, aum_usd: float = 350e9) -> dict | None:
    c = [float(x) for x in closes]
    if len(c) < 70 or len(dates) != len(c):
        return None
    r = _rets(c)
    rv21, rv63, w = rv(r, 21), rv(r, 63), exposure(r)
    if rv21 is None or w is None:
        return None
    calm = calm_path(dates, c, 21, aum_usd=aum_usd)
    first_buy = next((x for x in calm if x["flow_usd"] > 0.02 * aum_usd), None)
    w_shock = exposure(list(r) + [math.log(1.0 + SHOCK)])
    bigs = big_days(dates, c)
    in_1m = [b for b in bigs if b["leaves_1m"]]
    last_out = max((b["leaves_1m"] for b in in_1m), default=None)
    ups = [b for b in in_1m if b["move_pct"] > 0]
    notes = []
    if in_1m:
        notes.append(f"{len(in_1m)} day(s) of 3%+ still in the 1-month window; the last one leaves on {last_out} - "
                     "no large vol-control buying before then unless days stay very small")
    if ups:
        notes.append("big UP days cut vol-control leverage too (" + ", ".join(
            f"{b['date']} {b['move_pct']:+.1f}%" for b in ups) + ") - a rally on wide ranges is met by selling")
    return {
        "as_of": dates[-1].isoformat(),
        "rv21": round(rv21 * 100.0, 2), "rv63": round(rv63 * 100.0, 2) if rv63 else None,
        "rv21_pctile": _r1(percentile(r, 21)), "rv63_pctile": _r1(percentile(r, 63)),
        "history_from": dates[0].isoformat(), "n_days": len(c),
        "exposure_now": round(w, 4), "target_vol": TARGET_VOL,
        "calm_month": {"daily_move_pct": CALM_PCT * 100.0, "end_exposure": calm[-1]["exposure"],
                       "end_flow_usd": calm[-1]["flow_usd"],
                       "first_meaningful_buy": first_buy and first_buy["date"], "path": calm},
        "one_shock_day": {"move_pct": SHOCK * 100.0, "exposure": round(w_shock, 4),
                          "flow_usd": (w_shock - w) * aum_usd, "same_for_up_and_down": True},
        "big_days": bigs, "last_big_day_leaves_1m": last_out, "notes": notes,
        "caveat": "simple target-vol book (10% target, max of RV21 / EWMA .94 / .97); $ on assumed AUM - rank it",
    }


def _r1(x: float | None) -> float | None:
    return None if x is None else round(x, 1)
