"""SPX surface read (2026-12-20) - day-over-day option price (vol) change at fixed strikes, in plain words.

Mithil 12/19-12/20: a tier1alpha "Change In Fixed Strike Volatility" chart (Jan-15, 12/16 -> 12/17) read as Gamma Lab
cards; "i need this from our nas, read signal and generate this" -> nightly from our own close books, no screenshot.

Pure: no DB, no vendor calls. A book = rows {strike, cp, iv, oi} for ONE expiry at ONE close (oi_chain_eod 16:00,
Convex AM monthly = source convex_eod_set). The smile uses the out-of-the-money side of each strike against the
PRIOR close for BOTH days (puts below, calls at / above), so each strike keeps the same contract side on both days and
a put-vs-call IV gap can't leak into the change; within 5% of it the put IV ramps into the call IV (docs: claude/vol-dynamics-sticky-strike.md 2.1). Same strike both
days = fixed strike (the reference point does not move with price).

    smile(rows, side_spot)            -> (strikes, ivs) sorted, IV in vol points (side picked against side_spot)
    iv_at(sm, k)                      -> vol points at strike k (linear), None outside the smile
    compare(prev_rows, cur_rows, p_spot, c_spot) -> per-strike change on a 25-pt grid + the tiles:
        insurance  mean change of strikes 78-90% of the prior close (far puts = crash insurance)
        at_price   change at today's close (the strike where price ended)
        upside     mean change of strikes 105-115% of today's close (upside calls)
        headline   ATM vol today (at today's close) minus ATM vol yesterday (at yesterday's close)
        slide      headline - at_price = the part that is only price sliding along the curve
        turn       the strike below price where the change crosses zero
    verdict(ret, t)                   -> case key + headline + story lines + watch rows (plain words)
    pick_monthlies(expiries, day)     -> front + next monthly (third-Friday AM, 7-75 days left)
"""
from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

STEP = 25.0
FLAT = 0.3           # vol pts: smaller changes read as "about flat"
QUIET = 0.004        # |SPX return| under 0.4% = quiet day
MIN_STRIKES = 15     # OTM strikes needed per day for a smile
SPIKE = 8.0          # vol pts: a one-day change bigger than this at one strike = bad print, dropped
INS_BAND = (0.78, 0.90)
UP_BAND = (1.05, 1.15)
GRID_BAND = (0.75, 1.25)
BLEND = 0.05         # within 5% of the side spot: put IV ramps into call IV (no put/call step)


def smile(rows: list[dict[str, Any]], side_spot: float) -> tuple[np.ndarray, np.ndarray] | None:
    calls: dict[float, float] = {}
    puts: dict[float, float] = {}
    for r in rows:
        iv, k, cp = r.get("iv"), r.get("strike"), r.get("cp")
        if iv is None or k is None or not (0.02 < iv < 3.0):
            continue
        (calls if cp == "C" else puts)[float(k)] = float(iv) * 100.0
    pick: dict[float, float] = {}
    for k in set(calls) | set(puts):
        c, p = calls.get(k), puts.get(k)
        if c is not None and p is not None and abs(k / side_spot - 1) <= BLEND:
            w = 0.5 + 0.5 * (k / side_spot - 1) / BLEND      # 0 = all put ... 1 = all call, a ramp - no step
            pick[k] = (1 - w) * p + w * c
        elif k < side_spot and p is not None:
            pick[k] = p
        elif k >= side_spot and c is not None:
            pick[k] = c
    if len(pick) < MIN_STRIKES:
        return None
    ks = np.array(sorted(pick))
    return ks, np.array([pick[k] for k in ks])


def iv_at(sm: tuple[np.ndarray, np.ndarray] | None, k: float) -> float | None:
    if sm is None:
        return None
    ks, vs = sm
    if not (ks[0] <= k <= ks[-1]):
        return None
    return float(np.interp(k, ks, vs))


def _mean(vals: list[float]) -> float | None:
    return round(float(np.mean(vals)), 2) if vals else None


