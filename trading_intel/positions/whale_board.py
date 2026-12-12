"""whale_board.py - created 2026-12-10 23:4x. Repeat whales on the cockpit: pure logic, no DB (loader: whale_board_data).

Mithil 12/10: "No telegram. Live tracker on cockpit for this like repeat trade whales, confidence of side of trade
assignment n verification by optiondepth data" + "I want whales, repeat flow that comes daily, weekly, monthly n
quarterly". Case: the "IB Whale" SPX Feb-19 7300/6900 put spread of 12/01 (+ ES options 12/09-12/10, not in our data).

Inputs = the position book's sightings (flow_player_sightings: one big package or line per session, SPX family, from
08/2026) plus today's big tape packages (live). For each sighting the side gets VOTES from separate methods:
    quote   - our own quote position of each leg's prints (at / inside the ask = bought, bid = sold); mid / outside = none
    tape    - the vendor's per-print buy / sell tag (Convex)
    convex  - Convex's day buy / sell volume of each leg (oi_chain_eod cvx_full*, SPX only, after 17:15)
    book    - the side the position book gave (OI-anchored; itself built from the tape, so half weight)
    od      - OptionsDepth customer position change at the strike (0DTE lines only - their charts are 0DTE)
    manual  - a hand override (data/whale_overrides.json), always wins
A package is read on its DEAR leg against its CHEAP leg (put spread: the higher strike; call spread: the lower), so
two legs tagged "sell" (the 12/01 1,200 x 1,200 blocks) give no vote instead of a wrong one.
Confidence: High = 2+ full votes one way and none against · Medium = one way only · Disputed = votes both ways ·
Unknown = no votes. OI change says opened / closed (size), never the side.

Cadence of a player (same shape again and again): median gap between its sessions - daily <= 1.6 sessions, weekly <= 10,
monthly <= 35, quarterly above; fewer than 3 sessions = one-off. Display only (CLAUDE.md rule 4): who is in the book,
not a signal.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date
from statistics import median

QP = {"in_hi": 1, "at_ask": 1, "in_lo": -1, "at_bid": -1}
AG = {"buy": 1, "sell": -1}
WEIGHT = {"manual": 9.0, "quote": 1.0, "convex": 1.0, "od": 1.0, "tape": 0.5, "book": 0.5}
FULL = ("quote", "convex", "od")          # independent full votes
BIG_PREMIUM = 20_000_000                  # a "whale" card: this much premium ...
BIG_LOTS = 3000                           # ... or this many spreads / contracts in one session (SPX)
CADENCE = (("daily", 1.6), ("weekly", 10.0), ("monthly", 35.0))
ITM_SINGLE = 5.0          # a single line 5%+ in the money is financing / stock replacement, not a whale view
ITM_SPREAD = 3.0          # a spread with BOTH legs 3%+ in the money: box / financing type (as far_flow)
WIDE_SPREAD = 0.08        # ... or a spread 8%+ of spot wide whose dear leg is 3%+ in the money (12/03 7000/8000 halves)
NAMES = {"single": "line", "vertical": "spread", "calendar": "calendar"}

def dear_cheap(cp: str, strike: float, strike2: float | None) -> tuple[float, float | None]:
    """Dear leg first: put spread = the higher strike, call spread = the lower."""
    if strike2 is None or strike2 == strike:
        return strike, None
    hi, lo = max(strike, strike2), min(strike, strike2)
    return (hi, lo) if cp == "P" else (lo, hi)


def package_vote(dear: float | None, cheap: float | None, single: bool) -> int:
    """+1 package bought, -1 sold, 0 no answer, from each leg's net signed lots (bought - sold) of one method."""
    if single:
        return 0 if not dear else (1 if dear > 0 else -1)
    d, c = dear or 0.0, cheap or 0.0
    if d > 0 > c or (d > 0 and c == 0) or (d == 0 and c < 0):
        return 1
    if d < 0 < c or (d < 0 and c == 0) or (d == 0 and c > 0):
        return -1
    return 0          # both legs the same way (or nothing): not a reading of a spread


def leg_nets(prints: list[dict]) -> tuple[float, float]:
    """(quote net, tape net) lots of one leg's prints."""
    q = sum(QP.get(p.get("quote_loc") or "", 0) * float(p.get("size") or 0) for p in prints)
    t = sum(AG.get(p.get("side") or "", 0) * float(p.get("size") or 0) for p in prints)
    return q, t


