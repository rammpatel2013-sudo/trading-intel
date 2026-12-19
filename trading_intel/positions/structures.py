"""Whole SPX option structures from the tape - flies, condors, ratios, calendars, iron flies (2026-12-19).

Why (Mithil 12/18-12/19): the Dec 31 7200/7250/7300 call fly (1,700 @ $3.75 on 12/14, 1,800 @ $2.90 on 12/15) was in
the tape, grouped and priced to the cent, but every reader cut it apart: the big-trades report dropped it (legs not
within 75% of each other's size), pos_packages paired the wings as a 7200/7300 "vertical" and left the body as a single,
and flow_players gave one buyer three different auto slugs with the side flipping day to day. "Tracking this structure
is important: when they close it, it moves the market, and it is how we find repeated systematic traders."

Rules (read-only tests 12/19 on 19 sessions, doc claude/fly-miss-root-cause-20261219.md, version "D"):
1. Start from the stored ``leg_group`` (prints the vendor tied together, +-2 s), then split it into CLUSTERS: prints
   <= CLUSTER_MS apart. The vendor group glues unrelated trades (0DTE 3-lot calls stuck to an Aug put fly); 50 ms
   cuts that from 28% of packages to 8%.
2. Re-join clusters of the same leg_group <= REJOIN_S apart when they share a contract (late fills of a leg) or every
   leg of the new cluster sits on the package's size base x1-4 (+-10%) and that base is >= 10 lots (the 7050 straddle
   calendar printed its call and put halves 0.3 s apart).
3. Legs under DUST of the package's biggest leg are split off as loose prints (kept in tas_prints, never dropped).
   Legs that came in a re-joined cluster must also fit the size base; legs printed in the first cluster always stay
   (11/25 Jan 8 iron condor 11k calls / 14k puts is one trade).
4. Kind by shape (no size-match rule): vertical, ratio, fly (1:2:1 even wings), bfly (other 3-leg), condor, iron
   (2 calls + 2 puts), calendar (more than one expiry), straddle, rr (call + put, two strikes), multi, box. FINANCING =
   a box in every expiry, or C + P at the same two strikes across expiries (box-roll halves), or half or more of the legs
   deep in the money (> 7%). Financing is recorded, never sighted as a trader.
5. One SIDE per package: the package price in its debit orientation vs its mid: z = (price - mid) / half-spread;
   z > +Z_CUT bought, < -Z_CUT sold, else 0. Mid = each leg's OWN quote at its prints (tas_prints.bid / ask, kept
   since 12/19, any strike); before that, the nearest Convex quote snapshot (every 30 min, near spot only),
   delta-adjusted to the print's spot.
   Big complex blocks often fill at mid (12/14 fly $3.75 vs $3.81) -> side 0 is normal and honest.
6. ACTION from the next session's OI change, like pos_packages: mean over legs of clip(dOI / leg lots) >= +0.5 open,
   <= -0.5 close.
7. POSITION key = expiry + strikes + call/put + size ratio, without side: every add and every close of the same
   structure links to it (the fly: 12/14, 12/15 x6, 12/17 sold 461).
8. TRADER fingerprint = players.fingerprint taken at the position's FIRST sighting and kept (DTE / % OTM buckets move
   with spot and time; re-bucketing split the fly buyer into 4 prints).
Pure functions (no DB); the job ``trading_intel.scheduler.jobs.pos_packages`` feeds them and writes the rows.
"""

from __future__ import annotations

import bisect
import hashlib
import itertools
import json
from collections import defaultdict
from datetime import date, datetime

CLUSTER_MS = 50      # prints this close (ms) are one cluster
REJOIN_S = 1.0       # clusters of one leg_group this close (s) may be one package
DUST = 0.05          # a leg under 5% of the biggest leg is a loose print
FIT_TOL = 0.10       # size-base fit tolerance (x1-4, +-10% + 1 lot)
MIN_BASE = 10        # packages whose biggest leg is under 10 lots are not recorded
Z_CUT = 0.2          # package price vs mid, in half-spreads
QUOTE_AGE_S = 1900   # quote snapshot at most ~31 min old
DEEP_ITM = 0.07      # financing leg: call strike < spot x 0.93 / put strike > spot x 1.07
MAX_SIDE_LEGS = 6    # orientation search is 2^legs; bigger packages keep side 0
SHORT = {
    "vertical": "vertical", "ratio": "ratio", "fly": "fly", "bfly": "bfly", "condor": "condor", "iron": "iron",
    "calendar": "calendar", "straddle": "straddle", "rr": "rr", "multi": "multi", "box": "box",
}
FP_STRUCT = {"vertical": "vert", "ratio": "rati", "fly": "fly", "bfly": "bfly", "condor": "cond", "iron": "iron",
             "calendar": "cale", "straddle": "stra", "rr": "rr", "multi": "mult", "box": "box"}

