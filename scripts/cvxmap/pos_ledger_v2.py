#!/usr/bin/env python
"""Position ledger v2 - runs BESIDE the old ledger for a side-by-side test (2026-12-05).

Mithil 2026-12-05: "fix book but compare old n new after 10-20 days". The old ledger (pos_ledger.py -> pos_days /
pos_ledger) signs each contract with Convex's raw volm_buy / volm_sell. On 12/03 that label leaned "sell" by 8% and
put +10,195 at 7430 where the tape said +118. This job builds the same running book three ways, from the SAME start
day with the SAME roll-forward, so only the sign source differs:

  convex       pos_days.vb - pos_days.vs (the old sign, rebuilt from the start day; +-300 pts, <=30 DTE, PM only)
  tape         our tape (tas_prints, every SPXW expiry - PM-settled, like the OI book): each non-financing print signed by its own quote
               (at_ask / in_hi = customer bought, at_bid / in_lo = customer sold, mid / outside / no quote left out).
               Same rule as the test ladder lad-v2 (commit 76fd932). Spread legs are signed leg by leg.
  tape_scaled  tape net x (Convex full-day volume / tape volume) for that contract, ratio capped at SCALE_CAP.
               The tape only keeps prints >= $5k (about 40% of SPX contracts), so this assumes the small trades we
               don't see lean the same way as the ones we do. Convex volume exists only for the convex universe;
               outside it tape_scaled = tape.

Nothing is seeded with OI or with anyone else's book (Mithil 11/06: never seed the ledger). Contracts that already had
open interest on the start day carry an unknown opening position - same "seed gap" as the old ledger.

Scoring (every night, for the book that was valid THIS morning):
  OI bound   this morning's OI (oi_chain_eod, source convex_am = positions at the last close) caps any honest
             position: |position| > OI is impossible. Lower impossible share = better. A book that sees less volume
             breaks the bound less, so read it WITH coverage (min(|pos|, OI) summed / OI summed).
  The OptionsDepth start-of-day dots in Doc's #breakdown-by-strike are scored by hand later (no Discord automation).

Writes pos_days_v2 / pos_ledger_v2 (alembic 0092) and data/ledger_v2_score.json. Never touches pos_days / pos_ledger.

Run:
    python pos_ledger_v2.py                         today (nightly, after the close)
    python pos_ledger_v2.py --date 20261204         one session
    python pos_ledger_v2.py --backfill 20261112     every tape session from that day to the last one (rebuilds)
    python pos_ledger_v2.py --backfill 20261112 --dry-run    same, in memory only, prints the scorecard
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import sys
import traceback

RULE_SET = "lv2-20261205"
RULES = ("convex", "tape", "tape_scaled")
SYMBOL = "SPX"
START_DEFAULT = "20261112"   # first day of the unbroken tape (11/06-11/11 missing)
SCALE_CAP = 10.0             # tape_scaled: never blow a contract up more than 10x
BUY = ("at_ask", "in_hi")
SELL = ("at_bid", "in_lo")

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DASH_DIR") or os.path.join(HERE, "data")
SCORE_FILE = os.path.join(DATA, "ledger_v2_score.json")
ENV_CANDIDATES = [
    "/app/.env",
    r"C:\Users\drmit\PycharmProjects\trading-intel\.env",
    os.path.join(HERE, "..", "..", ".env"),
    os.path.expanduser("~/mnt/trading-intel/.env"),
]

Key = tuple  # (expiry iso, strike float, 'C'/'P')


# ---------- pure logic (tests/cvxmap/test_pos_ledger_v2.py) ----------
def quote_side(quote_loc) -> int:
    """+1 customer bought, -1 sold, 0 left out."""
    q = str(quote_loc or "")
    return 1 if q in BUY else -1 if q in SELL else 0


def day_net(rule: str, tape: dict, convex: dict) -> dict:
    """One session's customer net per contract.
    tape   {key: (bought, sold, tape_volume)}     convex {key: (vb, vs, full_volume)}"""
    out: dict = {}
    if rule == "convex":
        for k, (vb, vs, _v) in convex.items():
            n = (vb or 0.0) - (vs or 0.0)
            if n:
                out[k] = n
        return out
    for k, (b, s, v) in tape.items():
        n = float(b - s)
        if not n:
            continue
        if rule == "tape_scaled" and k in convex and v > 0:
            full = convex[k][2] or 0.0
            if full > v:
                n *= min(full / v, SCALE_CAP)
        out[k] = n
    return out


def roll(prior: dict, net: dict, next_morning: datetime.date) -> dict:
    """Book valid next morning = prior + today's net; expired contracts dropped; zero positions dropped."""
    out: dict = {}
    for k in set(prior) | set(net):
        if datetime.date.fromisoformat(k[0]) < next_morning:
            continue
        p = prior.get(k, 0.0) + net.get(k, 0.0)
        if abs(p) >= 0.5:
            out[k] = p
    return out