def confidence(votes: dict[str, int]) -> dict:
    """votes {method: +1 / -1 / 0} -> {side, label, score, agree, against}."""
    if votes.get("manual"):
        s = votes["manual"]
        return {"side": s, "label": "Manual", "score": WEIGHT["manual"], "agree": ["manual"], "against": []}
    score = sum(WEIGHT[k] * v for k, v in votes.items() if v)
    side = 1 if score > 0 else -1 if score < 0 else 0
    agree = [k for k, v in votes.items() if v and v == side]
    against = [k for k, v in votes.items() if v and v == -side]
    full_for = sum(1 for k in agree if k in FULL)
    full_against = sum(1 for k in against if k in FULL)
    if not any(votes.values()):
        label = "Unknown"
    elif side == 0 or (against and full_against >= full_for):
        label = "Disputed"
    elif full_for >= 2 and not against:
        label = "High"
    elif not against:
        label = "Medium"
    else:
        label = "Disputed" if full_against else "Medium"
    return {"side": side, "label": label, "score": round(score, 2), "agree": agree, "against": against}


def shape_key(s: dict) -> str:
    """Player key without the side (a wrong side must not split one trader into two)."""
    slug = s.get("player_slug") or ""
    if slug and not slug.startswith("auto-"):
        return slug
    parts = (slug[5:] if slug.startswith("auto-") else (s.get("fingerprint") or "")).split("-")
    if len(parts) >= 3:
        parts[2] = "x"
    return "auto-" + "-".join(parts)


def describe(shape: str, sample: dict) -> str:
    """Readable name for an unnamed shape: 'Put spread ~100 days, ~at the money, 400 wide'."""
    cp = {"P": "Put", "C": "Call"}.get(sample.get("cp") or "", "Option")
    st = NAMES.get(sample.get("structure") or "", sample.get("structure") or "trade")
    dte = sample.get("dte")
    otm = sample.get("otm_pct")
    where = ("~at the money" if otm is not None and abs(otm) < 1.5 else
             f"~{abs(otm):.0f}% {'below' if otm < 0 else 'above'}" if otm is not None else "")
    w = ""
    if sample.get("strike2") and sample.get("strike"):
        w = f", {abs(sample['strike'] - sample['strike2']):g} wide"
    return f"{cp} {st} ~{dte} days, {where}{w}".replace(", ,", ",").strip(", ")


def cadence(days: list[date], sessions: list[date]) -> dict:
    """Median gap in sessions between the player's distinct days -> daily / weekly / monthly / quarterly; fewer than 3
    sessions = one-off; 3+ sessions all inside 7 sessions = burst (an accumulation, filed with one-offs).
    active = seen within 3 gaps (or 10 sessions) of the newest session."""
    ds = sorted(set(days))
    idx = {d: i for i, d in enumerate(sorted(set(sessions)))}
    pos = [idx[d] for d in ds if d in idx]
    last_i = len(idx) - 1
    base = {"gap": None, "n": len(ds), "weekday": None, "next_in_sessions": None, "burst": False,
            "active": bool(pos) and last_i - pos[-1] <= 10}
    if len(pos) < 3:
        return {**base, "label": "one-off"}
    gaps = [b - a for a, b in zip(pos, pos[1:], strict=False)]
    g = float(median(gaps))
    if pos[-1] - pos[0] <= 7:
        return {**base, "label": "one-off", "burst": True, "gap": round(g, 1)}
    label = next((name for name, lim in CADENCE if g <= lim), "quarterly")
    wd = Counter(d.weekday() for d in ds).most_common(1)[0]
    weekday = "Mon Tue Wed Thu Fri".split()[wd[0]] if wd[1] >= max(3, 0.6 * len(ds)) else None
    return {**base, "label": label, "gap": round(g, 1), "weekday": weekday,
            "active": last_i - pos[-1] <= max(10, 3 * g),
            "next_in_sessions": max(0, round(g - (last_i - pos[-1])))}


def financing(cp: str, otm_dear: float | None, dear: float, cheap: float | None) -> bool:
    """Deep in-the-money line / spread = financing or stock replacement (otm_dear = dear strike / spot - 1, %)."""
    if otm_dear is None:
        return False
    itm = (lambda k_otm: k_otm if cp == "P" else -k_otm)   # % in the money (+)
    if cheap is None:
        return itm(otm_dear) >= ITM_SINGLE
    spot = dear / (1 + otm_dear / 100.0)
    if itm(otm_dear) >= ITM_SPREAD and abs(dear - cheap) >= WIDE_SPREAD * spot:
        return True         # a 1,000-wide spread with a deep in-the-money leg = one half of a box / financing roll
    return itm(otm_dear) >= ITM_SPREAD and itm((cheap / spot - 1) * 100) >= ITM_SPREAD


def box_keys(rows: list[dict]) -> set[tuple]:
    """Put spread + call spread on the same day, expiry and strikes, same size (5%) = a box (financing): both keys."""
    out = set()
    puts = [r for r in rows if r.get("cp") == "P" and r.get("cheap") is not None]
    calls = [r for r in rows if r.get("cp") == "C" and r.get("cheap") is not None]
    for p in puts:
        ks = {p["dear"], p["cheap"]}
        for c in calls:
            if (c["date"], c["expiry"]) == (p["date"], p["expiry"]) and {c["dear"], c["cheap"]} == ks:
                lp, lc = float(p.get("lots") or 0), float(c.get("lots") or 0)
                if lp and lc and abs(lp - lc) <= 0.05 * max(lp, lc):
                    out.add((p["date"], p["expiry"], "P", p["dear"], p["cheap"]))
                    out.add((c["date"], c["expiry"], "C", c["dear"], c["cheap"]))
    return out


