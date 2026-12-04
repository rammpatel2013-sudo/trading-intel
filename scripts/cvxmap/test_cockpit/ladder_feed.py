"""TEST strike ladder feed (2026-12-03, rule lad-v1). Test cockpit only (port 8898); production is not touched.

Mithil 2026-12-03: the FZN Joe-style "dealer position strike profile" (calls / puts / net per strike, the net 30 minutes
ago, the open) is the best way to show positions. It goes in the Map tab's middle panel of the TEST page, with a
New / Old switch (New = this feed, Old = the existing naive OI + volume breakdown). The MAP maths does not change.

Source: tas_prints (the tape the tas_capture daemon already banks; quote_loc + spread_leg tagged at capture). Zero
vendor calls. Writes only under scripts/cvxmap/data/test/:
    ladder_live.json        the page's feed (5-minute frames + the latest minute)
    ladder_YYYYMMDD.json    the same file frozen after the close (for replays)

Rule lad-v2 (2026-12-04, Mithil yes): EVERY print that is not financing - single legs AND spread legs - is signed by its own
quote position (at / near ask = customer bought, at / near bid = sold; mid / outside / no quote left out). No package
decoding. Why: tested 2026-12-04 against OptionsDepth 0DTE per-strike day change at 14:00 on 19 strikes: lad-v1 sign 10/19,
corr 0.41; this rule sign ~13/19, corr ~0.56-0.59. The v1 text below is kept for the packages() code, which is no longer called.

Rule lad-v1 (fixed before scoring; checked by hand on 2026-12-03 against FZN Joe's 13:15 numbers at 7430):
  single legs   a print that is NOT a spread leg and NOT financing, at or near the ask = customer bought (+), at or near
                the bid = customer sold (-) (quote_loc at_ask / in_hi / at_bid / in_lo). Mid / outside / no quote = left out.
  spreads       spread-leg prints are joined into packages: same millisecond first, then the same second, then the
                legs left in a busy second are split greedily (flies first, then equal-size pairs, nearest strikes).
                Shapes: vertical, ratio (1:2, 1:3, 2:3 and reverse), fly (1:2:1, any wing width), condor (4 equal, one
                call/put), iron condor / iron fly / inverted (2 puts + 2 calls equal), call + put pair. Each package gets
                ONE side from its legs against their own quotes: vote = sum(role x (quote position + 0.5 x aggressor)),
                quote position in_hi/at_ask = +1, in_lo/at_bid = -1, else 0; aggressor buy +1 / sell -1. Roles = the
                package bought for a debit (vertical: +dear / -cheap; fly: +1 -2 +1; condor: +1 -1 -1 +1; iron: long the
                two inner strikes, short the two outer). vote 0 = undecided, left out. A call + put pair signs each leg
                by its own quote only (strangle vs risk reversal can't be told apart otherwise).
  dealer        dealer = minus the customer. Calls and puts at one strike carry the same gamma, so net = calls + puts.
  open          pos_ledger (as_of today) pos_oi, dealer side. NOTE: the ledger is still built from the raw chain's
                buy / sell counts, which lean to "sell" on 0DTE; it is shown only as a number in the tap card.
  expiries      e0 = today's expiry, e1 = the next one (1DTE), kept apart so the page can show 0DTE or 0 + 1DTE.
"""
from __future__ import annotations

import datetime
import itertools
import json
import os
import time
from collections import Counter, defaultdict
from fractions import Fraction
from zoneinfo import ZoneInfo

RULE = "lad-v2"
ET = ZoneInfo("America/New_York")
HERE = os.path.dirname(os.path.abspath(__file__))
CVX = os.path.dirname(HERE)
OUT = os.path.join(CVX, "data", "test")
ENV_CANDIDATES = ["/app/.env", os.path.join(CVX, "..", "..", ".env")]
QP = {"in_hi": 1, "at_ask": 1, "in_lo": -1, "at_bid": -1}
AG = {"buy": 1, "sell": -1}
RATIOS = {Fraction(2), Fraction(3), Fraction(1, 2), Fraction(1, 3), Fraction(3, 2), Fraction(2, 3)}
BAND = 300.0          # strikes kept: +-300 pts around the last spot (was 200; Doc shows 7220-7590 at spot 7298, 2026-12-04)
FRAME = 5             # minutes between frames
OPEN_M, STOP_M = 9 * 60 + 30, 16 * 60 + 10


# ---------- pure logic (tests/cvxmap/test_ladder_feed.py) ----------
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