Contract = tuple  # (root, expiry: date, strike: float, cp)


def _c(p: dict) -> Contract:
    return (p["root"], p["expiry"], float(p["strike"]), p["cp"])


def clusters(prints: list[dict]) -> list[tuple[list[dict], set]]:
    """[(package prints, contracts of its first cluster)] from prints carrying ``leg_group`` (rules 1-2)."""
    by: dict = defaultdict(list)
    for p in prints:
        if p.get("leg_group") and p.get("size") and p.get("price") is not None and p.get("strike") is not None:
            by[p["leg_group"]].append(p)
    out = []
    for grp in by.values():
        grp.sort(key=lambda p: p["ts"])
        cl, cur = [], [grp[0]]
        for p in grp[1:]:
            if (p["ts"] - cur[-1]["ts"]).total_seconds() * 1000 <= CLUSTER_MS:
                cur.append(p)
            else:
                cl.append(cur)
                cur = [p]
        cl.append(cur)
        pkgs: list[dict] = []
        for c in cl:
            legs = legs_of(c)
            cs = set(legs)
            base = _base(legs)
            hit = None
            for P in reversed(pkgs):
                if (c[0]["ts"] - P["t1"]).total_seconds() > REJOIN_S:
                    continue
                if cs & P["set"] or (P["base"] >= MIN_BASE and all(_fits(lg["sz"], P["base"]) for lg in legs.values())):
                    hit = P
                    break
            if hit:
                hit["prints"] += c
                hit["set"] |= cs
                hit["t1"] = c[-1]["ts"]
            else:
                pkgs.append({"prints": list(c), "set": cs, "t1": c[-1]["ts"], "base": base, "first": cs})
        out += [(P["prints"], P["first"]) for P in pkgs]
    return out


def legs_of(prints: list[dict]) -> dict[Contract, dict]:
    """{contract: {sz, prem, px (vwap), t0, t1, spot, prints}}."""
    out: dict = {}
    for p in prints:
        k = _c(p)
        x = out.setdefault(k, {"sz": 0, "prem": 0.0, "t0": p["ts"], "t1": p["ts"], "spot": p.get("spot"), "prints": 0,
                               "qb": 0.0, "qa": 0.0, "qn": 0})
        n = int(p["size"])
        x["sz"] += n
        x["prem"] += float(p["price"]) * n * 100
        x["t0"], x["t1"] = min(x["t0"], p["ts"]), max(x["t1"], p["ts"])
        x["prints"] += 1
        if x["spot"] is None:
            x["spot"] = p.get("spot")
        b, a = p.get("bid"), p.get("ask")
        if b is not None and a is not None and a > 0 and a >= b:
            x["qb"] += float(b) * n
            x["qa"] += float(a) * n
            x["qn"] += n
    for x in out.values():
        x["px"] = round(x["prem"] / (100 * x["sz"]), 4) if x["sz"] else None
        # the leg's own quote at its prints (size-weighted); None unless every print carried one
        x["bid"] = x["qb"] / x["qn"] if x["qn"] and x["qn"] == x["sz"] else None
        x["ask"] = x["qa"] / x["qn"] if x["qn"] and x["qn"] == x["sz"] else None
    return out


def _fits(sz: float, base: float) -> bool:
    return base > 0 and any(abs(sz - n * base) <= FIT_TOL * n * base + 1 for n in (1, 2, 3, 4))


def _base(legs: dict) -> int:
    mx = max(x["sz"] for x in legs.values())
    return min(x["sz"] for x in legs.values() if x["sz"] >= DUST * mx)


def core(legs: dict, first: set) -> dict:
    """Rule 3: drop dust legs; legs joined from later clusters must fit the size base."""
    mx = max(x["sz"] for x in legs.values())
    keep = {k: x for k, x in legs.items() if x["sz"] >= DUST * mx}
    base = min(x["sz"] for x in keep.values())
    return {k: x for k, x in keep.items() if k in first or _fits(x["sz"], base)}


def _box(keys: set) -> bool:
    ks = {k for k, _ in keys}
    return len(ks) == 2 and all((k, c) in keys for k in ks for c in "CP")


def financing(legs: dict) -> bool:
    by: dict = defaultdict(set)
    for (_r, e, k, cp) in legs:
        by[e].add((k, cp))
    if all(_box(s) for s in by.values()) or _box({(k, cp) for (_r, _e, k, cp) in legs}):
        return True
    spot = next((x["spot"] for x in legs.values() if x.get("spot")), None)
    if not spot:
        return False
    deep = sum(1 for (_r, _e, k, cp) in legs if (cp == "C" and k < spot * (1 - DEEP_ITM)) or (cp == "P" and k > spot * (1 + DEEP_ITM)))
    return deep * 2 >= len(legs)