# ------------------------------------------------------------------ value of a line / spread (Black-Scholes)
def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs(spot: float, k: float, t: float, iv: float, cp: str, r: float = 0.04) -> float:
    if t <= 0 or iv <= 0:
        return max(0.0, (k - spot) if cp == "P" else (spot - k))
    v = iv * math.sqrt(t)
    d1 = (math.log(spot / k) + (r + iv * iv / 2) * t) / v
    d2 = d1 - v
    if cp == "C":
        return spot * _ncdf(d1) - k * math.exp(-r * t) * _ncdf(d2)
    return k * math.exp(-r * t) * _ncdf(-d2) - spot * _ncdf(-d1)


def unit_value(cp: str, dear: float, cheap: float | None, spot: float, t: float, iv_d: float | None,
               iv_c: float | None) -> float | None:
    """Model value of one package in index points (dear - cheap)."""
    if not spot or iv_d is None:
        return None
    v = bs(spot, dear, t, iv_d, cp)
    if cheap is not None:
        if iv_c is None:
            return None
        v -= bs(spot, cheap, t, iv_c, cp)
    return v


def whale_card(lines: list[dict], spot: float | None, today: date, ivs: dict, oi_now: dict, mult: int = 100) -> dict:
    """One exact package (expiry, dear, cheap, cp) seen on one or more sessions -> its running position.

    lines: resolved sightings oldest first, each {date, lots, side, conf, cost_pts, action}. Position = sum(side x lots)
    of every line whose side is known; cost = their average cost in points; value = model at today's spot / IV."""
    f = lines[0]
    cp, dear, cheap, exp = f["cp"], f["dear"], f["cheap"], f["expiry"]
    pos = 0.0
    cost_num = cost_den = 0.0
    for ln in lines:
        if not ln["side"]:
            continue
        pos += ln["side"] * ln["lots"]
        if ln.get("cost_pts") is not None and ln["side"] == (1 if pos >= 0 else -1):
            cost_num += ln["cost_pts"] * ln["lots"]
            cost_den += ln["lots"]
    avg = cost_num / cost_den if cost_den else None
    t = max(0.0, (exp - today).days / 365.0)
    val = unit_value(cp, dear, cheap, spot or 0.0, t, ivs.get(dear), ivs.get(cheap)) if spot else None
    pnl = (val - avg) * pos * mult if (val is not None and avg is not None) else None
    width = abs(dear - cheap) if cheap is not None else None
    maxv = width * abs(pos) * mult if width is not None else None
    return {"cp": cp, "expiry": exp.isoformat(), "dear": dear, "cheap": cheap, "position": pos,
            "avg_cost": None if avg is None else round(avg, 2), "value_now": None if val is None else round(val, 2),
            "pnl_usd": None if pnl is None else round(pnl), "max_usd": maxv,
            "oi_now": {str(k): v for k, v in oi_now.items()}}


# ------------------------------------------------------------------ when it trades (ETF / algo fingerprint)
# [stated] Mithil 12/10 23:35: some of this flow prints 16:00-16:15 (SPX / SPY / QQQ options trade until 16:15) and the
# goal is to spot repeat ETF / algo programs - their clock is part of their fingerprint.
WHEN = (("overnight", "00:00", "09:30"), ("open", "09:30", "10:00"), ("day", "10:00", "15:45"),
        ("close", "15:45", "16:00"), ("after bell", "16:00", "16:16"), ("late", "16:16", "23:59"))


def when_profile(prints: list[dict]) -> dict:
    """Size share of prints per time bucket (ET wall clock) + the dominant bucket."""
    tot: dict[str, float] = defaultdict(float)
    for p in prints:
        ts = p.get("ts")
        if ts is None:
            continue
        hm = ts.strftime("%H:%M")
        b = next((n for n, a, z in WHEN if a <= hm < z), "late")
        tot[b] += float(p.get("size") or 0)
    n = sum(tot.values())
    if not n:
        return {"share": {}, "label": None}
    share = {b: round(v / n, 3) for b, v in tot.items()}
    return {"share": share, "label": when_label(share)}


def when_label(share: dict) -> str | None:
    if not share:
        return None
    b, v = max(share.items(), key=lambda kv: kv[1])
    return b if v >= 0.6 else "mixed"


def group_whales(lines: list[dict]) -> dict[tuple, list[dict]]:
    out: dict[tuple, list[dict]] = defaultdict(list)
    for ln in sorted(lines, key=lambda x: x["date"]):
        out[(ln["cp"], ln["expiry"], ln["dear"], ln["cheap"])].append(ln)
    return out
