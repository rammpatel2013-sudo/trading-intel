"""pin_backtest_20261203.py - X-harvest R3 back-test (created 2026-12-03). Run once on the NAS:
    bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh pin_backtest_20261203

VolSignals' claim (11/29): when dealers are LONG >= ~3,000 of that day's 0DTE options at a strike within ~20 pts of
spot at 14:00, the last two hours are quiet (narrow), and the next session moves big (23 of 35 quiet closes were
followed by a session that covered more than the whole quiet day).

Ours: dealer position = -(customer position) summed over calls + puts at each strike, from pos_book_daily of the
session BEFORE (the 0DTE book entering the day; today's own 0DTE trades are not in it). SPX minute path from
bars_1m or the cockpit minute log, stale ticks removed. Compares pin days with every other day.
Writes reports/pin_test/pin_test.json and prints a plain summary. Descriptor test only - no cockpit line until it passes.
"""

from __future__ import annotations

import json
import random
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from trading_intel.config import get_settings  # noqa: E402
from trading_intel.market.minute_filter import clean_path  # noqa: E402
from trading_intel.memory.db import make_session_factory  # noqa: E402
from trading_intel.scheduler.jobs.map_grade import _minute_path  # noqa: E402

MIN_LONG, BAND, QUIET = 3000.0, 20.0, 15.0
DATA = ROOT / "scripts" / "cvxmap" / "data"


def rng(path, lo, hi):
    xs = [p for m, p in path if lo <= m <= hi]
    return (max(xs) - min(xs)) if len(xs) >= 10 else None


def ci(vals, n=2000):
    if len(vals) < 3:
        return None
    r = random.Random(1)
    bs = sorted(sum(r.choice(vals) for _ in vals) / len(vals) for _ in range(n))
    return [round(bs[int(0.025 * n)], 2), round(bs[int(0.975 * n)], 2)]


def main() -> int:
    s = get_settings()
    out = {"rule": f"dealers long >= {MIN_LONG:.0f} 0DTE contracts at a strike within {BAND:.0f} pts at 14:00", "days": []}
    with make_session_factory(s)() as session:
        books = [r[0] for r in session.execute(text("SELECT DISTINCT date FROM pos_book_daily WHERE symbol='SPX' ORDER BY 1"))]
        paths = {}

        def path_of(d):
            if d not in paths:
                p, _src = _minute_path(session, "SPX", d, DATA)
                paths[d] = clean_path(p) if len(p) >= 300 else []
            return paths[d]

        for i, b in enumerate(books[:-1]):
            day = books[i + 1]                     # the 0DTE session that book b feeds
            nxt = books[i + 2] if i + 2 < len(books) else None
            rows = session.execute(text("""SELECT strike, sum(cust_pos) FROM pos_book_daily
                                             WHERE symbol='SPX' AND date=:b AND expiry=:d GROUP BY strike"""),
                                   {"b": b, "d": day}).all()
            p = path_of(day)
            if not rows or not p:
                continue
            s14 = next((x for m, x in p if m >= 840), None)
            if s14 is None:
                continue
            pins = [(float(k), -float(c or 0)) for k, c in rows if -float(c or 0) >= MIN_LONG and abs(float(k) - s14) <= BAND]
            last2 = rng(p, 840, 960)
            whole = rng(p, 571, 960)
            pn = path_of(nxt) if nxt else []
            nrange = rng(pn, 571, 960) if pn else None
            out["days"].append({"day": day.isoformat(), "spot_14": round(s14, 2), "pin": bool(pins),
                                "pins": [{"strike": k, "dealer_long": round(v)} for k, v in pins],
                                "last2h_range": last2 and round(last2, 2), "day_range": whole and round(whole, 2),
                                "quiet": bool(last2 is not None and last2 < QUIET),
                                "next_range": nrange and round(nrange, 2),
                                "next_beats_day": (None if nrange is None or whole is None else nrange > whole)})
    D = out["days"]
    pin = [d for d in D if d["pin"] and d["last2h_range"] is not None]
    oth = [d for d in D if not d["pin"] and d["last2h_range"] is not None]
    quiet = [d for d in D if d["quiet"] and d["next_beats_day"] is not None]
    summ = {
        "sessions": len(D), "pin_days": len(pin),
        "last2h_range_pin": round(sum(d["last2h_range"] for d in pin) / len(pin), 2) if pin else None,
        "last2h_range_other": round(sum(d["last2h_range"] for d in oth) / len(oth), 2) if oth else None,
        "last2h_band_pin": ci([d["last2h_range"] for d in pin]),
        "quiet_share_pin": round(sum(d["quiet"] for d in pin) / len(pin), 2) if pin else None,
        "quiet_share_other": round(sum(d["quiet"] for d in oth) / len(oth), 2) if oth else None,
        "quiet_closes": len(quiet),
        "quiet_then_next_beats_day": sum(1 for d in quiet if d["next_beats_day"]),
        "all_next_beats_day": sum(1 for d in D if d["next_beats_day"]),
        "all_with_next": sum(1 for d in D if d["next_beats_day"] is not None),
    }
    out["summary"] = summ
    od = ROOT / "reports" / "pin_test"
    od.mkdir(parents=True, exist_ok=True)
    (od / "pin_test.json").write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")
    print("PIN TEST", json.dumps(summ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
