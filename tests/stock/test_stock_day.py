"""scripts/stock_day.py (2026-12-20): Stock page "Today + tomorrow" view, built from the saved 12/18 NOW data."""

import importlib.util
import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("stock_day", ROOT / "scripts" / "stock_day.py")
SD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SD)
FIX = ROOT / "tests" / "fixtures" / "stock_day_now_20261218.json"
DAY = date(2026, 12, 18)


def _r():
    raw = json.loads(FIX.read_text(encoding="utf-8"))
    rr = {
        "comp": {},
        "walls": {},
        "prints": defaultdict(list),
        "last2": defaultdict(list),
        "chain": defaultdict(list),
    }
    for s, cl, fl, iv in raw["comp"]:
        rr["comp"][s] = {"close": cl, "gex_flip": fl, "iv30": iv}
    for s, _ts, cw, pw in raw["walls"]:
        rr["walls"][s] = {"call_wall": cw, "put_wall": pw}
    for r in raw["prints"]:
        rr["prints"][r[0]].append(
            {
                "ts": datetime.fromisoformat(r[1]),
                "strike": r[2],
                "cp": r[3],
                "expiry": date.fromisoformat(r[4]),
                "side": r[5],
                "notional": r[6],
                "spot": r[7],
            }
        )
    for s, ts, e, k, cp, g in raw["chain"]:
        t = datetime.fromisoformat(ts)
        if t not in rr["last2"][s]:
            rr["last2"][s].append(t)
        rr["chain"][(s, t)].append(
            {"expiry": date.fromisoformat(e), "strike": k, "cp": cp, "gxoi": g}
        )
    for s in rr["last2"]:
        rr["last2"][s].sort(reverse=True)
    bars = {
        s: sorted(
            [
                [x["date"][11:16], x["open"], x["high"], x["low"], x["close"]]
                for x in v
                if "09:30" <= x["date"][11:16] <= "15:55"
            ]
        )
        for s, v in raw["bars"].items()
    }
    return rr, bars


def test_now_day_file_matches_the_bullflow_read():
    rr, bars = _r()
    d = SD.one("NOW", DAY, rr, bars)
    assert d["next"] == "2026-12-21" and d["bars_src"] == "fmp" and len(d["bars"]) == 78
    t = d["totals"]
    # put sellers + call buyers (Bullflow's caption for the day); deep ITM 115-200P packages left out
    assert t["put_sell"] > t["put_buy"] and t["call_buy"] > t["call_sell"] and t["tied"] > 20
    last = d["prem"][-1]
    assert last[0] <= "15:55" and last[1] > 0 > last[2]
    assert d["levels"] == {"flip": 85.21, "call_wall": 80.0, "put_wall": 78.0, "em": 2.436}
    p = d["plan"]
    assert p["above_flip"] is False and p["trim"] == [79.39, 80.61] and p["dip"] == [78.0, 78.73]
    assert p["stop"] == 77.39 and "Under the gamma flip 85.21" in p["say"]
    h = d["heat"]
    assert h["book"] == "2026-12-18" and len(h["exp"]) == 6 and len(h["k"]) <= SD.HEAT_ROWS
    j = h["exp"].index("2027-01-15")
    assert h["g"][h["k"].index(84.0)][j] > 1e6  # Bullflow Jan 15 84 = 1.1M
    assert all(b[4] in ("buy", "sell", "unknown") and b[5] >= 0.25 for b in d["big"])


def test_plan_cases():
    over = SD.plan(100.0, 95.0, 110.0, 90.0, 2.0)
    assert (
        over["above_flip"]
        and over["dip"] == [95.0, 95.6]
        and over["stop"] == 94.5
        and over["floor"] == 90.0
    )
    assert over["say"].startswith("Over the gamma flip")
    none = SD.plan(100.0, None, None, 96.0, 2.0)
    assert "trim" not in none and none["say"].startswith("No gamma flip in our data")
    bare = SD.plan(100.0, 120.0, None, None, 2.0)
    assert "dip" not in bare and bare["say"].startswith("Under the gamma flip")


def test_prem_lines_sides_and_stock_tied():
    ts = datetime(2026, 12, 18, 10, 2)
    prints = [
        {"ts": ts, "strike": 100, "cp": "C", "side": "buy", "notional": 2e6, "spot": 100},
        {"ts": ts, "strike": 95, "cp": "P", "side": "sell", "notional": 1e6, "spot": 100},
        {
            "ts": ts,
            "strike": 140,
            "cp": "P",
            "side": "buy",
            "notional": 9e6,
            "spot": 100,
        },  # stock-tied
        {"ts": ts, "strike": 100, "cp": "C", "side": "unknown", "notional": 5e5, "spot": 100},
        {
            "ts": datetime(2026, 12, 18, 16, 10),
            "strike": 100,
            "cp": "C",
            "side": "buy",
            "notional": 7e6,
            "spot": 100,
        },
    ]
    out = SD.prem_lines(prints)
    assert out["lines"] == [["10:00", 2.0, -1.0]]
    assert out["totals"]["tied"] == 9.0 and out["totals"]["unknown"] == 0.5
    for q in prints:
        q["expiry"] = date(2027, 1, 15)
    big = SD.big_trades(prints, floor=1e6)
    assert big[0] == [
        "16:10",
        100.0,
        "C",
        "2027-01-15",
        "buy",
        7.0,
        100.0,
    ]  # stock-tied 140P not a marker
    assert [b[5] for b in big] == [7.0, 2.0, 1.0]


def test_bars_from_tape_and_slot():
    p = [
        {"ts": datetime(2026, 12, 18, 9, 31), "spot": 10.0},
        {"ts": datetime(2026, 12, 18, 9, 34), "spot": 11.0},
        {"ts": datetime(2026, 12, 18, 9, 36), "spot": 9.0},
    ]
    assert SD.bars_from_tape(p) == [
        ["09:30", 10.0, 11.0, 10.0, 11.0],
        ["09:35", 9.0, 9.0, 9.0, 9.0],
    ]
    assert SD.slot(datetime(2026, 12, 18, 15, 59)) == "15:55"


def test_page_wiring():
    page = (ROOT / "scripts" / "cvxmap" / "stock_page.html").read_text(encoding="utf-8")
    assert 'id="pDay"' in page and "stock/day/${s}.json" in page and "function drawDay()" in page
    assert "drawDay();drawPrice();" in page and '"fDay","fPrem"' in page
    help_ = (ROOT / "scripts" / "cvxmap" / "cvx_cockpit.html").read_text(encoding="utf-8")
    assert "<dt>Today and tomorrow</dt>" in help_
