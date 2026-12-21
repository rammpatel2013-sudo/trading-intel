"""Lowry 90% days: panic selling, then panic buying (2026-12-21). Method: Walter Deemer / Paul Desmond (2002).

Mithil 12/21: "lowry: yes, only discord post when its imp. from NAS only".

    volume share = up volume / (up + down);  points share = points gained / (gained + lost);  NYSE common stocks
    90% down day = both shares <= 10%;       90% up day = both >= 90%;       80% up day = volume share >= 80%
Two events only, each posted once:
    PANIC  a 90% down day (no post when one was already posted in the 5 sessions before)
    TURN   within 20 sessions after a 90% down day: one 90% up day, or two 80% up days in a row. Once per panic.
Everything else stays silent. Our volume share matched Deemer's readings within 1 point on 11 of 11 days (11/05-12/18).
2023-01 -> 2026-12 this rule
would have posted 10 times: 7 PANIC, 3 TURN. Too few cases to call it proven (ledger J10). Pure functions on breadth_snapshots rows (oldest first).
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

HARD, SOFT, WINDOW, QUIET = 0.90, 0.80, 20, 5


def share(up: float | None, down: float | None) -> float | None:
    t = (up or 0) + (down or 0)
    return (up or 0) / t if t > 0 else None


def days(rows: Sequence[dict]) -> list[dict]:
    """rows {ts, up_volume, down_volume, points_gained, points_lost} -> {day, vol, pts, down90, up90, up80}."""
    out = []
    for r in rows:
        v, p = share(r.get("up_volume"), r.get("down_volume")), share(r.get("points_gained"), r.get("points_lost"))
        if v is None:
            continue
        both = p is not None
        out.append({"day": r["ts"], "vol": v, "pts": p, "down90": both and v <= 1 - HARD and p <= 1 - HARD,
                    "up90": both and v >= HARD and p >= HARD, "up80": v >= SOFT})
    return out


def events(ds: Sequence[dict]) -> list[dict]:
    """Every event in the window: {day, kind 'PANIC'|'TURN', panic (day of the 90% down day), how}."""
    out: list[dict] = []
    panic: int | None = None
    shown = -99
    for i, d in enumerate(ds):
        if d["down90"]:
            panic = i
            if i - shown > QUIET:
                out.append({"day": d["day"], "kind": "PANIC", "panic": d["day"], "how": "90% down day"})
                shown = i
            continue
        if panic is None or i - panic > WINDOW:
            continue
        two = d["up80"] and i - 1 > panic and ds[i - 1]["up80"]
        if d["up90"] or two:
            out.append({"day": d["day"], "kind": "TURN", "panic": ds[panic]["day"],
                        "how": "a 90% up day" if d["up90"] else "two 80% up days in a row"})
            panic = None
    return out


def on(ds: Sequence[dict], day: date) -> dict | None:
    """The event of ``day``, or None (nearly always)."""
    return next((e for e in events(ds) if e["day"] == day), None)


def text(e: dict, d: dict) -> str:
    """The Discord words."""
    v, p = 100 * d["vol"], 100 * (d["pts"] or 0)
    if e["kind"] == "PANIC":
        return (f"**NYSE panic selling: a 90% down day ({d['day']:%b %d})**\n"
                f"{100 - v:.0f}% of the volume and {100 - p:.0f}% of the points were on the down side.\n"
                "What it means: sellers gave up on almost everything at once. That often comes near a low, but it can come more than once.\n"
                f"What to watch: a 90% up day, or two 80% up days in a row, within {WINDOW} sessions. Until then the drop is not over by this rule.\n"
                "_History since 2023: 7 such days, S&P higher 20 sessions later in all 7 (average +5.0%, any day +1.2%). Few cases in a rising market, not a buy signal._")
    return (f"**NYSE turn signal complete ({d['day']:%b %d})**\n"
            f"Panic selling on {e['panic']:%b %d}, now {e['how']}. Today {v:.0f}% of the volume and {p:.0f}% of the points were on the up side.\n"
            "What it means: buyers came back as hard as sellers left. By Lowry's rule that is how major lows look.\n"
            "What would prove it wrong: a new 90% down day.\n"
            "_Only 3 cases since 2023: S&P -1.1% on average after 5 sessions, +2.3% after 20, +9.3% after 60. Not a sure thing._")
