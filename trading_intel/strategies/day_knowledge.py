"""Day-loop knowledge board (2026-12-20). Pure maths, no I/O, no AI.

Mithil 12/20 20:10: "continue to update our knowledge and not rule ... follow same rules for 10 days while continuously
learning ... after 10 days review". Every idea below is one plain sentence with (a) WHEN it applies (known at the close)
and (b) what should happen the NEXT session. Each night every idea is re-measured from the full daily history, so nothing
is hand-kept and a re-run gives the same answer. What we "learned" = an idea whose status changed when today was added.

Status words (fixed before looking at results; change only with a dated note):
  Works       at least 30 cases, 3+ points better than usual, 2+ standard errors, better in both halves of history
  Fading      Works on the whole history, but its last 20 cases came in 5+ points under usual
  No edge     at least 100 cases and less than 3 points from usual, or worse than usual
  Watching    everything in between
  Few cases   under 30
"Usual" = how often the same thing happens on ALL days.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from statistics import median
from typing import Any

MIN_N, EDGE_PTS, Z_MIN, NO_EDGE_N, LAST, FADE_PTS = 30, 3.0, 2.0, 100, 20, 5.0
MAX_GAP = 5                      # calendar days between two sessions that still count as next-day
STATUSES = ("Works", "Fading", "Watching", "No edge", "Few cases")


@dataclass(frozen=True)
class Idea:
    key: str
    when: str                              # plain words, the day we are standing in
    then: str                              # plain words, the next session
    cond: Callable[[dict[str, Any]], bool | None]
    out: Callable[[dict[str, Any]], bool | None]


def table(days: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per-day facts (known at that close) + the next session's outcome. ``days`` oldest first:
    {date, high, low, close, vix, vix9d, vix3m, gex}. The last row has no outcome yet (its next day has not happened)."""
    rows: list[dict[str, Any]] = []
    rng: list[float | None] = [None]
    for i in range(1, len(days)):
        rng.append((days[i]["high"] - days[i]["low"]) / days[i - 1]["close"])
    joined = [False] + [(date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days <= MAX_GAP
                        for a, b in zip(days, days[1:], strict=False)]
    for i, d in enumerate(days):
        if i < 1 or not joined[i]:           # a hole in the data (e.g. VIX missing Nov 23-27 2026) is never bridged
            continue
        p = days[i - 1]
        hist = [x for x in rng[max(1, i - 251):i + 1] if x is not None]
        vix, pvix = d.get("vix"), p.get("vix")
        r: dict[str, Any] = {
            "date": d["date"], "close": d["close"], "ret": d["close"] / p["close"] - 1, "gex": d.get("gex"), "vix": vix,
            "vix_chg": (vix / pvix - 1) if vix and pvix else None,
            "ts": vix / d["vix3m"] if vix and d.get("vix3m") else None,
            "front": d["vix9d"] / vix if vix and d.get("vix9d") else None,
            "pos": (d["close"] - d["low"]) / (d["high"] - d["low"]) if d["high"] > d["low"] else 0.5,
            "med_range": median(hist) if len(hist) >= 120 else None, "range": rng[i]}
        r["em"] = d["close"] * vix / 100 / math.sqrt(252) if vix else None
        if i + 1 < len(days) and joined[i + 1]:
            n = days[i + 1]
            r["n_ret"], r["n_range"], r["n_date"] = n["close"] / d["close"] - 1, rng[i + 1], n["date"]
            r["n_in1"] = abs(n["close"] - d["close"]) <= r["em"] if r["em"] else None
        rows.append(r)
    return rows


def _big(r: dict[str, Any]) -> bool | None:
    return None if r.get("n_range") is None or r.get("med_range") is None else r["n_range"] > r["med_range"]


def _not(f: Callable[[dict[str, Any]], bool | None]) -> Callable[[dict[str, Any]], bool | None]:
    def g(r: dict[str, Any]) -> bool | None:
        v = f(r)
        return None if v is None else not v
    return g


def _up(r: dict[str, Any]) -> bool | None:
    return None if r.get("n_ret") is None else r["n_ret"] > 0


def _have(r: dict[str, Any], *ks: str) -> bool:
    return all(r.get(k) is not None for k in ks)


IDEAS: tuple[Idea, ...] = (
    Idea("gamma_short_big", "Dealers short gamma at the close", "a bigger day than usual",
         lambda r: r["gex"] < 0 if _have(r, "gex") else None, _big),
    Idea("curve_flat_big", "VIX close to or above 3-month VIX", "a bigger day than usual",
         lambda r: r["ts"] > 0.95 if _have(r, "ts") else None, _big),
    Idea("calm_small", "Calm curve and dealers long gamma", "a smaller day than usual",
         lambda r: r["ts"] < 0.85 and r["gex"] > 0 if _have(r, "ts", "gex") else None, _not(_big)),
    Idea("after_big_big", "A day with twice the usual range", "another bigger day",
         lambda r: r["range"] > 2 * r["med_range"] if _have(r, "range", "med_range") else None, _big),
    Idea("front_calm_inside", "9-day VIX well under VIX", "a close inside the normal move",
         lambda r: r["front"] < 0.85 if _have(r, "front") else None, lambda r: r.get("n_in1")),
    Idea("strong_close_up", "Close in the top 15% of the day", "a higher close",
         lambda r: r["pos"] >= 0.85, _up),
    Idea("weak_close_bounce", "Close in the bottom 15% of the day", "a higher close (bounce)",
         lambda r: r["pos"] <= 0.15, _up),
    Idea("vix_crush_up", "VIX down 10% or more in a day", "a higher close",
         lambda r: r["vix_chg"] <= -0.10 if _have(r, "vix_chg") else None, _up),
    Idea("fear_on_up_day", "SPX up but VIX up too", "a lower close (don't trust the rally)",
         lambda r: r["ret"] >= 0.003 and r["vix_chg"] > 0 if _have(r, "vix_chg") else None, _not(_up)),
    Idea("short_gamma_down", "Down day with dealers short gamma", "another lower close",
         lambda r: r["ret"] < 0 and r["gex"] < 0 if _have(r, "gex") else None, _not(_up)),
    Idea("panic_bounce", "SPX down 2% or more", "a higher close (bounce)",
         lambda r: r["ret"] <= -0.02, _up),
    Idea("squeeze_more", "SPX up 1.5% or more", "a higher close",
         lambda r: r["ret"] >= 0.015, _up),
)


def measure(idea: Idea, rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Record of one idea over ``rows`` (rows without an outcome are ignored)."""
    allv, hits = [], []
    for r in rows:
        o = idea.out(r)
        if o is None:
            continue
        allv.append(o)
        if idea.cond(r):
            hits.append(o)
    n, base = len(hits), (100 * sum(allv) / len(allv) if allv else 0.0)
    rec: dict[str, Any] = {"key": idea.key, "when": idea.when, "then": idea.then, "n": n, "usual": round(base, 1)}
    if not n:
        return rec | {"hit": None, "edge": None, "z": None, "last_n": 0, "last_hit": None, "status": "Few cases"}
    hit = 100 * sum(hits) / n
    se = 100 * math.sqrt(max(base / 100 * (1 - base / 100), 1e-9) / n)
    h1, h2 = hits[: n // 2], hits[n // 2:]
    both = bool(h1) and bool(h2) and min(100 * sum(h1) / len(h1), 100 * sum(h2) / len(h2)) > base
    last = hits[-LAST:]
    last_hit = 100 * sum(last) / len(last)
    edge, z = hit - base, (hit - base) / se
    if n < MIN_N:
        st = "Few cases"
    elif edge >= EDGE_PTS and z >= Z_MIN and both:
        st = "Fading" if last_hit <= base - FADE_PTS else "Works"
    elif edge <= 0 or (n >= NO_EDGE_N and edge < EDGE_PTS):
        st = "No edge"
    else:
        st = "Watching"
    return rec | {"hit": round(hit, 1), "edge": round(edge, 1), "z": round(z, 1), "last_n": len(last),
                  "last_hit": round(last_hit), "status": st}


def board(days: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The whole board after the last day in ``days``, what was tested by that day, and what changed because of it."""
    rows = table(days)
    done = [r for r in rows if r.get("n_ret") is not None]
    if len(done) < 2:
        return {"ideas": [], "tested": [], "changed": [], "active": []}
    now = {i.key: measure(i, done) for i in IDEAS}
    before = {i.key: measure(i, done[:-1]) for i in IDEAS}
    t, today = done[-1], rows[-1]
    tested, changed, active = [], [], []
    for i in IDEAS:
        if i.cond(t) and i.out(t) is not None:
            tested.append(now[i.key] | {"right": bool(i.out(t))})
        if now[i.key]["status"] != before[i.key]["status"]:
            changed.append(now[i.key] | {"was": before[i.key]["status"]})
        if i.cond(today):
            active.append(now[i.key])
    return {"ideas": list(now.values()), "tested": tested, "changed": changed, "active": active,
            "since": rows[0]["date"], "days": len(done)}


def mood(row: dict[str, Any]) -> str:
    """The market mood a lesson belongs to (calm / normal / wild)."""
    ts, gex = row.get("ts"), row.get("gex")
    if (ts is not None and ts > 0.95) or (gex is not None and gex < 0):
        return "wild"
    if ts is not None and ts < 0.85 and (gex or 0) > 0:
        return "calm"
    return "normal"
