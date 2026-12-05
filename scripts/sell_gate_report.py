"""
sell_gate_report.py - created 2026-11-22. The 0DTE Sell Gate (Imran Lakha's 4 stop signs) as a phone page.

Top: tomorrow's gate (0 = sell as normal, 1-2 = half size / wider wings, 3-4 = no premium selling), each sign
in plain words. Below: the seven locked daily tests (nightly replay, reports/replay/<day>/seven_tests.json)
split by that day's gate bucket, so we can see whether the gate would have saved money. The gate is a TAG only;
the seven tests' parameters stay frozen. Every number is written into the HTML (no scripts) for Telegram.

Run nightly after cvx replay (DSM "cvx replay" 22:15 -> append ; bash .../run_script.sh sell_gate_report --telegram).
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_NAMES = ["1 Fly @ vanna top", "2 Fly @ gamma zero", "3 Fly @ vanna bottom", "4 Fly @ gamma zero +1SD",
              "5 Credit spread", "6 Debit 1:5", "7 Old fly"]
BUCKETS = ("sell", "caution", "stop", "unknown")
BCOL = {"sell": "#0f7b55", "caution": "#b7791f", "stop": "#b42318", "unknown": "#5b6675"}
BLABEL = {"sell": "0 signs", "caution": "1–2 signs", "stop": "3–4 signs", "unknown": "no read"}


def money(v: float) -> str:
    return ("+$" if v >= 0 else "−$") + format(abs(round(v)), ",")


def next_session(d: date) -> date:
    from trading_intel.timeutils import is_trading_session

    n = d + timedelta(days=1)
    while not is_trading_session(n):
        n += timedelta(days=1)
    return n


def split_by_gate(replay_root: Path, gates: dict[str, str], basis: str) -> dict:
    """{bucket: {test: [n, risk, pl]}, '_days': {bucket: [days]}} from every nightly seven_tests.json."""
    acc = {b: {t: [0, 0, 0] for t in TEST_NAMES} for b in BUCKETS}
    days: dict[str, list[str]] = {b: [] for b in BUCKETS}
    for p in sorted(replay_root.glob("2*/seven_tests.json")):
        d = p.parent.name
        d_iso = "%s-%s-%s" % (d[:4], d[4:6], d[6:8])
        try:
            tj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        b = gates.get(d_iso, "unknown")
        days[b].append(d_iso)
        for s in (tj.get(basis) or {}).get("summary", []):
            a = acc[b].get(s["test"])
            if a:
                a[0] += s["n"]; a[1] += s["risk"]; a[2] += s["pl"]
    acc["_days"] = days
    return acc


def page(nxt: dict, split: dict, basis: str) -> str:  # noqa: ARG001 - basis kept for callers
    """2026-12-04: the standard report look (trading_intel/report_style.py)."""
    from trading_intel import report_style as rs
    from trading_intel.market.sell_gate import BUCKET_PLAIN, PLAIN

    b = nxt["bucket"]
    tone = {"sell": "g", "caution": "a", "stop": "r"}.get(b, "n")
    title = {"sell": "OK to sell 0DTE options", "caution": "Caution - half size, wider wings",
             "stop": "Don't sell options today", "unknown": "No read"}[b]
    on = sum(1 for v in nxt["signs"].values() if v)
    vals = nxt["values"]
    tiles = [(f"{on} / {len(nxt['signs'])}", "warning signs on"), (rs.num(vals.get("vix"), 1), "VIX"),
             (f"{vals['skew_pctile'] * 100:.0f}th" if vals.get("skew_pctile") is not None else "–", "skew pct (1y)"),
             (rs.num((vals.get("front_vol_now") or 0) * 100 if vals.get("front_vol_now") is not None else None, 1),
              "this week's option vol")]
    hero = rs.hero(f"0DTE sell gate · {nxt['day']}", title, tiles, (BUCKET_PLAIN[b], tone))
    signs = rs.rows(("•", "n", PLAIN[k], "no data") if v is None else
                    (("▲", "r", PLAIN[k], "YES") if v else ("◆", "g", PLAIN[k], "no"))
                    for k, v in nxt["signs"].items())
    cols = [BLABEL[x] for x in BUCKETS[:3]]
    grid = [[(split[x][t][2] if split[x][t][0] else None) for x in BUCKETS[:3]] for t in TEST_NAMES]
    counts = rs.kv((t, " · ".join(f"{BLABEL[x]}: {money(split[x][t][2])} ({split[x][t][0]} trades)"
                                  if split[x][t][0] else f"{BLABEL[x]}: –" for x in BUCKETS[:3]))
                   for t in TEST_NAMES)
    days = " · ".join(f"{BLABEL[x]} {len(split['_days'][x])} days" for x in BUCKETS[:3])
    secs = [rs.section("The four warning signs", "Imran Lakha's checks before selling same-day options, from the "
                       "last close.", signs),
            rs.section("Would the gate have helped?", f"P/L of the seven practice trades by that day's warning count "
                       f"({days}). Works if 3-4 signs lose on trades 1-5 and 7 and 0 signs make money.",
                       rs.heat([t.split(" ", 1)[1][:16] for t in TEST_NAMES], cols, grid, fmt="{:+,.0f}",
                               mode="change")
                       + rs.details("Trades and P/L per test", f'<div class="card">{counts}</div>'))]
    unk = len(split["_days"]["unknown"])
    foot = ((f"{unk} past days had too little data and are left out. " if unk else "")
            + "Version 1: sign 2 uses a simpler stand-in for this week's option prices. The gate only labels days; "
              "the seven practice trades are not changed. For information only - not advice.")
    return rs.page(f"0DTE sell gate {nxt['day']}", hero, secs, foot)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", default=str(ROOT / "reports" / "replay"))
    ap.add_argument("--basis", default="oi")
    ap.add_argument("--out", default=str(ROOT / "reports" / "sell_gate.html"))
    ap.add_argument("--telegram", action="store_true")
    a = ap.parse_args()

    from trading_intel.config import get_settings
    from trading_intel.market.sell_gate import gate_for_session
    from trading_intel.memory.db import make_session_factory
    from trading_intel.timeutils import eastern_today

    st = get_settings()
    root = Path(a.replay)
    with make_session_factory(st)() as s:
        nxt = gate_for_session(s, next_session(eastern_today()))
        gates = {}
        for p in root.glob("2*/seven_tests.json"):
            d = p.parent.name
            day = date(int(d[:4]), int(d[4:6]), int(d[6:8]))
            gates[day.isoformat()] = gate_for_session(s, day)["bucket"]
    split = split_by_gate(root, gates, a.basis)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page(nxt, split, a.basis), encoding="utf-8", newline="\n")
    print("sell_gate", nxt["day"], nxt["bucket"], nxt["count"], "->", out)
    if a.telegram:
        from trading_intel.clients.telegram import TelegramClient

        cap = "0DTE Sell Gate %s: %s" % (nxt["day"], {"sell": "SELL OK", "caution": "CAUTION", "stop": "STOP - don't sell options today",
                                                       "unknown": "no read"}[nxt["bucket"]])
        print("telegram_sent=", TelegramClient(st).send_document(out, caption=cap))


if __name__ == "__main__":
    main()
