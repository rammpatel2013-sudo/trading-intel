"""Tape signing rules for the position ledger (2026-12-05) - pure logic, no database.

Mithil 12/05: "what matter is buy or sell split and appropriate assignment". 73-87% of far-dated SPX volume is spread
legs, so how a spread print is signed decides whether a far-dated ledger is right. Two rules, both from the test strike
ladder (scripts/cvxmap/test_cockpit/ladder_feed.py, which keeps its own copy for the cockpit container - the two are
held equal by tests/positions/test_tape_sign.py):

  leg  (lad-v2, the ladder's live rule since 12/04): every non-financing print - single or spread leg - signed by its
       own quote position (at / near ask = customer bought, at / near bid = sold; mid / outside / none left out).
  pkg  (lad-v1): single legs the same way; spread-leg prints joined into packages (same ms, then same second, then
       greedy: flies, then equal pairs) and each package gets ONE side from its legs' quotes + aggressor tags.
       Legs that form no known shape (calendars across expiries, odd ratios) are left out.

lad-v2 beat lad-v1 on 0DTE vs OptionsDepth (12/04, 19 strikes). Nobody has checked the far-dated book, where the
spread share is highest - pos_ledger_tape scores both against each next morning's OI.
"""
from __future__ import annotations

import itertools
from collections import Counter, defaultdict
from fractions import Fraction

QP = {"in_hi": 1, "at_ask": 1, "in_lo": -1, "at_bid": -1}
AG = {"buy": 1, "sell": -1}
RATIOS = {Fraction(2), Fraction(3), Fraction(1, 2), Fraction(1, 3), Fraction(3, 2), Fraction(2, 3)}


def single_side(r: dict) -> int:
    """+1 customer bought, -1 sold, 0 = not counted. r: spread_leg, is_financing, quote_loc."""
    if r.get("spread_leg") or r.get("is_financing"):
        return 0
    return QP.get(str(r.get("quote_loc") or ""), 0)


def leg_side(r: dict) -> int:
    """lad-v2: +1 / -1 for ANY print (single or spread leg) at or near the ask / bid; financing, mid, outside, no quote = 0."""
    if r.get("is_financing"):
        return 0
    return QP.get(str(r.get("quote_loc") or ""), 0)


def leg_stats(prints: list[dict]) -> dict:
    """{(k, cp): (lots, mean quote position, mean aggressor)} for the prints of one package candidate."""
    d: dict = defaultdict(lambda: [0, 0.0, 0.0])
    for p in prints:
        x = d[(float(p["strike"]), p["cp"])]
        sz = int(p["size"])
        x[0] += sz
        x[1] += QP.get(str(p.get("quote_loc") or ""), 0) * sz
        x[2] += AG.get(str(p.get("side") or ""), 0) * sz
    return {k: (v[0], v[1] / v[0], v[2] / v[0]) for k, v in d.items() if v[0] > 0}


def classify(sz: dict):
    """sz {(k, cp): lots} -> (name, roles {(k, cp): weight}, unit) or None. roles = the package BOUGHT for a debit."""
    ks = sorted(sz)
    n = len(ks)
    s = [sz[k] for k in ks]
    cps = {k[1] for k in ks}
    if n == 2:
        a, b = ks
        if a[1] == b[1] and a[0] != b[0]:
            dear, cheap = (a, b) if a[1] == "C" else (b, a)
            if sz[dear] == sz[cheap]:
                return ("vertical", {dear: 1, cheap: -1}, sz[dear])
            if Fraction(sz[cheap], sz[dear]) in RATIOS:
                return ("ratio", {dear: sz[dear], cheap: -sz[cheap]}, 1)
            return None
        if a[1] != b[1] and s[0] == s[1]:
            return ("call+put", {a: 1, b: 1}, s[0])
        return None
    if n == 3 and len(cps) == 1 and s[0] == s[2] and s[1] == 2 * s[0]:
        return ("fly", {ks[0]: 1, ks[1]: -2, ks[2]: 1}, s[0])
    if n == 4 and len(set(s)) == 1:
        if len(cps) == 1:
            return ("condor", {ks[0]: 1, ks[1]: -1, ks[2]: -1, ks[3]: 1}, s[0])
        P = sorted(k for k in ks if k[1] == "P")
        C = sorted(k for k in ks if k[1] == "C")
        if len(P) == 2 and len(C) == 2:
            nm = "iron_fly" if P[1][0] == C[0][0] else ("iron_condor" if P[1][0] < C[0][0] else "iron_inverted")
            return (nm, {P[0]: -1, P[1]: 1, C[0]: 1, C[1]: -1}, s[0])
    return None


