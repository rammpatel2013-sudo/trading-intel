"""ledger_checks - created 2026-12-05. Nightly trust checks on the SPX position ledgers + the comparison export.

Maths: trading_intel/positions/ledger_checks.py. Per tape session (SPX + SPXW prints, financing legs out):
  side labels   Convex's buy / sell label vs where the print traded on its own quote, 0DTE and 1-30 DTE, judged
                against the last 20 sessions
  OI agreement  ledger v2 books (convex / tape / tape_scaled): did each contract's add / remove match the next
                morning's OI change? (needs that next morning's OI, so session d is scored the night after)
  whole life    share of each book in contracts with no OI on the ledger's first morning (2026-11-12)
-> scripts/cvxmap/data/ledger_checks.json (one row per session, replaced on re-run).

--export YYYY-MM-DD writes the shareable comparison for that close: ledger_compare_<ymd>.csv (every contract, each
rule's customer and dealer position, OI, dealer gamma) and ledger_compare_<ymd>.md (method + by-tenor summary).
Our own computed positions only - no raw vendor rows.

    python -m trading_intel.scheduler.jobs.ledger_checks                 # last 5 sessions
    python -m trading_intel.scheduler.jobs.ledger_checks --since 2026-11-12
    python -m trading_intel.scheduler.jobs.ledger_checks --export 2026-12-04
Run (NAS): DSM "TI flow bank od" 17:25 - append `; bash .../run_job.sh ledger_checks` (no new task). Rule 4, no AI.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text

from trading_intel.positions import ledger_checks as lc

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "scripts" / "cvxmap" / "data"
OUT = DATA / "ledger_checks.json"
START = date(2026, 11, 12)          # ledger v2's first morning
RULES = ("convex", "tape", "tape_scaled")


def _k(e: Any, k: Any, c: Any) -> tuple:  # noqa: ANN401
    return (e.isoformat() if hasattr(e, "isoformat") else str(e)[:10], float(k), str(c))


def sessions(s: Any, a: date, b: date) -> list[date]:  # noqa: ANN401
    q = text("SELECT DISTINCT trade_date FROM tas_prints WHERE root IN ('SPX','SPXW') AND trade_date BETWEEN :a AND :b "
             "ORDER BY 1")
    return [r[0] for r in s.execute(q, {"a": a, "b": b})]


def load_prints(s: Any, d: date) -> list[dict]:  # noqa: ANN401
    q = text("""SELECT ts, trade_date, expiry, strike, cp, side, quote_loc, price, size, iv FROM tas_prints
                WHERE trade_date = :d AND root IN ('SPX','SPXW') AND NOT COALESCE(is_financing, false)
                  AND size > 0 AND expiry BETWEEN :d AND :d30 AND cp IN ('C','P')""")
    return [dict(r._mapping) for r in s.execute(q, {"d": d, "d30": d + timedelta(days=30)})]


def load_oi(s: Any, d: date) -> dict:  # noqa: ANN401
    q = text("""SELECT expiry, strike, cp, SUM(oi) FROM oi_chain_eod WHERE symbol = 'SPX' AND source = 'convex_am'
                AND ts >= :d0 AND ts < :d1 AND oi IS NOT NULL GROUP BY expiry, strike, cp""")
    d0 = datetime.combine(d, datetime.min.time())
    return {_k(e, k, c): int(o) for e, k, c, o in s.execute(q, {"d0": d0, "d1": d0 + timedelta(days=1)})}


def load_book(s: Any, rule: str, d: date) -> dict:  # noqa: ANN401
    q = text("""SELECT expiry, strike, "right", pos FROM pos_ledger_v2 WHERE symbol = 'SPX' AND rule = :r
                AND as_of_date = :d""")
    return {_k(e, k, c): float(p) for e, k, c, p in s.execute(q, {"r": rule, "d": d}) if p}


def load_book_after(s: Any, rule: str, d: date, upto: date) -> dict:  # noqa: ANN401
    """The v2 book written by session ``d``'s run: the first as_of_date after ``d`` (up to ``upto``)."""
    q = text("""SELECT MIN(as_of_date) FROM pos_ledger_v2 WHERE symbol = 'SPX' AND rule = :r
                AND as_of_date > :d AND as_of_date <= :u""")
    a = s.execute(q, {"r": rule, "d": d, "u": upto}).scalar()
    return load_book(s, rule, a) if a else {}


def check_day(s: Any, d: date, nxt: date | None, hist: list[dict], oi_start: dict) -> dict:  # noqa: ANN401
    sl = lc.side_label_day(load_prints(s, d))
    for g, row in sl.items():
        past = [h for h in hist if h["day"] < d.isoformat()][-20:]
        row["verdict"] = lc.verdict(row["own_side"], [((h.get("side_label") or {}).get(g) or {}).get("own_side")
                                                      for h in past], row["judged"])
        for name, _sec in lc.HORIZONS:
            ba = row[name]
            ba["verdict"] = lc.verdict(ba["buys_above"], [(((h.get("side_label") or {}).get(g) or {}).get(name) or {})
                                                          .get("buys_above") for h in past], ba["buckets"], lc.MIN_BUCKETS)
    out = {"day": d.isoformat(), "side_label": sl, "oi_agree": {}, "whole_life": {}}
    oi_a = load_oi(s, d)
    oi_b = load_oi(s, nxt) if nxt else {}
    for r in RULES:
        a = load_book(s, r, d)
        if a:
            out["whole_life"][r] = lc.whole_life(a, oi_start)
        if nxt and oi_a and oi_b:
            out["oi_agree"][r] = lc.oi_agreement(a, load_book(s, r, nxt), oi_a, oi_b, d)
    return out