def frames(ev: list, day: datetime.date, now_m: int, strikes: list[float]) -> tuple[list[str], list, list]:
    """Dealer calls / puts per strike at every 5-minute mark from 09:30 to now_m, plus now_m itself."""
    marks = list(range(OPEN_M, now_m + 1, FRAME))
    if not marks or marks[-1] != now_m:
        marks.append(now_m)
    cust: Counter = Counter()
    j, T, Cs, Ps = 0, [], [], []
    for m in marks:
        cut = datetime.datetime.combine(day, datetime.time(m // 60, m % 60, 59, 999999))
        while j < len(ev) and ev[j][0] <= cut:
            for k, q in ev[j][1].items():
                cust[k] += q
            j += 1
        T.append("%02d:%02d" % (m // 60, m % 60))
        Cs.append([int(round(-cust[(k, "C")])) for k in strikes])
        Ps.append([int(round(-cust[(k, "P")])) for k in strikes])
    return T, Cs, Ps


def build(day: datetime.date, now_m: int, spot: float | None, by_exp: dict, opens: dict) -> dict:
    """by_exp {expiry date: [print dicts]} (e0 first) -> the page feed."""
    exps = sorted(by_exp)
    allk = sorted({float(p["strike"]) for ps in by_exp.values() for p in ps})
    if spot:
        allk = [k for k in allk if abs(k - spot) <= BAND]
    out = {"rule": RULE, "day": day.isoformat(), "asof": "%02d:%02d" % (now_m // 60, now_m % 60),
           "spot": spot, "k": allk, "exp": [e.isoformat() for e in exps], "books": [], "stats": {}}
    for e in exps:
        ev, stats = events(by_exp[e])
        T, Cs, Ps = frames(ev, day, now_m, allk)
        op = opens.get(e, {})
        out["t"] = T
        out["books"].append({"exp": e.isoformat(), "c": Cs, "p": Ps,
                             "open_c": [int(round(-op.get((k, "C"), 0))) for k in allk],
                             "open_p": [int(round(-op.get((k, "P"), 0))) for k in allk]})
        out["stats"][e.isoformat()] = dict(stats)
    return out


# ---------- live loop ----------
def now_et() -> datetime.datetime:
    return datetime.datetime.now(ET).replace(tzinfo=None)


def _engine():
    url = os.environ.get("DATABASE_URL")
    if not url:
        for p in ENV_CANDIDATES:
            if os.path.exists(p):
                for line in open(p, encoding="utf-8"):
                    if line.startswith("DATABASE_URL="):
                        url = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not url:
        raise SystemExit("no DATABASE_URL")
    from sqlalchemy import create_engine
    return create_engine(url, pool_pre_ping=True)


COLS = "id, ts, strike, cp, expiry, size, side, quote_loc, spread_leg, is_financing, spot"


class Feed:
    def __init__(self, eng, day: datetime.date):
        self.eng, self.day, self.last_id, self.rows, self.spot = eng, day, 0, defaultdict(list), None
        self.exps: list = []
        self.opens: dict = {}

    def pull(self):
        from sqlalchemy import text
        with self.eng.connect() as c:
            if len(self.exps) < 2:
                e = c.execute(text("select distinct expiry from tas_prints where trade_date=:d and root in ('SPX','SPXW') "
                                   "and expiry>=:d order by expiry limit 2"), {"d": self.day}).fetchall()
                self.exps = [r[0] for r in e]
                self.opens = {}
                for ex in self.exps:
                    q = c.execute(text("select strike, \"right\", pos_oi from pos_ledger where symbol='SPX' and as_of_date=:d "
                                       "and expiry=:e"), {"d": self.day, "e": ex}).fetchall()
                    self.opens[ex] = {(float(k), r): float(p or 0) for k, r, p in q}
            if not self.exps:
                return
            ex = {"e%d" % i: e for i, e in enumerate(self.exps)}
            q = c.execute(text("select " + COLS + " from tas_prints where trade_date=:d and root in ('SPX','SPXW') "
                               "and expiry in (" + ",".join(":" + k for k in ex) + ") and id>:i order by id"),
                          dict(ex, d=self.day, i=self.last_id)).mappings().fetchall()
        for r in q:
            r = dict(r)
            self.last_id = max(self.last_id, r["id"])
            if r.get("spot"):
                self.spot = float(r["spot"])
            if r["size"] and r["strike"] is not None and r["cp"] in ("C", "P"):
                self.rows[r["expiry"]].append(r)

    def write(self, now_m: int, final: bool = False):
        by = {e: self.rows.get(e, []) for e in self.exps}
        if not by:
            return None
        feed = build(self.day, now_m, self.spot, by, self.opens)
        os.makedirs(OUT, exist_ok=True)
        for name in (["ladder_live.json"] + (["ladder_%s.json" % self.day.strftime("%Y%m%d")] if final else [])):
            tmp = os.path.join(OUT, name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(feed, fh, separators=(",", ":"))
            os.replace(tmp, os.path.join(OUT, name))
        return feed


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="YYYYMMDD: rebuild that day once and exit")
    a = ap.parse_args()
    eng = _engine()
    if a.date:
        day = datetime.datetime.strptime(a.date, "%Y%m%d").date()
        f = Feed(eng, day)
        f.pull()
        out = f.write(16 * 60, final=True)
        print("ladder", day, "strikes", len(out["k"]) if out else 0)
        return
    feed, done = None, None
    while True:
        n = now_et()
        m = n.hour * 60 + n.minute
        if n.weekday() < 5 and OPEN_M <= m <= STOP_M and done != n.date():
            if feed is None or feed.day != n.date():
                feed = Feed(eng, n.date())
            try:
                feed.pull()
                feed.write(min(m, 16 * 60), final=m >= STOP_M)
                if m >= STOP_M:
                    done = n.date()
            except Exception as e:      # keep the loop alive; the page shows the last good file
                print("ladder error", repr(e), flush=True)
        time.sleep(60)


if __name__ == "__main__":
    main()
