"""Ledger trust checks (2026-12-05) - the checks another trader's "Rolling dealer book" runs every day, on our books.

1. Side labels: does the vendor's buy / sell label (Convex aggressor side on tas_prints) say what it claims, judged by
   price? Per day, 0DTE and 1-30 DTE apart:
     own side    share of labelled size that traded on its own side of the mid (buy at the ask / upper half,
                 sell at the bid / lower half) - the quote is the vendor's own at the print
     at mid      share exactly at the mid (a label there is a guess)
     beyond      share outside the quote
     buys above sells / IV test   per 10 s, 1 min and 5 min bucket of one contract that has both labels: share of
                 buckets where the buys' average price (IV) is above the sells'
   Each number is judged against its own last 20 sessions: "worse than its normal" = more than 2 sd below the mean.
2. OI agreement: for each contract, did the ledger's add / remove (the book's size grew or shrank from one morning to
   the next) agree with the open-interest change (opened or closed)? 50% = the OI change says nothing; size-weighted.
3. Whole-life share: share of the book in contracts that had no open interest on the ledger's first morning - the
   only positions the ledger has seen from birth (the rest carry an unknown opening position).
Pure functions; scheduler/jobs/ledger_checks.py does the I/O. Descriptors (rule 4), no AI (rule 7).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date

BUY_LOC = ("at_ask", "in_hi")
SELL_LOC = ("at_bid", "in_lo")
HORIZONS = (("10 s", 10), ("1 min", 60), ("5 min", 300))
MIN_JUDGED = 50
MIN_BUCKETS = 30


def group_of(trade_date: date, expiry: date) -> str | None:
    d = (expiry - trade_date).days
    return "0DTE" if d == 0 else "1-30 DTE" if 1 <= d <= 30 else None


def side_label_day(prints: Iterable[Mapping]) -> dict[str, dict]:
    """prints: {ts, trade_date, expiry, strike, cp, side, quote_loc, price, size, iv} -> per group numbers."""
    groups: dict[str, list[Mapping]] = defaultdict(list)
    for p in prints:
        g = group_of(p["trade_date"], p["expiry"])
        if g and p.get("side") in ("buy", "sell") and p.get("quote_loc") not in (None, "no_quote") and (p.get("size") or 0) > 0:
            groups[g].append(p)
    out: dict[str, dict] = {}
    for g, ps in groups.items():
        tot = float(sum(p["size"] for p in ps))
        own = sum(p["size"] for p in ps if (p["side"] == "buy" and p["quote_loc"] in BUY_LOC)
                  or (p["side"] == "sell" and p["quote_loc"] in SELL_LOC))
        mid = sum(p["size"] for p in ps if p["quote_loc"] == "mid")
        beyond = sum(p["size"] for p in ps if p["quote_loc"] == "outside")
        row = {"judged": len(ps), "own_side": _pct(own, tot), "at_mid": _pct(mid, tot), "beyond": _pct(beyond, tot)}
        for name, sec in HORIZONS:
            row[name] = _buckets(ps, sec)
        out[g] = row
    return out


def _pct(a: float, b: float) -> float | None:
    return round(100.0 * a / b, 1) if b else None


def _buckets(ps: Sequence[Mapping], sec: int) -> dict:
    b: dict[tuple, dict] = defaultdict(lambda: {"buy": [0.0, 0.0, 0.0], "sell": [0.0, 0.0, 0.0]})
    for p in ps:
        k = (p["expiry"], p["strike"], p["cp"], int(p["ts"].timestamp()) // sec)
        x = b[k][p["side"]]
        x[0] += p["size"]
        x[1] += p["size"] * float(p["price"] or 0)
        x[2] += p["size"] * float(p.get("iv") or 0)
    n = above = n_iv = iv_above = 0
    for v in b.values():
        bs, ss = v["buy"], v["sell"]
        if bs[0] and ss[0]:
            n += 1
            above += (bs[1] / bs[0]) > (ss[1] / ss[0])
            if bs[2] and ss[2]:
                n_iv += 1
                iv_above += (bs[2] / bs[0]) > (ss[2] / ss[0])
    return {"buckets": n, "buys_above": _pct(above, n), "iv_above": _pct(iv_above, n_iv)}


def verdict(today: float | None, history: Sequence[float | None], n_judged: int, n_min: int = MIN_JUDGED) -> dict:
    """Today against its own last 20 sessions."""
    h = [x for x in history if x is not None][-20:]
    if today is None or n_judged < n_min:
        return {"verdict": "too few", "mean": None, "sd": None, "n_hist": len(h)}
    if len(h) < 5:
        return {"verdict": "no base yet", "mean": None, "sd": None, "n_hist": len(h)}
    m = sum(h) / len(h)
    sd = math.sqrt(sum((x - m) ** 2 for x in h) / (len(h) - 1)) if len(h) > 1 else 0.0
    return {"verdict": "worse than its normal" if today < m - 2 * sd else "normal", "mean": round(m, 1),
            "sd": round(sd, 1), "n_hist": len(h)}


def oi_agreement(book_a: Mapping, book_b: Mapping, oi_a: Mapping, oi_b: Mapping, day: date) -> dict:
    """book_a / oi_a = morning of ``day``; book_b / oi_b = the next morning. Keys (expiry iso, strike, cp)."""
    agree = tot = 0.0
    n = 0
    for k in set(book_a) | set(book_b):
        if date.fromisoformat(k[0]) <= day or k not in oi_a or k not in oi_b:
            continue
        d_pos = abs(book_b.get(k, 0.0)) - abs(book_a.get(k, 0.0))
        d_oi = float(oi_b[k]) - float(oi_a[k])
        if abs(d_pos) < 1 or d_oi == 0:
            continue
        n += 1
        tot += abs(d_pos)
        agree += abs(d_pos) if (d_pos > 0) == (d_oi > 0) else 0.0
    return {"n": n, "agree_pct": _pct(agree, tot), "size": round(tot)}


def whole_life(book: Mapping, oi_start: Mapping) -> float | None:
    tot = sum(abs(v) for v in book.values())
    born = sum(abs(v) for k, v in book.items() if not oi_start.get(k))
    return _pct(born, tot)


TENORS = ((0, 1, "0-1"), (2, 7, "2-7"), (8, 30, "8-30"), (31, 90, "31-90"), (91, 9999, "91+"))


def tenor_of(dte: int) -> str:
    return next(lab for a, b, lab in TENORS if a <= dte <= b)


def compare_rows(books: Mapping[str, Mapping], oi: Mapping, greeks: Mapping, spot: float | None, asof: date) -> list[dict]:
    """One row per contract for the shared file: each rule's customer position, the dealer position (= minus),
    OI and the dealer gamma ($ per 1% at the close spot) for the first rule given."""
    keys = sorted(set().union(*[set(b) for b in books.values()]))
    rules = list(books)
    out = []
    for k in keys:
        dte = (date.fromisoformat(k[0]) - asof).days
        g = greeks.get(k)
        row = {"expiry": k[0], "strike": k[1], "cp": k[2], "dte": dte, "oi": oi.get(k)}
        for r in rules:
            row[f"customer_{r}"] = round(books[r].get(k, 0.0), 1)
            row[f"dealer_{r}"] = -round(books[r].get(k, 0.0), 1)
        if g is not None and spot:
            row[f"dealer_gamma_usd_1pct_{rules[0]}"] = round(-books[rules[0]].get(k, 0.0) * g * 100 * spot * spot * 0.01)
        out.append(row)
    return out


def tenor_summary(rows: Sequence[Mapping], rule: str) -> list[dict]:
    agg: dict[str, dict] = {lab: {"tenor": lab, "dealer_net": 0.0, "dealer_long": 0.0, "dealer_short": 0.0,
                                  "gamma_bn_1pct": 0.0} for _, _, lab in TENORS}
    for r in rows:
        t = agg[tenor_of(max(int(r["dte"]), 0))]
        d = r.get(f"dealer_{rule}", 0.0)
        t["dealer_net"] += d
        t["dealer_long" if d > 0 else "dealer_short"] += d
        t["gamma_bn_1pct"] += (r.get(f"dealer_gamma_usd_1pct_{rule}") or 0.0) / 1e9
    return [{k: round(v, 3) if isinstance(v, float) else v for k, v in a.items()} for a in agg.values()]