def compare(prev_rows: list[dict[str, Any]], cur_rows: list[dict[str, Any]],
            p_spot: float, c_spot: float) -> dict[str, Any] | None:
    prev, cur = smile(prev_rows, p_spot), smile(cur_rows, p_spot)   # one side per strike, both days
    if prev is None or cur is None:
        return None
    lo = max(prev[0][0], cur[0][0], GRID_BAND[0] * c_spot)
    hi = min(prev[0][-1], cur[0][-1], GRID_BAND[1] * c_spot)
    k = np.ceil(lo / STEP) * STEP
    grid: list[dict[str, float]] = []
    while k <= hi:
        a, b = iv_at(prev, k), iv_at(cur, k)
        if a is not None and b is not None and abs(b - a) <= SPIKE:
            grid.append({"k": float(k), "prev": round(a, 2), "cur": round(b, 2), "chg": round(b - a, 2)})
        k += STEP
    if len(grid) < 8:
        return None
    ins = [g["chg"] for g in grid if INS_BAND[0] * p_spot <= g["k"] <= INS_BAND[1] * p_spot]
    up = [g["chg"] for g in grid if UP_BAND[0] * c_spot <= g["k"] <= UP_BAND[1] * c_spot]
    a, b = iv_at(prev, c_spot), iv_at(cur, c_spot)
    at_price = None if a is None or b is None else round(b - a, 2)
    h0, h1 = iv_at(prev, p_spot), iv_at(cur, c_spot)
    headline = None if h0 is None or h1 is None else round(h1 - h0, 2)
    turn = None
    below = [g for g in grid if g["k"] <= c_spot]
    for g0, g1 in zip(below, below[1:], strict=False):
        if (g0["chg"] > 0) != (g1["chg"] > 0):
            turn = g1["k"]          # the last crossing below price wins (closest to price)
    chg = [g["chg"] for g in grid]
    return {
        "grid": grid, "insurance": _mean(ins), "upside": _mean(up), "at_price": at_price,
        "headline": headline, "atm_prev": None if h0 is None else round(h0, 2),
        "atm_cur": None if h1 is None else round(h1, 2),
        "slide": None if headline is None or at_price is None else round(headline - at_price, 2),
        "turn": turn, "max": round(max(chg), 2), "min": round(min(chg), 2),
        "max_k": grid[int(np.argmax(chg))]["k"], "min_k": grid[int(np.argmin(chg))]["k"],
    }


def _word(x: float | None, up: str, down: str, flat: str = "about flat") -> str:
    if x is None:
        return "no read"
    if abs(x) < FLAT:
        return flat
    return up if x > 0 else down


