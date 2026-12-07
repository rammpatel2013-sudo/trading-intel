"""SPX spread packages from the tape: fills -> verticals / calendars -> side -> open / close / roll (2026-11-21).

Why (Mithil 2026-11-20/21): spreads are about two-thirds of SPX option volume and their legs net out, so the
ledger must hold them as PACKAGES, not as separate directional legs; and closing / rolling / opening a package
is what moves intermediate-term positioning (VolSignals' 11/19 example: ~7,900 lots of the Nov 27 6975/7000
put spread bought back and the Jan 15 6775/6800 put spread sold, 14:18-14:26 ET).

Method (checked on that 11/19 roll):
1. FILL = prints in the same second with the same size on >= 2 contracts (every leg of a package fill prints
   with the fill's quantity). The vendor/guessed ``leg_group`` is NOT used: on 11/19 the guessed groups lumped
   40+ unrelated legs together.
2. A fill on 2 contracts, same expiry + call/put, 2 strikes = VERTICAL; same strike, 2 expiries = CALENDAR;
   4 contracts = 2 expiries x 2 strikes, same call/put = two verticals traded together = ROLL candidate.
   A BOX (call + put vertical, same strikes and expiry) is financing with no market exposure and is skipped.
3. Fills of the same structure within CLUSTER_MIN minutes are one package EVENT.
4. SIDE once per vertical/calendar event (never per leg - per-leg aggressor tags are unreliable inside
   packages): vote = (quote position of the dear leg - of the cheap leg) + AGG_W x (aggressor of dear - of
   cheap), size-weighted; quote position in_hi = +1, in_lo = -1, mid / outside = 0. vote > 0 = BOUGHT
   (long the dear leg), < 0 = SOLD, 0 = undecided. On 11/19: Nov 27 +404 (bought back), Jan 15 -2,872 (sold).
5. ACTION from the next-session OI change of the legs (dOI / size, clipped to +-1, averaged over the legs):
   >= +OPEN_CUT open, <= -CLOSE_CUT close, else unknown. A roll pair = close on one expiry + open on the
   other in the same event; the open half gets ``roll_key`` = the close half's key (holder carried). Rolls can
   be done for a debit or a credit; the net price is NOT used to decide them.
6. RATIO spreads (Mithil 2026-11-23: "look for 1:2"): a fill whose 2 legs (same expiry + call/put, 2 strikes)
   print in the same second with DIFFERENT sizes in a small whole-number ratio (1:2, 1:3, 2:3 and the reverse)
   is one RATIO package, e.g. buy 500 7000C / sell 1000 7050C = ``ratio1x2``. ``size`` = dear-leg lots, the cheap
   leg carries size x ``ratio``. Side / action are read per lot of each leg, so the bigger leg can't outvote.
7. (2026-12-07, X-harvest 1.2) MULTI-LEG packages. VolSignals 11/30: the Jan 8 "$18bn bullish bet" was ONE print of five
   legs - put spread 7,325/7,350 + call spreads 7,375/7,400 and 7,375/7,425 - and two earlier ones on 11/24 and 11/25
   were put spread + call spread struck around the index (iron-condor shape). Before this rule a put spread + call
   spread in one second was taken for a BOX and skipped, and 5-leg seconds were dropped, so the book signed those legs
   one by one from quote tags (2 of 5 right on 11/30). Now:
   * a call + put pair of verticals is a box ONLY when both use the same two strikes (else two verticals);
   * a second with 3+ contracts whose lot totals split exactly into verticals per expiry + call/put (2 strikes with
     equal lots, or 3 strikes where one strike's lots = the other two together: 7,375C 14k = 7,400C 11k + 7,425C 3k,
     or a fly) is one package;
   * every vertical of one same-expiry package gets ONE side: the size-weighted sum of the verticals' votes (each read
     as "bought the dear leg"). Calendars / rolls across expiries keep a side per vertical (close one, open the other).
Pure functions (no DB): the job ``trading_intel.scheduler.jobs.pos_packages`` feeds them.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from fractions import Fraction

CLUSTER_MIN = 10        # fills of the same structure within 10 minutes = one package event
AGG_W = 0.5             # weight of the aggressor tag vs the quote position
OPEN_CUT = 0.5          # mean dOI/size >= +0.5 -> open
CLOSE_CUT = 0.5         # mean dOI/size <= -0.5 -> close
LOC = {"in_hi": 1, "in_lo": -1}
AGG = {"buy": 1, "sell": -1}
RATIOS = {Fraction(2), Fraction(3), Fraction(1, 2), Fraction(1, 3), Fraction(3, 2), Fraction(2, 3)}

Leg = tuple  # (root, expiry: date, strike: float, cp: 'C'|'P')


@dataclass
class Event:
    structure: str                 # vertical / calendar
    legs: tuple                    # (dear_leg, cheap_leg)
    first_ts: datetime
    last_ts: datetime
    size: int = 0                  # package lots
    vote: float = 0.0
    net_x: float = 0.0             # sum(net price x lots), net = dear - cheap
    fills: int = 0
    roll_with: set = field(default_factory=set)   # keys of verticals traded in the same 4-leg fills
    ratio: Fraction = Fraction(1)  # cheap-leg lots per dear-leg lot (1 = plain vertical / calendar)

    @property
    def side(self) -> int:
        return 1 if self.vote > 0 else (-1 if self.vote < 0 else 0)

    @property
    def net(self) -> float | None:
        return round(self.net_x / self.size, 4) if self.size else None

    @property
    def key(self) -> str:
        (r1, e1, k1, c1), (r2, e2, k2, c2) = self.legs
        return f"{self.structure}|{r1}|{e1}|{k1:g}{c1}|{r2}|{e2}|{k2:g}{c2}|{self.first_ts:%H%M%S}"


def decompose(lots: dict) -> list[tuple[Leg, Leg, int]] | None:
    """Lot totals {leg: lots} of one second -> verticals [(leg_a, leg_b, lots)] when EVERY leg is used exactly:
    per (expiry, call/put) either 2 strikes with equal lots, or 3 strikes where one strike's lots = the other two
    together (shared leg: fly, or 7,375C vs 7,400C + 7,425C). None otherwise; [] for a box (financing)."""
    grp: dict = defaultdict(list)
    for lg, n in lots.items():
        grp[(lg[0], lg[1], lg[3])].append((lg, int(n)))
    if len(grp) == 2 and len({(k[0], k[1]) for k in grp}) == 1:  # call + put, same expiry: box test
        ks = [sorted(lg[2] for lg, _ in v) for v in grp.values()]
        ns = {n for v in grp.values() for _, n in v}
        if ks[0] == ks[1] and len(ks[0]) == 2 and len(ns) == 1:
            return []
    out = []
    for legs in grp.values():
        legs.sort(key=lambda x: x[0][2])
        if len(legs) == 2 and legs[0][1] == legs[1][1] and legs[0][1] > 0:
            out.append((legs[0][0], legs[1][0], legs[0][1]))
            continue
        if len(legs) == 3:
            hit = None
            for i in range(3):
                others = [legs[j] for j in range(3) if j != i]
                if legs[i][1] == others[0][1] + others[1][1] and others[0][1] > 0 and others[1][1] > 0:
                    hit = [(legs[i][0], o[0], o[1]) for o in others]
                    break
            if hit:
                out.extend(hit)
                continue
        return None
    return out or None


def _multi_seconds(prints: list[dict]) -> dict:
    """{second: prints} for seconds with >= 3 contracts whose lot totals decompose into verticals (rule 7)."""
    by: dict = defaultdict(list)
    for p in prints:
        if not p.get("size") or p.get("price") is None or p.get("strike") is None:
            continue
        by[p["ts"].replace(microsecond=0)].append(p)
    out = {}
    for sec, grp in by.items():
        lots: dict = defaultdict(int)
        for p in grp:
            lots[(p["root"], p["expiry"], float(p["strike"]), p["cp"])] += int(p["size"])
        if len(lots) >= 3 and decompose(lots):
            out[sec] = grp
    return out


def _fills(prints: list[dict]) -> list[list[dict]]:
    """Group prints by (second, size); keep groups on >= 2 contracts with the same number of prints per contract.
    Seconds that form one multi-leg package (rule 7) are kept whole instead."""
    multi = _multi_seconds(prints)
    by: dict = defaultdict(list)
    for p in prints:
        if not p.get("size") or p.get("price") is None or p.get("strike") is None:
            continue
        if p["ts"].replace(microsecond=0) in multi:
            continue
        by[(p["ts"].replace(microsecond=0), int(p["size"]))].append(p)
    out = []
    for grp in by.values():
        per: dict = defaultdict(list)
        for p in grp:
            per[(p["root"], p["expiry"], float(p["strike"]), p["cp"])].append(p)
        if len(per) >= 2 and len({len(v) for v in per.values()}) == 1:
            out.append(grp)
    return out + list(multi.values()) + _ratio_fills([p for p in prints if p["ts"].replace(microsecond=0) not in multi])


def leg_ratio(a_lots: float, b_lots: float) -> Fraction | None:
    """b / a as an allowed ratio (1:2, 1:3, 2:3 and reverses); None when equal or not a clean ratio."""
    if a_lots <= 0 or b_lots <= 0 or a_lots == b_lots:
        return None
    r = Fraction(int(b_lots), int(a_lots))
    return r if r in RATIOS else None


def ratio_of(structure: str | None) -> float:
    """Cheap-leg lots per dear-leg lot from a stored structure name ('ratio1x2' -> 2.0); 1.0 for anything else."""
    if not structure or not structure.startswith("ratio"):
        return 1.0
    try:
        d, c = structure[5:].split("x")
        return int(c) / int(d)
    except ValueError:
        return 1.0


def _ratio_fills(prints: list[dict]) -> list[list[dict]]:
    """Seconds with exactly 2 contracts (same expiry + call/put, 2 strikes) whose lot totals form a ratio."""
    by: dict = defaultdict(list)
    for p in prints:
        if not p.get("size") or p.get("price") is None or p.get("strike") is None:
            continue
        by[p["ts"].replace(microsecond=0)].append(p)
    out = []
    for grp in by.values():
        per: dict = defaultdict(int)
        for p in grp:
            per[(p["root"], p["expiry"], float(p["strike"]), p["cp"])] += int(p["size"])
        if len(per) != 2:
            continue
        (a, la), (b, lb) = per.items()
        if a[1] != b[1] or a[3] != b[3] or a[2] == b[2]:
            continue
        if leg_ratio(la, lb) is not None:
            out.append(grp)
    return out


def _leg_stats(ps: list[dict]) -> tuple[float, float, float, int]:
    lots = sum(int(p["size"]) for p in ps)
    px = sum(float(p["price"]) * int(p["size"]) for p in ps) / lots
    loc = sum(LOC.get(p.get("quote_loc") or "", 0) * int(p["size"]) for p in ps)
    agg = sum(AGG.get(p.get("side") or "", 0) * int(p["size"]) for p in ps)
    return px, loc, agg, lots


def _pairs(per: dict) -> list[tuple[str, Leg, Leg]]:
    """Split a fill's legs into verticals / calendars. Returns (structure, leg_a, leg_b) - order not yet dear/cheap."""
    legs = list(per)
    if len(legs) == 2:
        a, b = legs
        if a[1] == b[1] and a[3] == b[3] and a[2] != b[2]:
            return [("vertical", a, b)]
        if a[2] == b[2] and a[3] == b[3] and a[1] != b[1]:
            return [("calendar", a, b)]
        return []
    if len(legs) == 4:
        byexp: dict = defaultdict(list)
        for lg in legs:
            byexp[(lg[1], lg[3])].append(lg)
        # box = call + put vertical on the SAME strikes and expiry: financing, no market exposure -> skipped.
        # (2026-12-07) a put spread + call spread on different strikes (iron-condor shape) is two real verticals.
        if len(byexp) == 2 and len({k[0] for k in byexp}) == 1:
            strikes = [sorted(lg[2] for lg in v) for v in byexp.values()]
            if strikes[0] == strikes[1]:
                return []
        if len(byexp) == 2 and all(len(v) == 2 and v[0][2] != v[1][2] for v in byexp.values()):
            return [("vertical", v[0], v[1]) for v in byexp.values()]
    return []