def run(s: Any, days: int = 5, since: date | None = None, today: date | None = None, out: Path = OUT) -> list[dict]:  # noqa: ANN401
    from trading_intel.timeutils import eastern_today

    today = today or eastern_today()
    allss = sessions(s, START, today)
    todo = [d for d in allss if d >= since] if since else allss[-days:]
    try:
        hist = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        hist = []
    oi_start = load_oi(s, START)
    rows = []
    for d in todo:
        nxt = next((x for x in allss if x > d), None)
        r = check_day(s, d, nxt, [h for h in hist if h["day"] not in {x.isoformat() for x in todo}] + rows, oi_start)
        rows.append(r)
    keep = {r["day"] for r in rows}
    hist = sorted([h for h in hist if h["day"] not in keep] + rows, key=lambda h: h["day"])
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(hist, fh, indent=1, default=str)
    tmp.replace(out)
    return rows


def export(s: Any, d: date, out_dir: Path = DATA) -> tuple[Path, Path]:  # noqa: ANN401
    """The book at the close of ``d`` (= the v2 book valid the next morning), every rule, + dealer gamma."""
    upto = d + timedelta(days=7)
    books = {r: load_book_after(s, r, d, upto) for r in RULES}
    oi_day = next((x for x in sorted({x for x in sessions(s, START, upto)}) if x > d), None)
    oi = load_oi(s, oi_day) if oi_day else {}
    from trading_intel.auction.context import load_bars
    from trading_intel.auction.levels import load_chain
    from trading_intel.scheduler.jobs.auction_read import spot_at

    ts, spot, chain = load_chain(s, "SPX", datetime.combine(d + timedelta(days=1), datetime.min.time()))
    if ts is not None and ts.tzinfo is not None:
        ts = ts.replace(tzinfo=None)
    if not spot:
        spot = spot_at(load_bars(s, "SPX", datetime.combine(d, datetime.min.time())), ts)
    greeks = {_k(r["expiry"], r["strike"], r["cp"]): float(r["gamma"]) for r in chain if r.get("gamma")}
    rows = lc.compare_rows(books, oi, greeks, spot, d)
    out_dir.mkdir(parents=True, exist_ok=True)
    ymd = d.strftime("%Y%m%d")
    csv_path, md_path = out_dir / f"ledger_compare_{ymd}.csv", out_dir / f"ledger_compare_{ymd}.md"
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        if rows:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    lines = [f"# Our SPX dealer book at the close of {d.isoformat()} (for comparison)", "",
             "**Method.** Running position per SPXW contract from 2026-11-12 (no OI seed), dealer = minus the customer "
             "net. Three sign sources, same roll-forward: `convex` = Convex buy minus sell volume (±300 pts, ≤30 DTE); "
             "`tape` = every non-financing print over $5k signed by its own quote (ask side = customer bought); "
             "`tape_scaled` = tape net × Convex full-day volume / tape volume (cap 10×). Expired contracts dropped. "
             f"Gamma from our chain-bank closing pass at {ts} (SPX {spot}). DTE counted from {d}. "
             f"OI column = the next morning's OI ({oi_day}; blank until it exists).", "",
             "| tenor (days) | dealer net | dealer long | dealer short | dealer gamma $bn / 1% |", "|---|---|---|---|---|"]
    for r in RULES:
        lines.append(f"| **{r}** | | | | |")
        for t in lc.tenor_summary(rows, r):
            lines.append(f"| {t['tenor']} | {t['dealer_net']:+,.0f} | {t['dealer_long']:+,.0f} | {t['dealer_short']:+,.0f} | "
                         + (f"{t['gamma_bn_1pct']:+.3f}" if r == RULES[0] else "–") + " |")
    try:
        chk = json.loads(OUT.read_text(encoding="utf-8"))
        last = next((h for h in reversed(chk) if h["day"] <= d.isoformat()), None)
    except (OSError, ValueError):
        last = None
    if last:
        lines += ["", f"**Trust checks for {last['day']}:** OI agreement "
                  + ", ".join(f"{r} {v.get('agree_pct')}%" for r, v in last["oi_agree"].items())
                  + "; whole-life share " + ", ".join(f"{r} {v}%" for r, v in last["whole_life"].items()) + "."]
    lines += ["", "Positions are our own computation from our tape and Convex day totals; no vendor rows are included."]
    with open(md_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return csv_path, md_path


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="ledger_checks")
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--since")
    ap.add_argument("--export")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        if a.export:
            for p in export(s, date.fromisoformat(a.export)):
                print("wrote", p)
            return 0
        for r in run(s, days=a.days, since=date.fromisoformat(a.since) if a.since else None):
            sl = r["side_label"]
            print(r["day"], "| own side " + ", ".join(f"{g} {v['own_side']}% ({v['verdict']['verdict']})" for g, v in sl.items()),
                  "| OI agree " + ", ".join(f"{k} {v.get('agree_pct')}%" for k, v in r["oi_agree"].items()),
                  "| whole life " + ", ".join(f"{k} {v}%" for k, v in r["whole_life"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