def cap_book(book: dict, oi: dict) -> dict:
    """Morning cap (same idea as pos_ledger.pos_oi): no position can be bigger than the contract's OI at the last
    close. Unknown OI = unchanged. This is a bound from measured OI, not a seed: a book of zero stays zero."""
    out = {}
    for k, p in book.items():
        o = oi.get(k)
        out[k] = p if o is None else math.copysign(min(abs(p), float(o)), p)
    return out


def oi_health(book: dict, oi: dict, keys=None) -> dict:
    """OI bound on one morning. keys = the universe to score (default: every contract the morning OI book lists -
    oi_chain_eod does not cover far strikes / long expiries, and a missing key is "OI unknown", not OI 0)."""
    ks = list(keys) if keys is not None else list(oi)
    n = imp = 0
    tot = imp_sz = exc = cov = toi = 0.0
    for k in ks:
        o = float(oi.get(k, 0) or 0)
        p = abs(book.get(k, 0.0))
        toi += o
        if not p:
            continue
        n += 1
        tot += p
        cov += min(p, o)
        if p > o:
            imp += 1
            imp_sz += p
            exc += p - o
    pct = lambda a, b: round(100.0 * a / b, 1) if b else None  # noqa: E731
    return {"n": n, "impossible_n": imp, "impossible_pct": pct(imp, n), "impossible_size_pct": pct(imp_sz, tot),
            "excess_pct": pct(exc, tot), "coverage_pct": pct(cov, toi), "book_contracts": round(tot)}


def next_session(d: datetime.date, sessions: list) -> datetime.date:
    later = [s for s in sessions if s > d]
    if later:
        return later[0]
    n = d + datetime.timedelta(days=1)
    while n.weekday() >= 5:
        n += datetime.timedelta(days=1)
    return n


# ---------- DB ----------
def now_et() -> datetime.datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None)
    except Exception:  # noqa: BLE001
        return datetime.datetime.utcnow() - datetime.timedelta(hours=5)


def log(msg: str) -> None:
    print(f"{now_et():%Y-%m-%d %H:%M:%S}  [pos_ledger_v2] {msg}", flush=True)


def get_engine():
    url = os.environ.get("DATABASE_URL")
    if not url:
        for p in ENV_CANDIDATES:
            if os.path.exists(p):
                for line in open(p, encoding="utf-8", errors="ignore"):
                    s = line.strip()
                    if s.startswith("DATABASE_URL="):
                        url = s.split("=", 1)[1].strip().strip('"').strip("'")
                        break
            if url:
                break
    if not url:
        raise SystemExit("no DATABASE_URL")
    from sqlalchemy import create_engine
    return create_engine(url, pool_pre_ping=True)


def _k(expiry, strike, cp) -> Key:
    return (str(expiry)[:10], float(strike), str(cp).upper()[:1])


def tape_sessions(conn, start: datetime.date, end: datetime.date) -> list:
    from sqlalchemy import text
    q = text("SELECT DISTINCT trade_date FROM tas_prints WHERE root IN ('SPX','SPXW') AND trade_date BETWEEN :a AND :b "
             "ORDER BY 1")
    return [r[0] for r in conn.execute(q, {"a": start, "b": end})]


def load_tape(conn, d: datetime.date) -> dict:
    """SPXW only (PM-settled), the same series the morning OI book (convex_am) and the old ledger use. The AM
    monthly SPX series shares the 3rd-Friday date; mixing it in put AM prints against PM-only OI (found 12/05)."""
    from sqlalchemy import text
    q = text("""
        SELECT expiry, strike, cp,
               SUM(CASE WHEN quote_loc IN ('at_ask','in_hi') THEN size ELSE 0 END) AS b,
               SUM(CASE WHEN quote_loc IN ('at_bid','in_lo') THEN size ELSE 0 END) AS s,
               SUM(size) AS v
        FROM tas_prints
        WHERE trade_date = :d AND root = 'SPXW' AND NOT COALESCE(is_financing, false)
          AND size > 0 AND strike IS NOT NULL AND cp IN ('C','P') AND expiry >= :d
        GROUP BY expiry, strike, cp""")
    return {_k(e, k, c): (int(b or 0), int(s or 0), int(v or 0)) for e, k, c, b, s, v in conn.execute(q, {"d": d})}


