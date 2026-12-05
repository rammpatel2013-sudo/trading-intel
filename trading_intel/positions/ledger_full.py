"""Full-chain SPX position ledger - the maths (2026-12-05). No database here; the job is
``trading_intel/scheduler/jobs/pos_ledger_full.py``.

Why (Mithil 12/05, "Build all"): the live ledger (scripts/cvxmap/pos_ledger.py, and ledger v2 beside it) reads
buy/sell from the cockpit minute files, so it only sees PM-settled SPXW contracts 0-30 DTE within +-300 points -
about 18% of SPX open interest on 12/04. The AM-settled book (third-Friday monthlies + LEAPS, ~76% of SPX OI) and
everything past 30 DTE were never in it, and a contract entered the window at 30 DTE with its whole history
unseen. The nightly full-chain pull (oi_chain_eod source ``cvx_full`` PM / ``cvx_full_set`` AM, since 11/23)
already holds every SPX contract with that morning's OI and the day's Convex buy/sell volume.

Book per contract (customer net contracts; dealer = minus this):
    pos      running sum of (vol_buy - vol_sell). Never capped - the sign test.
    pos_cap  the carried-in position capped at that morning's OI, then the day's net added. A display guard so a
             map never shows a size that can't exist - NOT a correction (research 12/05: an OI-change open/close rule
             did no better than random; the OI bound rewards any shrinking of the book).
A contract is dropped after its expiry day. Contracts not traded today are carried unchanged.

Health (morning D): yesterday's book against this morning's OI, per contract, pooled by group:
    impossible_size_pct = share of book size sitting in contracts where |book| > OI
    excess_pct          = size above OI / book size
    oi_cov_pct          = sum(min(|book|, OI)) / sum(OI)
Same definitions as ``ledger_health`` in scripts/cvxmap/pos_ledger.py, so the numbers compare.
Research record: project doc claude/ledger-oi-dte-test-20261205.md. Descriptors only (rule 4).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

# (settle "PM" / "AM", expiry, strike, cp "C" / "P")
Key = tuple[str, date, float, str]

GROUPS = (
    "all",
    "pm",
    "am",
    "pm_0_30",
    "dte_0",
    "dte_1",
    "dte_2_7",
    "dte_8_30",
    "dte_31_90",
    "dte_91p",
)


@dataclass(frozen=True)
class DayRow:
    """One contract on one day: that morning's OI, the day's customer net, days to expiry."""

    oi: float | None
    net: float
    dte: int


@dataclass(frozen=True)
class Pos:
    pos: float = 0.0
    pos_cap: float = 0.0


def cap_to_oi(p: float, oi: float | None) -> float:
    """|p| can't exceed the contracts open; keeps the sign. No OI known -> unchanged."""
    if oi is None:
        return p
    return math.copysign(min(abs(p), max(float(oi), 0.0)), p) if p else 0.0


def roll(book: dict[Key, Pos], rows: dict[Key, DayRow], day: date) -> dict[Key, Pos]:
    """Book after ``day``'s flow. Drops contracts expiring on or before ``day`` and all-zero rows."""
    out: dict[Key, Pos] = {}
    for k in set(book) | set(rows):
        if k[1] <= day:
            continue
        p = book.get(k, Pos())
        r = rows.get(k)
        net = r.net if r else 0.0
        oi = r.oi if r else None
        new = Pos(pos=p.pos + net, pos_cap=cap_to_oi(p.pos_cap, oi) + net)
        if new.pos or new.pos_cap:
            out[k] = new
    return out


def dte_group(dte: int) -> str:
    if dte <= 0:
        return "dte_0"
    if dte == 1:
        return "dte_1"
    if dte <= 7:
        return "dte_2_7"
    if dte <= 30:
        return "dte_8_30"
    if dte <= 90:
        return "dte_31_90"
    return "dte_91p"


def groups_for(k: Key, dte: int) -> tuple[str, ...]:
    g = ["all", "pm" if k[0] == "PM" else "am", dte_group(dte)]
    if k[0] == "PM" and dte <= 30:
        g.append("pm_0_30")
    return tuple(g)


def _pct(a: float, b: float) -> float | None:
    return round(100.0 * a / b, 2) if b else None


def health(pairs: list[tuple[float, float]]) -> dict:
    """``pairs`` = [(book coming into the morning, that morning's OI)] per contract."""
    imp = [(p, o) for p, o in pairs if abs(p) > o]
    tot = sum(abs(p) for p, _ in pairs)
    toi = sum(o for _, o in pairs)
    return {
        "n": len(pairs),
        "size": round(tot, 1),
        "impossible_n": len(imp),
        "impossible_size_pct": _pct(sum(abs(p) for p, _ in imp), tot),
        "excess_pct": _pct(sum(abs(p) - o for p, o in imp), tot),
        "oi_cov_pct": _pct(sum(min(abs(p), o) for p, o in pairs), toi),
    }


def morning_health(book: dict[Key, Pos], rows: dict[Key, DayRow]) -> dict[tuple[str, str], dict]:
    """{(group, "pos" | "pos_cap"): health} for the book carried into the morning of ``rows``' day.
    Only contracts with an OI row count (OI is the yardstick)."""
    pairs: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for k, r in rows.items():
        if r.oi is None:
            continue
        p = book.get(k, Pos())
        for g in groups_for(k, r.dte):
            pairs.setdefault((g, "pos"), []).append((p.pos, float(r.oi)))
            pairs.setdefault((g, "pos_cap"), []).append((p.pos_cap, float(r.oi)))
    return {key: health(v) for key, v in pairs.items()}
