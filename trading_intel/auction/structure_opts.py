"""What SPX options did with the session - created 2026-12-11 (split from structure.py). Pure, no I/O.

Snapshots = SPX oi_chain_eod rows: 'am' = 08:35 (convex_am), 'eod' = after the close (convex_eod), per session.
For the next two monthly (third-Friday) expiries: fixed-strike IV at the strike under the new POC and the change across
+-3% (OTM side per strike) for the week into the session's morning and the session itself; ATM IV, 25-delta risk
reversal (put minus call, vol points) and butterfly; the front expiry's risk reversal against its two-week range.
Morning snapshots carry a few stale marks -> ``clean`` drops quotes 2.5+ vol points off their neighbours.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from statistics import median


def monthly_expiries(day: date, n: int = 2, min_days: int = 5) -> list[date]:
    """The next ``n`` third-Friday expiries at least ``min_days`` calendar days after ``day``."""
    out, y, mo = [], day.year, day.month
    while len(out) < n:
        f = date(y, mo, 15)
        f += timedelta(days=(4 - f.weekday()) % 7)
        if (f - day).days >= min_days:
            out.append(f)
        mo += 1
        if mo > 12:
            y, mo = y + 1, 1
    return out


def _otm_iv(rows: Sequence[dict], k: float, atm: float) -> float | None:
    cp = "P" if k < atm else "C"
    v = [r["iv"] for r in rows if r["strike"] == k and r["cp"] == cp and r.get("iv")]
    return float(v[0]) if v else None


def clean(rows: Sequence[dict], jump: float = 0.025) -> list[dict]:
    """Drop quotes whose IV sits more than ``jump`` (2.5 vol points) off the median of the 5 nearest strikes of the
    same call / put - morning snapshots carry a few stale or one-sided marks (12/10 08:35: 7050 put 19.8 between
    23s)."""
    out = []
    for cp in ("C", "P"):
        side = sorted((r for r in rows if r["cp"] == cp and r.get("iv")), key=lambda r: r["strike"])
        for i, r in enumerate(side):
            nb = [x["iv"] for x in side[max(0, i - 2):i + 3] if x is not r]
            if not nb or abs(r["iv"] - median(nb)) <= jump:
                out.append(r)
    return out


def _atm_strike(rows: Sequence[dict]) -> float | None:
    c = [(abs(abs(r["delta"]) - 0.5), r["strike"]) for r in rows if r["cp"] == "C" and r.get("delta")]
    return min(c)[1] if c else None


def _at_delta(rows: Sequence[dict], cp: str, target: float) -> float | None:
    pts = sorted((abs(r["delta"]), r["iv"]) for r in rows if r["cp"] == cp and r.get("delta") and r.get("iv")
                 and 0.02 < abs(r["delta"]) < 0.98)
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        if d0 <= target <= d1 and d1 > d0:
            return v0 + (v1 - v0) * (target - d0) / (d1 - d0)
    return None


def skew_point(rows: Sequence[dict]) -> dict | None:
    atm_k = _atm_strike(rows)
    if atm_k is None:
        return None
    atm = _otm_iv(rows, atm_k, atm_k + 1e-9) or _otm_iv(rows, atm_k, atm_k - 1e-9)
    p25, c25 = _at_delta(rows, "P", 0.25), _at_delta(rows, "C", 0.25)
    if atm is None or p25 is None or c25 is None:
        return None
    return {"atm_k": atm_k, "atm": 100 * atm, "rr": 100 * (p25 - c25), "fly": 100 * ((p25 + c25) / 2 - atm)}


def _chg(snap: dict, band: Sequence[float], ref: float, a: tuple, b: tuple) -> list[float]:
    """Fixed-strike IV change (vol points) from snapshot ``a`` to ``b`` at each strike of ``band`` (OTM side)."""
    got = []
    for k in band:
        x, y = _otm_iv(snap[a], k, ref), _otm_iv(snap[b], k, ref)
        if x and y:
            got.append(100 * (y - x))
    return got


def options_read(snaps: dict[tuple[date, str], list[dict]], day: date, poc_cash: float | None) -> dict | None:
    """``snaps`` = {(session date, "am" | "eod"): [{expiry, strike, cp, iv, delta}]} for SPX.
    Periods: the week into the day's morning (last close of the week before -> am of the day) and the day itself
    (am -> eod)."""
    eods = sorted(d for d, k in snaps if k == "eod" and d <= day)
    if day not in eods or (day, "am") not in snaps or len(eods) < 2:
        return None
    monday = day - timedelta(days=day.weekday())
    prior = [e for e in eods if e < monday]
    wk = prior[-1] if prior else eods[max(0, eods.index(day) - 5)]      # last close of the week before
    exps = monthly_expiries(day)
    out: dict = {"expiries": [], "day": day.isoformat(), "week_from": wk.isoformat()}
    for e in exps:
        snap = {k: clean([r for r in snaps[k] if r["expiry"] == e]) for k in ((wk, "eod"), (day, "am"), (day, "eod"))
                if k in snaps}
        if len(snap) < 3 or not all(snap.values()):
            continue
        sk = {k: skew_point(v) for k, v in snap.items()}
        atm_k = (sk[(day, "eod")] or {}).get("atm_k")
        ref = poc_cash or atm_k
        if ref is None:
            continue
        strikes = sorted({r["strike"] for r in snap[(day, "eod")]})
        under = min(strikes, key=lambda k: abs(k - ref))
        band = [k for k in strikes if abs(k - ref) <= 0.03 * ref and k % 25 == 0]

        week = _chg(snap, band, ref, (wk, "eod"), (day, "am"))
        today = _chg(snap, band, ref, (day, "am"), (day, "eod"))
        iv = {k: _otm_iv(v, under, ref) for k, v in snap.items()}
        out["expiries"].append({
            "expiry": e.isoformat(), "strike": under,
            "iv_week_from": _p(iv[(wk, "eod")]), "iv_am": _p(iv[(day, "am")]), "iv_close": _p(iv[(day, "eod")]),
            "week_lo": _r(min(week)) if week else None, "week_hi": _r(max(week)) if week else None,
            "day_lo": _r(min(today)) if today else None, "day_hi": _r(max(today)) if today else None,
            "atm_am": _r((sk[(day, "am")] or {}).get("atm")), "atm_close": _r((sk[(day, "eod")] or {}).get("atm")),
            "rr_close": _r((sk[(day, "eod")] or {}).get("rr")), "fly_close": _r((sk[(day, "eod")] or {}).get("fly"))})
    if not out["expiries"]:
        return None
    front = monthly_expiries(day)[0]
    hist = []
    for d in eods[-10:]:
        sp = skew_point(clean([r for r in snaps[(d, "eod")] if r["expiry"] == front]))
        if sp:
            hist.append({"day": d.isoformat(), "rr": round(sp["rr"], 2), "fly": round(sp["fly"], 2)})
    out["rr_hist"] = hist
    if len(hist) >= 3:
        rrs = [h["rr"] for h in hist]
        out["rr_note"] = ("two-week high" if rrs[-1] >= max(rrs) else "two-week low" if rrs[-1] <= min(rrs) else
                          "inside its two-week range")
        out["rr_prev"] = rrs[-2]
    return out


def _p(x: float | None) -> float | None:
    return None if x is None else round(100 * x, 2)


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 2)
