"""Gamma + vanna roll-off path: what is left of the book after each expiry (created 2026-12-19).

Mithil 12/19 ("roll off visual is imp. Vanna and gamma both. Discord alert only"), after the
Alphatica "SPY Quarterly OPEX Gamma Decay" chart: surviving net gamma after each expiration.

For each step date D (an expiry date) the value is the book that is still alive after D's close:
every contract with expiry > D, priced at the SAME spot, each strike keeping its stored IV (sticky
strike), with the clock moved to D (time to expiry = expiry - D), the VolSignals 12/17 method. 2026-12-21: each expiry
is priced off its OWN forward (columns ``fwd`` + ``rate`` from session_levels.legs_frame), and the forward runs back
to spot as the clock moves on; before, every expiry used today's cash price, which put the 12/18 SPX zero line at
7,316 against the house 7,299. Tables without those columns keep the plain spot price. The
first bar ("now") is the whole live book on the book day.

    gamma$ = sign * gamma * oi * 100 * S^2 * 0.01   -> $bn of delta per 1% move
    vanna$ = sign * vanna * oi * 100 * S   * 0.01   -> $bn of delta per 1 vol point

Naive sign (same as ``tenor_buckets`` / ``get_profile``): calls +1, puts -1, i.e. dealers long calls
and short puts. Read the timing and shape, not the size (VolSignals' real book had dealers short on
12/17 while the naive book is long).

Which dates get a bar (fits a phone): every expiry in the first 14 calendar days, then the last
expiry of each later week, up to the first monthly OpEx at least 20 days out; at most ``max_steps``.

Pure functions, no I/O. Descriptor only (rule 4): positioning read, not a trade signal.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from trading_intel.expiry_clock import monthly_opex
from trading_intel.greeks.defs import (
    Book,
    expected_move,
    flip_scan,
    gex_at,
    max_abs_level,
    settlement_dt,
    years_to_settlement,
)

MULT = 100.0
NEAR_DAYS = 14
HORIZON_MIN_DAYS = 20
REACH = 0.16  # a full chain has strikes from 200 to 12,000: look for the zero line within 16% of price
DISCLAIMER = "naive dealer book (dealers long calls, short puts) - read timing and shape, not size"


def horizon_end(book_day: date) -> date:
    """First monthly OpEx (third Friday) at least ``HORIZON_MIN_DAYS`` after ``book_day``."""
    y, m = book_day.year, book_day.month
    for _ in range(4):
        d = monthly_opex(y, m)
        if (d - book_day).days >= HORIZON_MIN_DAYS:
            return d
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return book_day + timedelta(days=35)


def step_dates(expiries: list[date], book_day: date, *, max_steps: int = 12) -> list[date]:
    """The expiry dates that get a bar (see module doc)."""
    end = horizon_end(book_day)
    live = sorted({e for e in expiries if book_day < e <= end})
    near = [e for e in live if (e - book_day).days <= NEAR_DAYS]
    weekly: dict[tuple[int, int], date] = {}
    for e in live:
        if (e - book_day).days > NEAR_DAYS:
            wk = e.isocalendar()[:2]
            weekly[wk] = max(weekly.get(wk, e), e)
    out = near + sorted(weekly.values())
    if end in live and end not in out:
        out.append(end)
    out = sorted(set(out))
    if len(out) > max_steps:  # keep the first ones and always the horizon end
        out = [*out[: max_steps - 1], out[-1]]
    return out


def _prepare(chain: pd.DataFrame, book_day: date) -> pd.DataFrame:
    need = {"strike", "cp", "iv", "oi", "expiry"}
    if chain is None or chain.empty or not need.issubset(chain.columns):
        return pd.DataFrame(columns=[*need, "sign"])
    df = chain.dropna(subset=list(need)).copy()
    df["expiry"] = pd.to_datetime(df["expiry"]).dt.date
    df = df[(df["iv"] > 0) & (df["oi"] > 0) & (df["expiry"] > book_day)]
    df["sign"] = np.where(df["cp"].astype(str).str.upper().str[0] == "C", 1.0, -1.0)
    return df.reset_index(drop=True)


def _book(df: pd.DataFrame, spot: float, clock: date, book_day: date) -> Book:
    """House flip-engine book (defs D1/D6) as it stands at ``clock``'s close.

    T = minutes to each expiry's settlement (AM-settled ones at the open), each strike keeps its own IV, weight =
    open interest. F = spot x (forward / spot at the book) ^ (time left / time then): same carry a year, less time.
    No ``fwd`` column -> F = spot, r = 0."""
    asof = settlement_dt(clock)
    am = df["am"].to_numpy(bool) if "am" in df else np.zeros(len(df), bool)
    keys = list(zip(df["expiry"], am, strict=True))

    def years(at: Any) -> np.ndarray:  # noqa: ANN401
        got = {k: years_to_settlement(k[0], at, "AM" if k[1] else "PM") or np.nan for k in set(keys)}
        return np.array([got[k] for k in keys], dtype=float)

    t = years(asof)
    n = len(df)
    fwd, rate = np.full(n, float(spot)), np.zeros(n)
    if {"fwd", "rate"}.issubset(df.columns) and n:
        left = np.ones(n) if clock == book_day else t / years(settlement_dt(book_day))
        fwd = float(spot) * (df["fwd"].to_numpy(float) / float(spot)) ** left
        rate = df["rate"].to_numpy(float)
    return Book.build(
        df["strike"].to_numpy(float),
        t,
        df["iv"].to_numpy(float),
        list(df["cp"].astype(str)),
        df["oi"].to_numpy(float),
        fwd,
        rate,
        spot,
        MULT,
    )


def _strike_step(df: pd.DataFrame, spot: float) -> float:
    """Most common strike spacing within 3% of spot (SPX 5, SPY/QQQ 1)."""
    k = np.unique(df.loc[(df["strike"] - spot).abs() <= 0.03 * spot, "strike"].to_numpy(float))
    d = np.diff(k)
    d = d[d > 0]
    if not len(d):
        return max(round(spot * 0.001), 1.0)
    vals, cnt = np.unique(np.round(d, 2), return_counts=True)
    return float(vals[int(np.argmax(cnt))])


def _one_day_move(df: pd.DataFrame, spot: float) -> float:
    """One normal day's move (defs D12) from the nearest expiry's IV within 1.5% of spot."""
    if df.empty:
        return 0.0
    near = df[df["expiry"] == df["expiry"].min()]
    atm = near.loc[(near["strike"] - spot).abs() <= 0.015 * spot, "iv"]
    iv = float(atm.median()) if len(atm) else float(df["iv"].median())
    return expected_move(spot, iv, 1.0)


def _state(df: pd.DataFrame, spot: float, clock: date, step: float, book_day: date) -> dict[str, Any]:
    """Gamma, vanna, zero line and most-short price of the book alive after ``clock``."""
    if df.empty:
        return {
            "gamma": 0.0,
            "vanna": 0.0,
            "zero_line": None,
            "zero_edge": False,
            "most_short": None,
            "most_long": None,
            "em": None,
        }
    b = _book(df, spot, clock, book_day)
    g = float(gex_at(b, spot, "gamma")[0])
    v = float(gex_at(b, spot, "vanna")[0])
    em = _one_day_move(df, spot)
    fr = flip_scan(b, step, em, reach=REACH) if em > 0 else None
    off = fr.official if fr else None
    lv = max_abs_level(b, step, em) if em > 0 else {}
    return {
        "gamma": g,
        "vanna": v,
        "zero_line": off.price if off else None,
        "zero_edge": bool(off.edge) if off else False,
        "most_short": lv.get("max_neg"),
        "most_long": lv.get("max_pos"),
        "em": em,
    }


def _sign_change_at(vals: list[float]) -> int | None:
    """Index of the first bar whose sign differs from bar 0 (None = never)."""
    if not vals or vals[0] == 0:
        return None
    s0 = vals[0] > 0
    for i, x in enumerate(vals[1:], 1):
        if (x > 0) != s0:
            return i
    return None


def _summary(labels: list[str], vals: list[float]) -> dict[str, Any]:
    drops = [vals[i - 1] - vals[i] for i in range(1, len(vals))]
    big = max(range(len(drops)), key=lambda i: abs(drops[i])) + 1 if drops else None
    flip = _sign_change_at(vals)
    lo = min(range(len(vals)), key=lambda i: vals[i]) if vals else None
    hi = max(range(len(vals)), key=lambda i: vals[i]) if vals else None
    return {
        "now": vals[0] if vals else None,
        "end": vals[-1] if vals else None,
        "flip_after": labels[flip] if flip is not None else None,
        "flip_index": flip,
        "lowest_after": labels[lo] if lo is not None else None,
        "lowest": vals[lo] if lo is not None else None,
        "highest_after": labels[hi] if hi is not None else None,
        "highest": vals[hi] if hi is not None else None,
        "biggest_drop_at": labels[big] if big is not None else None,
        "biggest_drop": drops[big - 1] if big is not None else None,
    }


def rolloff_path(
    chain: pd.DataFrame,
    spot: float,
    book_day: date,
    *,
    max_steps: int = 12,
    move_clock: bool = True,
) -> dict[str, Any]:
    """Surviving net gamma and vanna after each step date. See module doc."""
    df = _prepare(chain, book_day)
    if df.empty or not spot:
        return {"found": False, "reason": "empty book"}
    dates = step_dates(sorted(df["expiry"].unique()), book_day, max_steps=max_steps)
    step = _strike_step(df, spot)
    steps: list[dict[str, Any]] = [
        {
            "date": book_day.isoformat(),
            "label": "now",
            **_state(df, spot, book_day, step, book_day),
            "expiring_contracts": 0.0,
            "is_monthly": False,
        }
    ]
    for d in dates:
        alive = df[df["expiry"] > d]
        steps.append(
            {
                "date": d.isoformat(),
                "label": d.isoformat(),
                **_state(alive, spot, d if move_clock else book_day, step, book_day),
                "expiring_contracts": float(df.loc[df["expiry"] == d, "oi"].sum()),
                "is_monthly": d == monthly_opex(d.year, d.month),
            }
        )
    labels = [s["label"] for s in steps]
    return {
        "found": True,
        "book_day": book_day.isoformat(),
        "spot": float(spot),
        "steps": steps,
        "gamma": _summary(labels, [s["gamma"] for s in steps]),
        "vanna": _summary(labels, [s["vanna"] for s in steps]),
        "move_clock": move_clock,
        "strike_step": step,
        "units": {"gamma": "$bn per 1% move", "vanna": "$bn per 1 vol point"},
        "note": DISCLAIMER,
    }
