"""Tests for the 0DTE grind credit-spread alert (trading_intel/strategies/grind_spread.py) and its nightly paper job.
Created 2026-12-19. Pure: no DB. Fixture = the real 2026-12-18 inputs (SPX minute bars + 0DTE tape IV per 3-min bar
+ the entry-minute quotes of the 11:00 alert), pulled from the NAS DB the night the job was built."""
from __future__ import annotations

import json
from pathlib import Path

from trading_intel.scheduler.jobs import grind_spread as job
from trading_intel.strategies import grind_spread as gs

FX = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "grind_spread_20261218.json").read_text())


def _real_bars() -> list[dict]:
    bars = gs.bars_3m([tuple(m) for m in FX["minutes"]])
    gs.attach_vol(bars, {int(k): tuple(v) for k, v in FX["vol"].items()})
    return bars


def test_bars_3m_groups_from_0930() -> None:
    b = gs.bars_3m([(570, 10, 9, 9.5), (571, 11, 9.2, 10.5), (572, 10.8, 8.0, 9.0), (573, 9.1, 9.0, 9.05),
                    (960, 1, 1, 1)])
    assert [x["t"] for x in b] == [570, 573]
    assert b[0] == {"t": 570, "h": 11, "l": 8.0, "c": 9.0}


def test_attach_vol_carries_two_bars_only() -> None:
    bars = [{"t": 570 + 3 * i, "h": 1, "l": 1, "c": 1} for i in range(5)]
    gs.attach_vol(bars, {570: (0.30, 5, 0.20, 5, 0.25, 5), 579: (0.31, 1, 0.21, 9, 0.26, 9)})
    assert round(bars[0]["RR"], 6) == 10.0
    assert bars[2]["ivp"] == 0.30 and bars[3]["ivp"] is None       # carried 2 bars; 579 had 1 put print
    assert bars[3]["ivc"] == 0.21 and bars[4]["ivc"] == 0.21 and bars[3]["RR"] is None
    assert bars[4]["ATM"] == 26.0 and bars[1]["ATMf"] == 25.0


def test_label_thresholds() -> None:
    assert gs.label("dn", 0.2) == "SELL" and gs.label("dn", -3.0) == "WAIT" and gs.label("dn", -1.0) is None
    assert gs.label("up", -4.0) == "SELL" and gs.label("up", 0.5) == "WAIT" and gs.label("up", -1.0) is None


def test_real_20261218_events() -> None:
    ev = gs.events(_real_bars())
    assert [(e["t"], e["side"], e["group"]) for e in ev] == [(624, "up", "SELL"), (657, "up", "SELL"),
                                                             (702, "up", "SELL")]
    assert ev == FX["events"]
    assert all(gs.FIRST_T <= e["t"] <= gs.LAST_T and e["entry_min"] == e["t"] + 3 for e in ev)


def test_real_20261218_strike_pick() -> None:
    q = {(k, cp): (b, a) for k, cp, b, a in FX["entry_quotes"]}
    e = FX["entry_event"]
    assert gs.pick_strike(q, e["spot"], e["side"]) == (7330.0, 0.85)     # farthest 15-wide paying >= $0.75


def test_pick_strike_farthest_paying() -> None:
    q = {(7050.0, "P"): (1.00, 1.10), (7035.0, "P"): (0.20, 0.25),   # 7050/7035 pays 0.75
         (7040.0, "P"): (0.70, 0.80), (7025.0, "P"): (0.10, 0.15),   # 7040/7025 pays 0.55
         (7095.0, "P"): (5.0, 5.2), (7080.0, "P"): (3.0, 3.1)}       # only 5 pts out: never used
    assert gs.pick_strike(q, 7100.0, "dn") == (7050.0, 0.75)
    assert gs.pick_strike(q, 7100.0, "dn", min_credit=1.0) is None


def test_walk_stop_and_settle() -> None:
    path = [{"m": 700, (7050.0, "P"): (1.5, 1.6), (7035.0, "P"): (0.4, 0.5)},     # mid 1.10
            {"m": 701, (7050.0, "P"): (4.0, 4.2), (7035.0, "P"): (0.9, 1.0)}]     # mid 3.15 >= 4 x 0.75
    r = gs.walk(path, 7050.0, "dn", 15, 0.75, 7000.0)
    assert r["exit"] == "stop" and r["exit_min"] == 701 and r["pnl_pts"] == round(0.75 - (4.2 - 0.9), 2)
    assert r["usd"] == round(r["pnl_pts"] * 100 - 4 * gs.COMMISSION, 2)
    r = gs.walk(path[:1], 7050.0, "dn", 15, 0.75, 7045.0)          # settles 5 pts in the money
    assert r["exit"] == "settled" and r["pnl_pts"] == -4.25
    r = gs.walk([], 7330.0, "up", 15, 0.85, 7303.0)
    assert r["pnl_pts"] == 0.85 and r["usd"] == round(85 - 2 * gs.COMMISSION, 2)


def test_score_pass_rule() -> None:
    weeks = ["2026-11-30", "2026-12-07", "2026-12-14"]
    tr = [{"group": "SELL", "width": 15.0, "usd": 80.0, "week": weeks[i % 3]} for i in range(30)]
    tr += [{"group": "WAIT", "width": 15.0, "usd": -300.0, "week": weeks[0]}]
    rows = {(r["group"], r["width"]): r for r in gs.score(tr)}
    assert rows[("SELL", 15.0)]["passes"] and rows[("SELL", 15.0)]["n"] == 30
    assert not rows[("WAIT", 15.0)]["passes"]
    assert not gs.score(tr[:29])[0]["passes"]                      # under 30 trades
    tr[2]["usd"] = -2000.0                                           # week 3 now negative
    assert not {(r["group"], r["width"]): r for r in gs.score(tr)}[("SELL", 15.0)]["passes"]


def test_score_text() -> None:
    txt = job.score_text([{"group": "SELL", "width": 15.0, "n": 16, "win": 88, "avg": 37, "total": 592,
                           "passes": False}])
    assert "SELL alerts, 15 wide: 16 trades, 88% won, avg $+37, total $+592" in txt