def greedy(st: dict) -> list[dict]:
    """Split the legs of one busy second into packages: flies first, then equal-size pairs (nearest strikes)."""
    rem = {k: v[0] for k, v in st.items()}
    out = []
    while True:
        ks = sorted(k for k in rem if rem[k] > 0)
        hit = None
        for a, b, c in itertools.combinations(ks, 3):
            if a[1] == b[1] == c[1] and rem[a] == rem[c] and rem[b] >= 2 * rem[a]:
                hit = {a: rem[a], b: 2 * rem[a], c: rem[c]}
                break
        if not hit:
            for a, b in sorted(itertools.combinations(ks, 2), key=lambda p: abs(p[0][0] - p[1][0])):
                if a[1] == b[1] and rem[a] == rem[b]:
                    hit = {a: rem[a], b: rem[b]}
                    break
        if not hit:
            return out
        for k, q in hit.items():
            rem[k] -= q
        out.append(hit)


def packages(spread_prints: list[dict]) -> tuple[list, Counter]:
    """Spread-leg prints of ONE expiry -> ([(ts, name, {(k, cp): customer lots})], stats). ts = the package time."""
    by_ms: dict = defaultdict(list)
    for p in spread_prints:
        by_ms[p["ts"]].append(p)
    cands, left = [], defaultdict(list)
    for ts, ps in by_ms.items():
        st = leg_stats(ps)
        if classify({k: v[0] for k, v in st.items()}):
            cands.append((ts, {k: v[0] for k, v in st.items()}, st))
        else:
            left[ts.replace(microsecond=0)].extend(ps)
    for ts, ps in left.items():
        st = leg_stats(ps)
        sz = {k: v[0] for k, v in st.items()}
        if classify(sz):
            cands.append((ts, sz, st))
            continue
        for sub in greedy(st):
            cands.append((ts, sub, st))
    out, stats = [], Counter()
    for ts, sz, st in cands:
        nm, roles, unit = classify(sz)
        v = sum(sz.values())
        stats[nm] += v
        if nm == "call+put":
            sg = {k: (1 if st[k][1] > 0 else -1 if st[k][1] < 0 else 0) for k in sz}
            if 0 in sg.values():
                stats["undecided"] += v
                continue
            out.append((ts, nm, {k: sg[k] * sz[k] for k in sz}))
            continue
        vote = sum(r * (st[k][1] + 0.5 * st[k][2]) for k, r in roles.items())
        side = 1 if vote > 0 else -1 if vote < 0 else 0
        if side == 0:
            stats["undecided"] += v
            continue
        out.append((ts, nm, {k: side * r * unit for k, r in roles.items()}))
    stats["spread_legs"] = sum(int(p["size"]) for p in spread_prints)
    return out, stats


def events(prints: list[dict]) -> tuple[list, Counter]:
    """All prints of ONE expiry -> time-ordered [(ts, {(k, cp): customer lots})] from single legs + packages."""
    ev, stats = [], Counter()
    for p in prints:
        s = leg_side(p)
        if s:
            ev.append((p["ts"], {(float(p["strike"]), p["cp"]): s * int(p["size"])}))
            stats["spread_legs" if p.get("spread_leg") else "singles"] += int(p["size"])
    ev.sort(key=lambda e: e[0])
    return ev, stats


def nets(prints: list[dict], rule: str) -> dict[tuple, float]:
    """Customer net contracts per contract key for one session's prints under ``rule`` ("leg" | "pkg").

    prints: dicts with key (any hashable contract id incl. expiry), strike, cp, ts, size, quote_loc, side,
    spread_leg, is_financing. Packages are built per ``expiry`` (pkg rule)."""
    out: dict[tuple, float] = defaultdict(float)
    if rule == "leg":
        for p in prints:
            s = leg_side(p)
            if s:
                out[p["key"]] += s * int(p["size"])
        return dict(out)
    if rule != "pkg":
        raise ValueError(rule)
    spread: dict = defaultdict(list)
    for p in prints:
        if p.get("is_financing"):
            continue
        if p.get("spread_leg"):
            spread[p["expiry_key"]].append(p)
            continue
        s = single_side(p)
        if s:
            out[p["key"]] += s * int(p["size"])
    for ek, ps in spread.items():
        pk, _ = packages(ps)
        for _ts, _nm, legs in pk:
            for (k, cp), lots in legs.items():
                out[(*ek, float(k), cp)] += lots
    return dict(out)