def load_convex(conn, d: datetime.date) -> dict:
    from sqlalchemy import text
    q = text('SELECT expiry, strike, "right", vb, vs, vol FROM pos_days WHERE symbol = :s AND trade_date = :d')
    return {_k(e, k, r): (float(vb or 0), float(vs or 0), float(v or 0))
            for e, k, r, vb, vs, v in conn.execute(q, {"s": SYMBOL, "d": d})}


def load_oi(conn, d: datetime.date) -> dict:
    """This morning's whole-chain OI (positions at the last close) - same source as pos_ledger.morning_oi_from_db."""
    from sqlalchemy import text
    q = text("""SELECT expiry, strike, cp, SUM(oi) FROM oi_chain_eod
                WHERE symbol = :s AND source = 'convex_am' AND ts >= :d0 AND ts < :d1 AND oi IS NOT NULL
                GROUP BY expiry, strike, cp""")
    d0 = datetime.datetime.combine(d, datetime.time())
    return {_k(e, k, c): int(o) for e, k, c, o in conn.execute(q, {"s": SYMBOL, "d0": d0,
                                                                    "d1": d0 + datetime.timedelta(days=1)})}


def load_old_book(conn, d: datetime.date) -> dict:
    """The live old ledger (untouched) valid on morning d: pos_raw."""
    from sqlalchemy import text
    q = text('SELECT expiry, strike, "right", pos_raw FROM pos_ledger WHERE symbol = :s AND as_of_date = :d')
    return {_k(e, k, r): float(p or 0) for e, k, r, p in conn.execute(q, {"s": SYMBOL, "d": d})}


def load_book(conn, rule: str, d: datetime.date) -> dict:
    """pos_ledger_v2 book for one rule valid on morning d (latest as_of_date <= d): {"raw": {...}, "cap": {...}}."""
    from sqlalchemy import text
    q = text("""SELECT expiry, strike, "right", pos, pos_cap FROM pos_ledger_v2
                WHERE symbol = :s AND rule = :r
                  AND as_of_date = (SELECT MAX(as_of_date) FROM pos_ledger_v2
                                    WHERE symbol = :s AND rule = :r AND as_of_date <= :d)""")
    out: dict = {"raw": {}, "cap": {}}
    for e, k, rr, p, pc in conn.execute(q, {"s": SYMBOL, "r": rule, "d": d}):
        key = _k(e, k, rr)
        if p:
            out["raw"][key] = float(p)
        if pc:
            out["cap"][key] = float(pc)
    return out


def write_day(conn, d: datetime.date, tape: dict, convex: dict) -> None:
    from sqlalchemy import text
    conn.execute(text("DELETE FROM pos_days_v2 WHERE symbol = :s AND trade_date = :d"), {"s": SYMBOL, "d": d})
    rows = []
    for k in set(tape) | set(convex):
        b, s, v = tape.get(k, (0, 0, 0))
        vb, vs, fv = convex.get(k, (None, None, None))
        rows.append({"s": SYMBOL, "d": d, "e": k[0], "k": k[1], "r": k[2], "b": b, "sl": s, "v": v,
                     "vb": vb, "vs": vs, "fv": fv})
    if rows:
        conn.execute(text("""INSERT INTO pos_days_v2 (symbol, trade_date, expiry, strike, "right", tape_buy, tape_sell,
                             tape_vol, cvx_buy, cvx_sell, cvx_vol)
                             VALUES (:s, :d, :e, :k, :r, :b, :sl, :v, :vb, :vs, :fv)"""), rows)


def write_book(conn, rule: str, as_of: datetime.date, book: dict) -> None:
    """book = {"raw": {...}, "cap": {...}} valid on morning as_of."""
    from sqlalchemy import text
    conn.execute(text("DELETE FROM pos_ledger_v2 WHERE symbol = :s AND rule = :r AND as_of_date = :d"),
                 {"s": SYMBOL, "r": rule, "d": as_of})
    raw, cap = book["raw"], book["cap"]
    rows = [{"s": SYMBOL, "r": rule, "d": as_of, "e": k[0], "k": k[1], "rr": k[2],
             "p": round(raw.get(k, 0.0), 2), "pc": round(cap.get(k, 0.0), 2),
             "dte": (datetime.date.fromisoformat(k[0]) - as_of).days} for k in set(raw) | set(cap)]
    if rows:
        conn.execute(text("""INSERT INTO pos_ledger_v2 (symbol, rule, as_of_date, expiry, strike, "right", dte, pos,
                             pos_cap) VALUES (:s, :r, :d, :e, :k, :rr, :dte, :p, :pc)"""), rows)