def kind(legs: dict) -> str:
    """Rule 4 - shape of the package (box = financing)."""
    if financing(legs):
        return "box"
    keys = sorted(legs, key=lambda k: (k[1], k[3], k[2]))
    exps, cps, n = {k[1] for k in keys}, {k[3] for k in keys}, len(keys)
    base = min(x["sz"] for x in legs.values())
    if len(exps) > 1:
        return "calendar"
    if n == 2:
        a, b = keys
        if a[3] == b[3]:
            return "vertical" if round(legs[a]["sz"] / base) == round(legs[b]["sz"] / base) else "ratio"
        return "straddle" if a[2] == b[2] else "rr"
    if n == 3 and len(cps) == 1:
        ks = [k[2] for k in keys]
        r = [round(legs[k]["sz"] / base) for k in keys]
        return "fly" if r == [1, 2, 1] and ks[1] - ks[0] == ks[2] - ks[1] else "bfly"
    if n == 4:
        if len(cps) == 1:
            return "condor"
        c = [k for k in keys if k[3] == "C"]
        if len(c) == 2:
            return "iron"
    return "multi"


KEY_MAX = 200  # pos_packages.position_key is String(200)


def position_key(legs: dict) -> str:
    """Rule 7: expiry + strike + cp + size ratio per leg, no side. 2026-12-19 fix: keys over KEY_MAX (8%+ of
    packages - big multi-leg groups, up to 2,232 chars) made Postgres refuse the whole day; they are cut to fit and
    end in a hash of the full key, so the same structure still gets the same key."""
    base = min(x["sz"] for x in legs.values())
    parts = [f"{r}|{e:%Y-%m-%d}|{k:g}{cp}x{max(1, round(x['sz'] / base))}"
             for (r, e, k, cp), x in sorted(legs.items(), key=lambda kv: (kv[0][1], kv[0][3], kv[0][2], kv[0][0]))]
    key = " ".join(parts)
    if len(key) <= KEY_MAX:
        return key
    tag = " #" + hashlib.sha1(key.encode()).hexdigest()[:16]
    return key[: KEY_MAX - len(tag)] + tag


def orientation(legs: dict, k: str) -> tuple[tuple, float] | None:
    """(signs per leg in ``legs`` order, debit price per base lot): the smallest positive net price with mixed signs
    (a straddle / rr is taken long both legs). None for financing or > MAX_SIDE_LEGS legs."""
    if k == "box" or len(legs) > MAX_SIDE_LEGS:
        return None
    vals = list(legs.values())
    base = min(x["sz"] for x in vals)
    n = [x["sz"] / base for x in vals]
    if k in ("straddle", "rr"):
        o = tuple([1] * len(vals))
        return o, round(sum(ni * x["px"] for ni, x in zip(n, vals)), 4)
    best = None
    for o in itertools.product((1, -1), repeat=len(vals)):
        if len(set(o)) == 1:
            continue
        pr = sum(oi * ni * x["px"] for oi, ni, x in zip(o, n, vals))
        if pr > 0 and (best is None or pr < best[1]):
            best = (o, round(pr, 4))
    return best


def quote_book(rows) -> dict:
    """{contract: ([ts...], [(bid, ask, delta, spot)...])} from (ts, root, expiry, strike, cp, bid, ask, delta, spot)."""
    tmp: dict = defaultdict(list)
    for ts, root, exp, k, cp, b, a, de, sp in rows:
        if b is None or a is None or exp is None or k is None:
            continue
        ts = ts.replace(tzinfo=None) if getattr(ts, "tzinfo", None) else ts
        exp = exp if isinstance(exp, date) else date.fromisoformat(str(exp)[:10])
        tmp[(root, exp, float(k), cp)].append((ts, float(b), float(a), float(de or 0.0), sp))
    out = {}
    for key, v in tmp.items():
        v.sort(key=lambda x: x[0])
        out[key] = ([x[0] for x in v], [x[1:] for x in v])
    return out


def side_z(legs: dict, o: tuple, debit: float, quotes: dict, t: datetime) -> float | None:
    """Rule 5: z of the package price vs its mid; None without a quote on every leg. Tape quotes (the prints' own
    bid / ask) first; else the quote snapshot, delta-adjusted."""
    vals = list(legs.items())
    base = min(x["sz"] for _, x in vals)
    if all(x.get("bid") is not None for _, x in vals):
        mid = sum(oi * (x["sz"] / base) * (x["bid"] + x["ask"]) / 2 for oi, (_k, x) in zip(o, vals))
        hs = sum((x["sz"] / base) * (x["ask"] - x["bid"]) / 2 for _k, x in vals)
        return round((debit - mid) / hs, 3) if hs > 0 else None
    mid = hs = 0.0
    for oi, (key, x) in zip(o, vals):
        q = quotes.get(key)
        if not q:
            # SPX / SPXW share a chain in the snapshot: try the sibling root
            q = quotes.get(("SPXW" if key[0] == "SPX" else "SPX",) + key[1:])
        if not q:
            return None
        i = bisect.bisect_right(q[0], t) - 1
        if i < 0 or (t - q[0][i]).total_seconds() > QUOTE_AGE_S:
            return None
        b, a, de, sp = q[1][i]
        ni = x["sz"] / base
        m = (b + a) / 2 + (de * ((x.get("spot") or sp) - sp) if sp else 0.0)
        mid += oi * ni * m
        hs += ni * (a - b) / 2
    if hs <= 0:
        return None
    return round((debit - mid) / hs, 3)


