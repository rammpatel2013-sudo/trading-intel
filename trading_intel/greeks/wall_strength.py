"""Are the option walls of an ETF moving up or down? (2026-12-22, Mithil: "use this as getting strong or weak")

Idea from a shared picture (room up to the call wall, room down to the put wall, ten ETFs). The room itself says little:
it depends on which expiries are counted. What can carry information is where the walls MOVE.

Separate slices of time, not windows that all start today. With 0-30 / 0-60 / 0-90 / all, the near options won every
time and the four columns said the same (Mithil 12/22 21:44; DIA was 499 / 490 in all four). So: options 0-30, 31-60,
61-90 and 91+ days out, each with its own call wall and put wall. "All" is shown, never scored: it repeats the near slice.

Rule: each wall against five sessions ago, on the SAME expiry dates (else a big expiry sliding from one slice into the
next would look like a move). Up = +1, down = -1, same strike = 0. Four slices x two walls = -8 to +8.
    +5 or more = getting stronger, -5 or less = getting weaker (so both walls have to move), between = no clear change.
Walls follow price, so the price change is always shown next to it, and ``score_history`` measures whether the walls
add anything to price alone. The walls themselves come from wall_def. No database here. Descriptor, never a signal.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from statistics import mean
from typing import Any, NamedTuple

from trading_intel.greeks import wall_def

ETFS = ("QQQ", "MTUM", "DIA", "MDY", "EEM", "RSP", "IWM", "EFA", "MGK", "IVE")
NAMES = {"QQQ": "Nasdaq 100", "MTUM": "Momentum", "DIA": "Dow 30", "MDY": "Mid caps", "EEM": "Emerging",
         "RSP": "Average stock", "IWM": "Small caps", "EFA": "Overseas", "MGK": "Mega growth", "IVE": "Value"}
SLICES = ((0, 30), (31, 60), (61, 90), (91, 365))      # days out; the stored books end at about 180
ALL = (0, 365)
LABEL = {(0, 30): "0–30", (31, 60): "31–60", (61, 90): "61–90", (91, 365): "91+", ALL: "All"}  # noqa: RUF001
MIN_OI = 1_000            # contracts in a slice; fewer = no wall there
BACK = 5                  # sessions
MAX_GAP_DAYS = 12         # five sessions ago may not be further away than this (a hole in the data is not a move)
EDGE = 5                  # one wall alone (4 slices) is not enough: both have to move
MIN_VOTES = 6             # of the 8 comparisons
STRONG, WEAK, FLAT, NEW, THIN = "stronger", "weaker", "no clear change", "too new", "too few options"


class Book(NamedTuple):
    spot: float | None
    rows: Sequence[Any]   # wall_def rows: expiry, strike, cp, gxoi, oi


def walls(book: Book, lo: date, hi: date) -> tuple[float | None, float | None]:
    """(call wall, put wall) of the options expiring ``lo`` .. ``hi``."""
    rows = [r for r in book.rows if r.expiry is not None and lo <= r.expiry <= hi]
    if sum(float(r.oi or 0) for r in rows) < MIN_OI:
        return None, None
    p = wall_def.pick_walls(wall_def.net_of_matched(rows)[0], book.spot)
    return p["call_wall"], p["put_wall"]


def _sign(a: float | None, b: float | None) -> int | None:
    if a is None or b is None:
        return None
    return (a > b) - (a < b)


def read(books: Mapping[date, Book], on: date | None = None, *, show_all: bool = True) -> dict[str, Any]:
    """The read for one ETF on ``on`` (default its newest day)."""
    ds = sorted(d for d in books if on is None or d <= on)
    out: dict[str, Any] = {"date": ds[-1] if ds else None, "state": NEW, "score": None, "slices": {}, "chg": None,
                           "spot": None, "sessions": len(ds)}
    if not ds or (on is not None and ds[-1] != on):
        return out
    d, now = ds[-1], books[ds[-1]]
    old = books[ds[-1 - BACK]] if len(ds) > BACK and (d - ds[-1 - BACK]).days <= MAX_GAP_DAYS else None
    out["spot"] = now.spot
    votes: list[int] = []
    for s in (*SLICES, *((ALL,) if show_all else ())):
        lo, hi = d + timedelta(days=s[0]), d + timedelta(days=s[1])
        call, put = walls(now, lo, hi)
        c0, p0 = walls(old, lo, hi) if old else (None, None)
        mv = (_sign(call, c0), _sign(put, p0))
        out["slices"][s] = {"call": call, "put": put, "call_was": c0, "put_was": p0, "moves": mv}
        if s != ALL:
            votes += [m for m in mv if m is not None]
    if old is None:
        return out
    if now.spot and old.spot:
        out["chg"] = now.spot / old.spot - 1
    if len(votes) < MIN_VOTES:
        out["state"] = THIN
        return out
    out["score"] = n = sum(votes)
    out["state"] = STRONG if n >= EDGE else WEAK if n <= -EDGE else FLAT
    return out


def fresh(books: Mapping[date, Book]) -> str | None:
    """"stronger" / "weaker" when the read just became firm: the last two sessions agree and the one before did not."""
    ds = sorted(books)[-3:]
    if len(ds) < 3:
        return None
    a, b, c = (read(books, d, show_all=False)["state"] for d in ds)
    return c if c == b and c in (STRONG, WEAK) and a not in (c, NEW, THIN) else None


def history(books: Mapping[date, Book]) -> list[dict[str, Any]]:
    """Every past read of one ETF, small enough to keep: date, spot, state, price change."""
    return [{k: r[k] for k in ("date", "spot", "state", "chg")} for d in sorted(books)
            for r in [read(books, d, show_all=False)]]


def score_history(hist: Mapping[str, Sequence[Mapping[str, Any]]], spy: Mapping[date, float], ahead: Sequence[int] = (5, 10)) -> dict[str, Any]:
    """What happened next, against SPY: by read, by price alone, and the read where price said the opposite."""
    rows: list[dict[str, Any]] = []
    for reads in hist.values():
        for i, r in enumerate(reads):
            d = r["date"]
            if r["state"] in (NEW, THIN) or r["chg"] is None or i < BACK or d not in spy or reads[i - BACK]["date"] not in spy:
                continue
            row = {"date": d, "state": r["state"], "rel": r["chg"] - (spy[d] / spy[reads[i - BACK]["date"]] - 1)}
            for n in ahead:
                x = reads[i + n] if i + n < len(reads) else None
                if x and x["spot"] and x["date"] in spy and (x["date"] - d).days <= n * 2 + 4:
                    row[n] = x["spot"] / r["spot"] - spy[x["date"]] / spy[d]
            rows.append(row)

    def tab(pick: Any) -> dict[int, dict[str, float | int]]:  # noqa: ANN401
        got = {}
        for n in ahead:
            v = [x[n] for x in rows if n in x and pick(x)]
            got[n] = {"n": len(v), "avg_pct": round(mean(v) * 100, 2) if v else None,
                      "beat_pct": round(100 * sum(y > 0 for y in v) / len(v)) if v else None}
        return got

    return {"names": len(hist), "days": len({x["date"] for x in rows}), "any day": tab(lambda x: True),
            "walls stronger": tab(lambda x: x["state"] == STRONG), "walls weaker": tab(lambda x: x["state"] == WEAK),
            "price beat SPY": tab(lambda x: x["rel"] > 0), "price lagged SPY": tab(lambda x: x["rel"] <= 0),
            "walls stronger, price lagged": tab(lambda x: x["state"] == STRONG and x["rel"] <= 0),
            "walls weaker, price beat": tab(lambda x: x["state"] == WEAK and x["rel"] > 0)}
