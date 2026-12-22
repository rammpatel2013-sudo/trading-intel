"""Repeat traders found by pattern, not by a rule per trader (2026-12-22). Pure logic, no DB.

Input: the events of trading_intel.positions.repeat_events (one row per exact position per day). Two events are ALIKE
when shape, call / put, days to expiry, width, % distance from the price and size agree (``alike``). The tape's buy /
sell side is never used. (Distance in expected moves was tried on 25 sessions: chance matches grew as fast as real ones.)

A pattern = events alike on MIN_DAYS or more different days, clearly more than chance. Chance is measured, not typed in:
the same search runs on shuffled copies of the tape. ``score`` = days seen against the days the same shape gets in the
shuffled copies, and ``bars`` picks the lowest score where at most MAX_FALSE of the patterns could be chance, for spreads
and for single options apart. A single option also has to trade at a steady time of day (the crowd trades all day).
Test: claude/repeat-pattern-search-20261222.md.

Links: ``rolls`` (a narrow spread from the old short strike to a new one on a later day of the same expiry) and
``pairs`` (two patterns that print minutes apart far more often than on mixed-up days).
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date
from statistics import median
from typing import Any

import numpy as np

MIN_LOTS, MIN_BIG, MIN_AVG = 500, 200, 60      # events allowed to start or join a pattern
TD_TOL, WIDTH_TOL, OTM_TOL, OTM_MIN, LOTS_X = 0.20, 0.25, 0.20, 0.40, 2.5
CROWD = 3.0                                    # more look-alikes a day than this = the crowd, not a trader
MIN_DAYS, MAX_FALSE, SHUFFLES = 5, 0.20, 8
STEADY = 90                                    # minutes: middle half of a single option's trade times
SLUG = "habit-"
PAIR_MIN, PAIR_DAYS, PAIR_LIFT = 5.0, 4, 4.0
SAME_OTM, SAME_LOTS, SAME_CLOCK = 1.65, 3.0, 60  # two patterns this close are one trader
BIG_X = 8.0                                    # a known spread trader's unusually big day still belongs to it
SLOW_LOTS, SLOW_DAYS = 3000, 3                  # monthly / quarterly search: big trades, 3 evenly spaced dates
ROLL_WIDTH = 0.6                               # a roll spread is at most this share of the first spread's width
Event = dict[str, Any]


def usable(e: Event) -> bool:
    return e["td"] >= 1 and e["lots"] >= MIN_LOTS and e["big"] >= MIN_BIG and e["lots"] / e["clips"] >= MIN_AVG


def minute(e: Event) -> float:
    return e["at"].hour * 60 + e["at"].minute + e["at"].second / 60


def table(events: list[Event]) -> dict[str, np.ndarray]:
    return {"td": np.array([e["td"] for e in events], float), "gap": np.array([e["gap"] for e in events], float),
            "width": np.array([e["width"] for e in events], float), "otm": np.array([e["otm"] for e in events], float),
            "lots": np.array([e["lots"] for e in events], float),
            "clock": np.array([minute(e) for e in events], float)}


def alike(t: dict[str, np.ndarray], s: dict[str, float], big: float = LOTS_X) -> np.ndarray:
    """Which events of table ``t`` look like ``s`` (same shape and call / put is the caller's job). A merged pattern
    carries the range of its distances (otm_lo, otm_hi)."""
    lo, hi = s.get("otm_lo", s["otm"]), s.get("otm_hi", s["otm"])
    td = (t["td"] == s["td"]) if s["td"] <= 2 else np.abs(t["td"] - s["td"]) <= max(1.0, TD_TOL * s["td"])
    return (td & (np.abs(t["gap"] - s["gap"]) <= max(0.0 if s["gap"] <= 1 else 1.0, WIDTH_TOL * s["gap"]))
            & (np.abs(t["width"] - s["width"]) <= WIDTH_TOL * s["width"])
            & (t["otm"] >= lo - max(OTM_MIN, OTM_TOL * abs(lo))) & (t["otm"] <= hi + max(OTM_MIN, OTM_TOL * abs(hi)))
            & (t["lots"] >= s["lots"] / LOTS_X) & (t["lots"] <= s["lots"] * big))


def cluster(t: dict[str, np.ndarray], day: np.ndarray, floor: int) -> list[np.ndarray]:
    """Greedy: the event with look-alikes on the most days takes them, then the next. ``day`` must be sorted."""
    n = len(day)
    if n == 0 or day[-1] == day[0]:
        return []
    m = np.array([alike(t, {k: float(v[i]) for k, v in t.items()}) for i in range(n)])
    start = np.flatnonzero(np.r_[True, day[1:] != day[:-1]])
    out: list[np.ndarray] = []
    while True:
        per_day = np.add.reduceat(m, start, axis=1, dtype=np.int32)
        days, total = (per_day > 0).sum(1), per_day.sum(1)
        score = np.where(m.diagonal() & (total <= CROWD * np.maximum(days, 1)), days - total / 1e4, 0.0)
        i = int(score.argmax())
        if score[i] < floor - 0.5:
            return out
        mem = np.flatnonzero(m[i])
        out.append(mem)
        m[:, mem] = False
        m[mem, :] = False


def groups(events: list[Event]) -> dict[tuple[str, str], list[Event]]:
    g: dict[tuple[str, str], list[Event]] = defaultdict(list)
    for e in sorted((x for x in events if usable(x)), key=lambda x: (x["date"], x["at"])):
        g[(e["kind"], e["cp"])].append(e)
    return g


def shuffle(t: dict[str, np.ndarray], rng: np.random.Generator) -> dict[str, np.ndarray]:
    """Same shapes, sizes, distances and expiries as the real tape, dealt out at random."""
    p, q, r, s = (rng.permutation(len(t["td"])) for _ in range(4))
    return {"td": t["td"][p], "gap": t["gap"][p], "width": t["width"][q], "otm": t["otm"][r], "lots": t["lots"][s],
            "clock": t["clock"][p]}


def family(kind: str) -> str:
    return "single" if kind == "single" else "spread"


def steady(clock: np.ndarray) -> bool:
    lo, hi = np.percentile(clock, 25), np.percentile(clock, 75)
    return bool(hi - lo <= STEADY)


def lift(days: int, day: np.ndarray, fakes: list[dict[str, np.ndarray]], shape: dict[str, float]) -> float:
    by_chance = float(np.mean([len(set(day[alike(f, shape)])) for f in fakes]))
    return (days - by_chance) / float(np.sqrt(by_chance + 0.5))


def score(t: dict[str, np.ndarray], day: np.ndarray, mem: np.ndarray, fakes: list[dict[str, np.ndarray]]) -> float:
    """Days this shape was seen against the days it gets on shuffled tapes, in rough standard deviations."""
    return lift(len(set(day[mem])), day, fakes, {k: float(np.median(v[mem])) for k, v in t.items()})


def found(t: dict[str, np.ndarray], day: np.ndarray, fam: str, fakes: list[dict[str, np.ndarray]],
          floor: int = MIN_DAYS) -> list[tuple[float, np.ndarray]]:
    return [(score(t, day, m, fakes), m) for m in cluster(t, day, floor) if fam == "spread" or steady(t["clock"][m])]


def bars(events: list[Event], floor: int = MIN_DAYS, n: int = SHUFFLES, seed: int = 7) -> dict[str, dict[str, Any]]:
    """family -> {need: lowest good score or None, real, chance: patterns at that score}."""
    rng = np.random.default_rng(seed)
    real: dict[str, list[float]] = defaultdict(list)
    fake: dict[str, list[float]] = defaultdict(list)
    for (kd, _), ev in groups(events).items():
        t, day, fam = table(ev), np.array([e["date"].toordinal() for e in ev]), family(kd)
        copies = [shuffle(t, rng) for _ in range(n)]
        real[fam] += [s for s, _ in found(t, day, fam, copies, floor)]
        for i, c in enumerate(copies):
            fake[fam] += [s for s, _ in found(c, day, fam, copies[:i] + copies[i + 1:], floor)]
    out = {}
    for f in ("spread", "single"):
        need = None
        for s in sorted(real[f], reverse=True):
            if sum(x >= s for x in fake[f]) / n <= MAX_FALSE * sum(x >= s for x in real[f]):
                need = s
        k = need if need is not None else float("inf")
        out[f] = {"need": need, "real": sum(x >= k for x in real[f]), "chance": sum(x >= k for x in fake[f]) / n,
                  "all_real": len(real[f]), "all_chance": len(fake[f]) / n}
    return out


# ---------------------------------------------------------------- stable names
def centre(ev: list[Event]) -> dict[str, float]:
    """The pattern's current shape = median of its last 10 days."""
    last = sorted({e["date"] for e in ev})[-10:]
    t = table([e for e in ev if e["date"] >= last[0]])
    lo, hi = np.percentile(t["otm"], 15), np.percentile(t["otm"], 85)
    return {**{k: float(np.median(v)) for k, v in t.items()}, "otm_lo": float(lo), "otm_hi": float(hi)}


def same_trader(a: list[Event], b: list[Event]) -> bool:
    if (a[0]["kind"], a[0]["cp"]) != (b[0]["kind"], b[0]["cp"]):
        return False
    x, y = centre(a), centre(b)
    if min(x["td"], y["td"]) <= 2 and x["td"] != y["td"]:
        return False
    o = sorted((abs(x["otm"]) + 0.2, abs(y["otm"]) + 0.2))
    return (abs(x["td"] - y["td"]) <= max(1.0, TD_TOL * max(x["td"], y["td"]))
            and abs(x["width"] - y["width"]) <= WIDTH_TOL * max(x["width"], y["width"])
            and abs(x["gap"] - y["gap"]) <= max(1.0, WIDTH_TOL * max(x["gap"], y["gap"]))
            and o[1] / o[0] <= SAME_OTM and max(x["lots"], y["lots"]) <= SAME_LOTS * min(x["lots"], y["lots"])
            and (a[0]["kind"] != "single" or abs(x["clock"] - y["clock"]) <= SAME_CLOCK))


def merge(found_: list[list[Event]]) -> list[list[Event]]:
    """Join look-alike patterns, most days first, so one seller who moves strikes is one line."""
    out: list[list[Event]] = []
    for ev in sorted(found_, key=lambda x: -len({e["date"] for e in x})):
        home = next((h for h in out if same_trader(h, ev)), None)
        if home is None:
            out.append(list(ev))
        else:
            home += ev
    return out


def new_slug(ev: list[Event], taken: set[str]) -> str:
    c, e = centre(ev), ev[0]
    base = f"{SLUG}{e['kind']}-{e['cp'].lower()}-{c['td']:.0f}d" + (f"-w{c['width']:.0f}" if c["width"] else "")
    slug = f"{base}-{hashlib.sha1((e['key'] + str(e['date'])).encode()).hexdigest()[:5]}"  # noqa: S324 - a name
    while slug in taken:
        slug += "x"
    return slug


def assign(events: list[Event], known: dict[str, set[tuple[date, str]]], need: dict[str, float | None],
           floor: int = MIN_DAYS, seed: int = 7) -> dict[str, list[Event]]:
    """slug -> its events. Known patterns first (they keep their name and take new look-alikes), then new ones."""
    out: dict[str, list[Event]] = {}
    free: list[Event] = []
    by_key = {(e["date"], e["key"]): e for e in events}
    used: set[tuple[date, str]] = set()
    for slug, refs in known.items():
        ev = [by_key[r] for r in refs if r in by_key]
        if ev:
            out[slug] = ev
            used |= {(e["date"], e["key"]) for e in ev}
    todo = groups([e for e in events if (e["date"], e["key"]) not in used])
    for (kind, cp), ev in todo.items():
        homes = [(s, centre(x)) for s, x in out.items() if x[0]["kind"] == kind and x[0]["cp"] == cp]
        t = table(ev)
        taken = np.zeros(len(ev), bool)
        for slug, c in sorted(homes, key=lambda h: -len(out[h[0]])):
            hit = alike(t, c) & ~taken
            out[slug] += [ev[i] for i in np.flatnonzero(hit)]
            taken |= hit
        free += [e for e, x in zip(ev, taken, strict=True) if not x]
    rng, everything, fresh = np.random.default_rng(seed), groups(events), []
    for (kd, cp), ev in groups(free).items():
        n = need.get(family(kd))
        if n is None:
            continue
        base = table(everything[(kd, cp)])       # chance is measured on the whole tape, not on what is left over
        all_day = np.array([e["date"].toordinal() for e in everything[(kd, cp)]])
        copies = [shuffle(base, rng) for _ in range(SHUFFLES)]
        t, day = table(ev), np.array([e["date"].toordinal() for e in ev])
        for mem in cluster(t, day, floor):
            c = {k: float(np.median(v[mem])) for k, v in t.items()}
            if (lift(len(set(day[mem])), all_day, copies, c) >= n
                    and (family(kd) == "spread" or steady(t["clock"][mem]))):
                fresh.append([ev[i] for i in mem])
    for x in merge(fresh):
        home = next((s for s, h in out.items() if same_trader(h, x)), None)
        if home:
            out[home] += x
        else:
            out[new_slug(x, set(out) | set(known))] = x
    mine = {(e["date"], e["key"]) for x in out.values() for e in x}
    for (kd, cp), ev in groups([e for e in events if (e["date"], e["key"]) not in mine]).items():
        if family(kd) == "single":
            continue
        t, taken = table(ev), np.zeros(len(ev), bool)
        for slug, x in out.items():
            if (x[0]["kind"], x[0]["cp"]) == (kd, cp):
                hit = alike(t, centre(x), BIG_X) & ~taken
                x += [ev[i] for i in np.flatnonzero(hit)]
                taken |= hit
    return {s: sorted(x, key=lambda e: (e["date"], e["at"])) for s, x in out.items()}


# ---------------------------------------------------------------- how often, when
def cadence(days: list[date], sessions: list[date]) -> str:
    """daily / most days / weekly / monthly / quarterly / on and off, from the first sighting on."""
    span = [s for s in sessions if s >= days[0]]
    idx = {s: i for i, s in enumerate(sessions)}
    at = [idx[d] for d in days if d in idx]
    if len(at) < 3:
        return "on and off"
    share, gap = len(at) / len(span), median(b - a for a, b in zip(at, at[1:], strict=False))
    if share >= 0.8:
        return "daily"
    if share >= 0.5:
        return "most days"
    for name, lo, hi in (("weekly", 4, 6), ("monthly", 18, 24), ("quarterly", 55, 70)):
        steps = [b - a for a, b in zip(at, at[1:], strict=False)]
        if lo <= gap <= hi and sum(lo <= s <= hi for s in steps) >= 0.6 * len(steps):
            return name
    return "on and off"


def slow(events: list[Event], sessions: list[date], seed: int = 7) -> list[list[Event]]:
    """Monthly and quarterly habits: big trades on SLOW_DAYS or more evenly spaced dates. Same chance check. Finds
    nothing until about three months of tape exist."""
    rng, real, fake = np.random.default_rng(seed), [], 0
    for ev in groups([e for e in events if e["lots"] >= SLOW_LOTS]).values():
        t, day = table(ev), np.array([e["date"].toordinal() for e in ev])

        def regular(tab: dict[str, np.ndarray], day: np.ndarray = day) -> list[np.ndarray]:
            return [m for m in cluster(tab, day, SLOW_DAYS)
                    if cadence([date.fromordinal(x) for x in sorted(set(day[m]))], sessions) in ("monthly", "quarterly")]

        real += [[ev[i] for i in m] for m in regular(t)]
        fake += sum(len(regular(shuffle(t, rng))) for _ in range(SHUFFLES))
    return real if real and fake / SHUFFLES <= MAX_FALSE * len(real) else []


def main_day(ev: list[Event]) -> dict[date, Event]:
    """The biggest event of each day."""
    out: dict[date, Event] = {}
    for e in ev:
        if e["date"] not in out or e["lots"] > out[e["date"]]["lots"]:
            out[e["date"]] = e
    return out


def usual_time(ev: list[Event]) -> tuple[int, int] | None:
    """Middle half of the main trade's clock time, when it is narrow (2 hours or less)."""
    m = sorted(minute(e) for e in main_day(ev).values())
    lo, hi = np.percentile(m, 25), np.percentile(m, 75)
    return (int(lo), int(hi)) if hi - lo <= 120 else None


def pairs(pat: dict[str, list[Event]]) -> list[dict[str, Any]]:
    """Patterns that trade together. Control = the same two patterns on different days (time-of-day habit only)."""
    clock = {s: {d: sorted({minute(e) for e in ev if e["date"] == d}) for d in {e["date"] for e in ev}}
             for s, ev in pat.items()}
    slugs, out = sorted(pat), []

    def near(x: list[float], y: list[float]) -> bool:
        return any(abs(a - b) <= PAIR_MIN for a in x for b in y)

    for i, a in enumerate(slugs):
        for b in slugs[i + 1:]:
            both = sorted(set(clock[a]) & set(clock[b]))
            hits = [d for d in both if near(clock[a][d], clock[b][d])]
            if len(hits) < PAIR_DAYS or len(hits) < 0.4 * len(both):
                continue
            cross = [near(clock[a][d], clock[b][e]) for d in both for e in both if d != e]
            chance = sum(cross) / len(cross) * len(both)
            if len(hits) >= PAIR_LIFT * max(chance, 0.5):
                out.append({"a": a, "b": b, "days": len(hits), "both": len(both), "chance": round(chance, 1)})
    return sorted(out, key=lambda p: -p["days"])


def rolls(pat: dict[str, list[Event]], events: list[Event]) -> list[dict[str, Any]]:
    """Old short strike -> new short strike, printed as one narrow spread on a later day of the same expiry."""
    spreads: dict[tuple, list[Event]] = defaultdict(list)
    for e in events:
        if e["kind"] == "vertical":
            spreads[(e["legs"][0][1], e["cp"])].append(e)
    out = []
    for slug, ev in pat.items():
        for e in ev:
            if e["kind"] != "vertical":
                continue
            exp, sign = e["legs"][0][1], 1 if e["cp"] == "C" else -1
            strike, lots, after, seen = e["legs"][e["near"]][2], e["lots"], e["at"], {e["key"]}
            while True:
                nxt = [x for x in spreads[(exp, e["cp"])] if x["at"] > after and x["date"] > e["date"]
                       and x["key"] not in seen and 0 < x["width"] <= ROLL_WIDTH * e["width"]
                       and strike in (x["legs"][0][2], x["legs"][1][2]) and lots / 2 <= x["lots"] <= lots * 2]
                nxt = [x for x in nxt if (max if sign > 0 else min)(x["legs"][0][2], x["legs"][1][2]) != strike]
                if not nxt:
                    break
                x = min(nxt, key=lambda y: y["at"])
                to = (max if sign > 0 else min)(x["legs"][0][2], x["legs"][1][2])
                out.append({"slug": slug, "date": x["date"], "at": x["at"], "from": strike, "to": to, "cp": e["cp"],
                            "lots": x["lots"], "opened": e["date"], "opened_lots": e["lots"], "price": x["price"],
                            "expiry": exp, "key": x["key"]})
                strike, after = to, x["at"]
                seen.add(x["key"])
    uniq: dict[tuple, dict[str, Any]] = {}
    for r in out:                                   # two openings on one strike: keep the closer size
        k = (r["date"], r["key"])
        if k not in uniq or abs(r["lots"] - r["opened_lots"]) < abs(uniq[k]["lots"] - uniq[k]["opened_lots"]):
            uniq[k] = r
    return sorted(uniq.values(), key=lambda r: r["at"])