def verdict(ret: float, t: dict[str, Any]) -> dict[str, Any]:
    """Plain-words read of one day. ret = SPX close-to-close return (0.032 = +3.2%)."""
    ins, up, atp = t.get("insurance"), t.get("upside"), t.get("at_price")
    i_up = ins is not None and ins >= FLAT
    i_dn = ins is not None and ins <= -FLAT
    c_up = up is not None and up >= FLAT
    if abs(ret) < QUIET:
        key = "quiet_fear_up" if i_up else ("quiet_fear_down" if i_dn else "quiet")
    elif ret > 0:
        sold = (atp is not None and atp <= -FLAT) or (up is not None and up <= -FLAT)
        key = "rally_not_trusted" if i_up else ("rally_chased" if c_up else
                                                ("fear_leaving" if i_dn else ("vol_sold" if sold else "rally_plain")))
    else:
        key = "real_fear" if i_up else ("drop_not_confirmed" if not (atp is not None and atp >= FLAT)
                                        else "drop_plain")
    pct = f"{ret * 100:+.1f}%"
    head = {
        "rally_not_trusted": (f"Price ran {pct}.", "Options didn't believe it.",
                              "RALLY NOT TRUSTED - a squeeze, not fear leaving"),
        "rally_chased": (f"Price ran {pct}.", "Traders chased the upside.",
                         "RALLY CHASED - upside calls bought"),
        "fear_leaving": (f"Price ran {pct}.", "Fear is leaving.", "FEAR LEAVING - insurance got cheaper"),
        "vol_sold": (f"Price ran {pct}.", "Option sellers took over.", "CALM RALLY - option prices sold, no chase"),
        "rally_plain": (f"Price ran {pct}.", "Options stayed calm.", "PLAIN RALLY - no strong message"),
        "real_fear": (f"Price fell {pct}.", "People paid for protection.", "REAL FEAR - insurance bought"),
        "drop_not_confirmed": (f"Price fell {pct}.", "Options didn't panic.",
                               "DROP NOT CONFIRMED - insurance didn't get pricier"),
        "drop_plain": (f"Price fell {pct}.", "Options moved with it.", "PLAIN DROP - surface followed price"),
        "quiet_fear_up": (f"Quiet day ({pct}).", "Insurance still got pricier.", "QUIET BUT HEDGING"),
        "quiet_fear_down": (f"Quiet day ({pct}).", "Insurance got cheaper.", "QUIET - FEAR EASING"),
        "quiet": (f"Quiet day ({pct}).", "Option prices barely moved.", "QUIET - nothing to read"),
    }[key]
    behind = {
        "rally_not_trusted": "Insurance kept or added; upside calls sold into the jump. Nobody chased.",
        "rally_chased": "Upside calls got pricier - buyers paying up for more upside.",
        "fear_leaving": "Far puts got cheaper - people let insurance go as price rose.",
        "vol_sold": "Insurance held its price while options at the price and above got cheaper - sellers in charge.",
        "rally_plain": "Far puts and upside calls barely changed.",
        "real_fear": "Far puts got pricier as price fell - real protection buying.",
        "drop_not_confirmed": "Price fell, but far puts did not get pricier - no rush for protection.",
        "drop_plain": "Option prices rose with the drop, but far puts did not lead it.",
        "quiet_fear_up": "Price hardly moved, yet far puts got pricier - someone is hedging.",
        "quiet_fear_down": "Price hardly moved and far puts got cheaper - hedges coming off.",
        "quiet": "Nothing stood out on the surface.",
    }[key]
    matters = {
        "rally_not_trusted": "In a rally people trust, insurance gets cheaper. This one didn't.",
        "rally_chased": "Paying up for upside can push the move further - or mark a stretched top.",
        "fear_leaving": "Cheaper insurance on a rally is what a trusted move looks like.",
        "vol_sold": "Calm, sold option prices support a slow grind; a jump in option prices from here is the warning.",
        "rally_plain": "No strong message from options - price did the talking.",
        "real_fear": "When protection is bought into a drop, the fear is real for now.",
        "drop_not_confirmed": "A drop that options don't confirm is often closer to a low (Lakha's tell).",
        "drop_plain": "The surface followed price - no extra message.",
        "quiet_fear_up": "Hedging on a calm day can come before a move.",
        "quiet_fear_down": "Hedges coming off on a calm day = less fear under the surface.",
        "quiet": "No message tonight.",
    }[key]
    wrong_way = key in ("rally_not_trusted", "drop_not_confirmed")
    ins_txt = "insurance strikes" if ins is None or abs(ins) < FLAT else f"insurance strikes ({ins:+.1f})"
    if ret >= 0:
        watch = [("up", f"{ins_txt.capitalize()} get cheaper -> the rally gets real support"),
                 ("side", "Insurance stays pricey while price holds -> grind with hedges on"),
                 ("down", "Insurance keeps rising as price slips -> the hedgers were right")]
    else:
        watch = [("up", "Insurance stops rising while price holds -> the drop is tiring"),
                 ("side", "Insurance flat and price flat -> wait for the next move"),
                 ("down", f"{ins_txt.capitalize()} keep rising with price falling -> real fear, stay careful")]
    return {"key": key, "line1": head[0], "line2": head[1], "badge": head[2], "behind": behind,
            "matters": matters, "watch": watch, "wrong_way": wrong_way,
            "words": {"insurance": _word(ins, "pricier", "cheaper"), "upside": _word(up, "pricier", "cheaper"),
                      "at_price": _word(atp, "up", "down", "barely moved")}}


def is_monthly(e: date) -> bool:
    """Third Friday (or the Thursday before a holiday Friday) - the AM-settled SPX monthly (not the Wednesday VIX AM)."""
    return 15 <= e.day <= 21 and e.weekday() in (3, 4)


def pick_monthlies(expiries: list[date], day: date) -> list[date]:
    """Front + next SPX monthly with 7-75 days left."""
    return [e for e in sorted(set(expiries)) if is_monthly(e) and 7 <= (e - day).days <= 75][:2]