# ---------- scoring ----------
def score_morning(d: datetime.date, books: dict, old: dict, oi: dict) -> dict:
    """books {rule: {"raw", "cap"}} valid morning d, cap already applied with this morning's OI.
    common = the convex universe (+-300 pts, <=30 DTE, PM) where every book can be compared;
    chain = every contract the morning OI book lists (tape rules only).
    raw = the sign test (impossible share); cap = what a map would show (coverage of OI)."""
    common = {k for k in set(books.get("convex", {}).get("raw", {})) | set(old) if k in oi}
    out = {"as_of": d.isoformat(), "rule_set": RULE_SET, "n_common": len(common),
           "common": {"old_live": oi_health(old, oi, common)}, "common_cap": {}, "chain": {}}
    for r, b in books.items():
        out["common"][r] = oi_health(b["raw"], oi, common)
        out["common_cap"][r] = oi_health(b["cap"], oi, common)["coverage_pct"]
        if r != "convex":
            out["chain"][r] = oi_health(b["raw"], oi)
    return out


def save_score(row: dict, path: str | None = None) -> None:
    path = path or SCORE_FILE
    hist = []
    if os.path.exists(path):
        try:
            hist = json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            hist = []
    hist = [h for h in hist if h.get("as_of") != row["as_of"]] + [row]
    hist.sort(key=lambda h: h["as_of"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(hist, fh, indent=1)
    os.replace(tmp, path)


def print_score(row: dict) -> None:
    c = row["common"]
    parts = [f"{r} imp {c[r]['impossible_size_pct']}% cov {c[r]['coverage_pct']}%" for r in ("old_live",) + RULES
             if r in c]
    log(f"score {row['as_of']} (n={row['n_common']}): " + " | ".join(parts))


# ---------- runs ----------
def run(engine, days: list, sessions: list, dry: bool, start_books: dict | None = None) -> list:
    """Process sessions in order. Each night d: cap this morning's books at this morning's OI, score them,
    then add the day's net -> books valid next session morning."""
    books = start_books if start_books is not None else {r: {"raw": {}, "cap": {}} for r in RULES}
    rows = []
    for d in days:
        nm = next_session(d, sessions)
        with engine.connect() as conn:
            tape = load_tape(conn, d)
            convex = load_convex(conn, d)
            oi = load_oi(conn, d)
            old = load_old_book(conn, d)
        if oi:
            for r in RULES:
                books[r]["cap"] = cap_book(books[r]["cap"], oi)
            row = score_morning(d, books, old, oi)
            rows.append(row)
            print_score(row)
            if not dry:
                save_score(row)
        else:
            log(f"{d}: no morning OI - not scored, not capped")
        new = {}
        for r in RULES:
            net = day_net(r, tape, convex)
            new[r] = {"raw": roll(books[r]["raw"], net, nm), "cap": roll(books[r]["cap"], net, nm)}
        log(f"{d}: tape {len(tape)} contracts, convex {len(convex)} -> books for {nm}: "
            + ", ".join(f"{r} {len(new[r]['raw'])}" for r in RULES))
        if not dry:
            with engine.begin() as conn:
                write_day(conn, d, tape, convex)
                for r in RULES:
                    write_book(conn, r, nm, new[r])
        books = new
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="YYYYMMDD - one session (books from the stored night before)")
    ap.add_argument("--backfill", nargs="?", const=START_DEFAULT, help="YYYYMMDD start - rebuild every tape session")
    ap.add_argument("--dry-run", action="store_true", help="in memory only, no writes")
    a = ap.parse_args()
    eng = get_engine()
    today = now_et().date()
    with eng.connect() as conn:
        if a.backfill:
            start = datetime.datetime.strptime(a.backfill, "%Y%m%d").date()
            sessions = tape_sessions(conn, start, today)
            days, prior = sessions, None
        else:
            d = datetime.datetime.strptime(a.date, "%Y%m%d").date() if a.date else today
            if d.weekday() >= 5:
                log(f"{d} is a weekend - nothing to do")
                return
            sessions = tape_sessions(conn, d - datetime.timedelta(days=10), d)
            if d not in sessions:
                log(f"{d}: no tape - nothing to do")
                return
            days = [d]
            prior = {r: load_book(conn, r, d) for r in RULES}
    log(f"{RULE_SET}: {len(days)} session(s) {days[0]} .. {days[-1]}{' (dry run)' if a.dry_run else ''}")
    rows = run(eng, days, sessions, a.dry_run, prior)
    if a.dry_run and rows:
        print(json.dumps(rows[-1], indent=1))
    log("done")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        log("FATAL\n" + traceback.format_exc())
        sys.exit(1)
