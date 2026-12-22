"""Stock page "GEX and dark pool" chart (2026-12-21): dealer gamma, dark pool volume and share, one stock, day by day.

Mithil 12/21 18:48 shared two Signal Sigma charts (SPY, SMH: Total GEX, dark pool buying volume, dark pools index);
21:14 "Build chart". Rebuilt from our own tables, no new pull, nothing stored:
    GEX    = greeks_snapshots.gex_total x spot^2, the 16:05 closing chain only (source cvforge_bank) = the main table
    volume = FINRA off-exchange short volume;  share = short / total. Dealers who sell to a buyer print short, so a high
             share leans to buying. It is a proxy, not proof (ledger: dark leg alone has no edge).
Band = the middle 90% of the name's own last year: outside it = about 1 day in 10. Needs 60 days. Descriptor (rule 4).
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import text

from trading_intel.timeutils import is_trading_session, session_close

SHOW, YEAR, MIN_BAND = 130, 252, 60


def expiry_days(days: Sequence[date]) -> list[date]:
    """Monthly option expirations inside ``days``: third Friday, or the session before when that Friday is closed."""
    out = []
    for y, m in sorted({(d.year, d.month) for d in days}):
        f = date(y, m, 15) + timedelta(days=(4 - date(y, m, 15).weekday()) % 7)
        while not is_trading_session(f):
            f -= timedelta(days=1)
        if f in days:
            out.append(f)
    return out


def band(xs: Sequence[float]) -> list[float] | None:
    """[5th, 50th, 95th percentile] of the last year, None under 60 days."""
    v = [x for x in xs if x is not None][-YEAR:]
    return [float(q) for q in np.quantile(v, (0.05, 0.5, 0.95))] if len(v) >= MIN_BAND else None


def money(musd: float) -> str:
    a = abs(musd)
    s = f"${a / 1000:.1f}B" if a >= 1000 else f"${a:.0f}M" if a >= 10 else f"${a:.1f}M"
    return ("+" if musd >= 0 else "−") + s


def say(rows: Sequence[list], gb: list | None, sb: list | None, ex: Sequence[date]) -> str:
    """One plain line from the last GEX reading and the last dark pool reading."""
    out = []
    g = [(r[0], r[1]) for r in rows if r[1] is not None]
    if g:
        up, since = g[-1][1] >= 0, g[-1][0]
        for d, v in reversed(g):
            if (v >= 0) != up:
                break
            since = d
        n = sum(1 for d, _ in g if d >= since)
        t = f"GEX {money(g[-1][1])}, {'above' if up else 'below'} zero " + ("for 1 day" if n == 1 else f"for {n} days")
        t += ": moves tend to stay smaller" if up else ": moves tend to get bigger"
        if gb and not gb[0] <= g[-1][1] <= gb[2]:
            t += ", and unusual for this stock"
        out.append(t + ".")
    s = [(r[0], r[3]) for r in rows if r[3] is not None]
    if s and sb:
        d, v = s[-1]
        w = "unusually high" if v > sb[2] else "unusually low" if v < sb[0] else "above normal" if v > sb[1] + .02 else "below normal" if v < sb[1] - .02 else "normal"
        out.append(f"Dark pool buy share {v * 100:.0f}%, {w} (usual {sb[1] * 100:.0f}%).")
        if d in ex:
            out.append("Expiration day: volume is inflated.")
    return " ".join(out)


def payload(gex: dict[date, float], dark: dict[date, tuple[float, float]]) -> dict | None:
    """gex {day: $M per 1% move}, dark {day: (short, total)} -> the page's "gd" block. None with nothing to show."""
    days = sorted(set(gex) | set(dark))
    if not days:
        return None
    share = {d: s / t for d, (s, t) in dark.items() if t}
    gb, sb = band([gex[d] for d in sorted(gex)]), band([share[d] for d in sorted(share)])
    rows = [[d, gex.get(d), dark[d][0] / 1e6 if d in dark else None, share.get(d)] for d in days][-SHOW:]
    ex = expiry_days([r[0] for r in rows])
    sig = lambda v, n: None if v is None else float(f"{v:.{n}g}")  # noqa: E731
    return {"d": [[r[0].isoformat(), sig(r[1], 4), sig(r[2], 4), sig(r[3], 3)] for r in rows], "ng": len(gex), "min": MIN_BAND,
            "gb": [sig(x, 4) for x in gb] if gb else None, "sb": [sig(x, 3) for x in sb] if sb else None,
            "x": [d.isoformat() for d in ex], "say": say(rows, gb, sb, ex)}


def load(session: Any, syms: Sequence[str], day: date) -> dict[str, dict]:  # noqa: ANN401
    """{symbol: gd block} for one chunk of names."""
    since = day - timedelta(days=400)
    p = {"syms": list(syms), "f": datetime.combine(since, datetime.min.time()), "e": datetime.combine(day + timedelta(days=1), datetime.min.time())}
    gex: dict[str, dict] = defaultdict(dict)
    for s, ts, spot, g in session.execute(text(
            "SELECT DISTINCT ON (symbol, ts::date) symbol, ts, spot, gex_total FROM greeks_snapshots WHERE source = 'cvforge_bank' "
            "AND symbol = ANY(:syms) AND ts >= :f AND ts < :e ORDER BY symbol, ts::date, ts DESC"), p):
        t = ts.replace(tzinfo=None)
        if g is not None and spot and t.time() >= session_close(t.date()):   # a midday pull is not a close
            gex[s][t.date()] = g * spot * spot / 1e6
    dark: dict[str, dict] = defaultdict(dict)
    for s, d, sv, tv in session.execute(text(
            "SELECT symbol, date, short_volume, total_volume FROM finra_short_volume WHERE symbol = ANY(:syms) AND date >= :d0 AND date <= :d1"),
            {"syms": list(syms), "d0": since, "d1": day}):
        if sv is not None and tv:
            dark[s][d] = (float(sv), float(tv))
    out = {s: payload(gex.get(s, {}), dark.get(s, {})) for s in syms}
    return {s: v for s, v in out.items() if v}