def oi_action(legs: dict, doi: dict) -> tuple[str, float | None]:
    """Rule 6."""
    if not doi:
        return "unknown", None
    vals = []
    for key, x in legs.items():
        d = doi.get(key)
        if d is None:
            return "unknown", None
        vals.append(max(-1.0, min(1.0, d / x["sz"])))
    sc = round(sum(vals) / len(vals), 3)
    return ("open" if sc >= 0.5 else ("close" if sc <= -0.5 else "unknown")), sc


def build(prints: list[dict], quotes: dict | None = None, doi: dict | None = None) -> list[dict]:
    """Every recorded package of one session (rules 1-7), time-ordered."""
    out = []
    for pr, first in clusters(prints):
        legs = core(legs_of(pr), first)
        if len(legs) < 2 or max(x["sz"] for x in legs.values()) < MIN_BASE:
            continue
        k = kind(legs)
        base = min(x["sz"] for x in legs.values())
        t0 = min(x["t0"] for x in legs.values())
        spot = next((x["spot"] for x in legs.values() if x.get("spot")), None)
        ori = orientation(legs, k)
        z = side_z(legs, ori[0], ori[1], quotes or {}, t0) if ori else None
        side = 0 if z is None else (1 if z > Z_CUT else (-1 if z < -Z_CUT else 0))
        act, sc = oi_action(legs, doi or {})
        signs = dict(zip(legs, ori[0])) if ori else {}
        out.append({
            "kind": k, "legs": legs, "base": base, "t0": t0, "t1": max(x["t1"] for x in legs.values()), "spot": spot,
            "debit": ori[1] if ori else None, "signs": signs, "z": z, "side": side, "action": act, "oi_score": sc,
            "position_key": position_key(legs), "gross": round(sum(x["prem"] for x in legs.values()), 2),
            "prints": sum(x["prints"] for x in legs.values()),
        })
    out.sort(key=lambda s: (s["t0"], s["position_key"], s["base"]))   # stable order -> stable keys on re-runs
    return out


def legs_json(s: dict) -> str:
    """Compact JSON of the legs: [[root, expiry, strike, cp, lots, vwap, sign (+1 long in the debit orientation)]]."""
    return json.dumps([[r, f"{e:%Y-%m-%d}", k, cp, x["sz"], x["px"], s["signs"].get((r, e, k, cp), 0)]
                       for (r, e, k, cp), x in sorted(s["legs"].items(), key=lambda kv: (kv[0][1], kv[0][3], kv[0][2]))],
                      separators=(",", ":"))


def pkg_key(s: dict) -> str:
    h = hashlib.sha1(s["position_key"].encode()).hexdigest()[:16]
    return f"S|{SHORT[s['kind']]}|{h}|{s['t0']:%H%M%S}{s['t0'].microsecond // 1000:03d}"


def main_legs(s: dict) -> tuple[Contract, Contract]:
    """Two legs for the dear / cheap columns: the two biggest by premium (dear first)."""
    ks = sorted(s["legs"], key=lambda k: -s["legs"][k]["prem"])
    return ks[0], ks[1]


def event(s: dict, d: date) -> dict:
    """A players-style event of the package (fingerprint inputs), on session date ``d``."""
    legs = s["legs"]
    cps = {k[3] for k in legs}
    main = max(legs, key=lambda k: legs[k]["prem"])
    same = sorted({k[2] for k in legs if k[1] == main[1]})
    ref_k = same[1] if s["kind"] == "fly" and len(same) == 3 else main[2]
    otm = round((ref_k / s["spot"] - 1) * 100, 2) if s.get("spot") else None
    width = (same[1] - same[0]) if len(same) >= 2 else 0.0
    return {
        "cp": cps.pop() if len(cps) == 1 else "x", "structure": FP_STRUCT[s["kind"]], "side": s["side"],
        "dte": (main[1] - d).days, "otm": otm, "width": width, "lots": s["base"], "premium": s["gross"],
        "expiry": main[1], "strike": same[0] if same else main[2], "strike2": same[-1] if len(same) > 1 else None,
    }