def events_for_day(prints: list[dict]) -> list[Event]:
    """prints: dicts with ts (naive Eastern), root, expiry (date), strike, cp, side, price, size, quote_loc."""
    events: dict = {}           # (structure, legs) -> list[Event] (time-ordered clusters)
    for grp in sorted(_fills(prints), key=lambda g: g[0]["ts"]):
        per: dict = defaultdict(list)
        for p in grp:
            per[(p["root"], p["expiry"], float(p["strike"]), p["cp"])].append(p)
        multi = None
        if len(per) >= 3:
            multi = decompose({lg: sum(int(p["size"]) for p in ps) for lg, ps in per.items()})
        pairs = [(("vertical", a, b), n) for a, b, n in multi] if multi else [(x, None) for x in _pairs(per)]
        legs_read = []
        for (structure, a, b), n_lots in pairs:
            sa, sb = _leg_stats(per[a]), _leg_stats(per[b])
            dear, cheap, sd, sc = (a, b, sa, sb) if sa[0] >= sb[0] else (b, a, sb, sa)
            ratio = leg_ratio(sd[3], sc[3]) if (structure == "vertical" and n_lots is None) else None
            if ratio is not None:
                structure = f"ratio{ratio.denominator}x{ratio.numerator}"
            ratio = ratio or Fraction(1)
            lots = n_lots if n_lots is not None else (sd[3] if ratio != 1 else min(sd[3], sc[3]))
            # per-lot quote / aggressor read of each leg, scaled to package lots: the bigger leg can't outvote
            v = (sd[1] / sd[3] - sc[1] / sc[3]) + AGG_W * (sd[2] / sd[3] - sc[2] / sc[3])
            legs_read.append([structure, dear, cheap, sd, sc, ratio, lots, v])
        # rule 7: one side for every vertical of a same-expiry multi-leg package (size-weighted vote)
        if len(legs_read) >= 2 and len({(x[1][0], x[1][1]) for x in legs_read}) == 1 and all(
            x[0] == "vertical" for x in legs_read
        ):
            tot = sum(x[6] for x in legs_read)
            joint = sum(x[6] * x[7] for x in legs_read) / tot if tot else 0.0
            for x in legs_read:
                x[7] = joint
        made = []
        for structure, dear, cheap, sd, sc, ratio, lots, v in legs_read:
            t = min(p["ts"] for p in grp)
            lst = events.setdefault((structure, (dear, cheap)), [])
            ev = lst[-1] if lst and (t - lst[-1].last_ts).total_seconds() <= CLUSTER_MIN * 60 else None
            if ev is None:
                ev = Event(structure, (dear, cheap), t, t, ratio=ratio)
                lst.append(ev)
            ev.last_ts = max(ev.last_ts, t)
            ev.size += lots
            ev.fills += 1
            ev.vote += lots * v
            ev.net_x += (sd[0] - float(ratio) * sc[0]) * lots
            made.append(ev)
        if len(made) == 2 and made[0].legs[0][1] != made[1].legs[0][1]:   # two expiries = roll candidate
            made[0].roll_with.add(id(made[1]))
            made[1].roll_with.add(id(made[0]))
    return [e for lst in events.values() for e in lst]


def oi_score(ev: Event, doi: dict) -> float | None:
    """Mean over the legs of clip(dOI / lots, -1, 1); None when a leg's OI change is unknown."""
    if not ev.size:
        return None
    vals = []
    for lg, mult in zip(ev.legs, (1.0, float(ev.ratio))):
        d = doi.get(lg)
        if d is None:
            return None
        vals.append(max(-1.0, min(1.0, d / (ev.size * mult))))
    return round(sum(vals) / len(vals), 3)


def classify(events: list[Event], doi: dict) -> list[dict]:
    """Rows for pos_packages: action open / close / roll_close / roll_open / unknown, roll_key links the halves."""
    byid = {id(e): e for e in events}
    rows = []
    for e in events:
        sc = oi_score(e, doi)
        act = "unknown" if sc is None else ("open" if sc >= OPEN_CUT else ("close" if sc <= -CLOSE_CUT else "unknown"))
        rows.append({"ev": e, "action": act, "oi_score": sc, "roll_key": None})
    rid = {id(r["ev"]): r for r in rows}
    for r in rows:
        e = r["ev"]
        for oid in e.roll_with:
            o = rid.get(oid)
            if not o:
                continue
            if r["action"] == "close" and o["action"] in ("open", "unknown") and o["ev"].legs[0][1] != e.legs[0][1]:
                r["action"] = "roll_close"
                o["action"] = "roll_open"
                o["roll_key"] = e.key
                r["roll_key"] = byid[oid].key
    return rows


def to_et(ts: datetime, trade_date: date, utc_until: date | None = None) -> datetime:
    """tas_prints.ts is naive Eastern for every session. It was naive UTC up to 2026-11-19 until alembic 0095
    (2026-12-05) converted those rows, so this is the identity now; ``utc_until`` is kept for old snapshots."""
    if utc_until is None or trade_date > utc_until:
        return ts
    from zoneinfo import ZoneInfo
    return ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None)
