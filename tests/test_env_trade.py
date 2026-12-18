"""Tests for the 0DTE environment playbook (trading_intel/strategies/env_trade.py + scheduler/jobs/env_trade.py page /
score / paper walk). Created 2026-12-16. Pure: no DB."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from trading_intel.scheduler.jobs import env_trade as job
from trading_intel.strategies import env_trade as et

D = date(2026, 12, 16)


def test_fed_day_skips() -> None:
    e = et.environment(date(2026, 12, 9), 1e9, 5.0, 7000, 6900, 50, "Normal", 0.9)
    assert e["branch"] == "SKIP"
    assert date(2027, 11, 17).isoformat() in et.FOMC_DAYS and "2027-10-27" not in et.FOMC_DAYS


def test_branches() -> None:
    assert et.environment(D, 1e9, 5.0, 7000, 6900, 50, "Normal", 0.9)["branch"] == "SELL_PREMIUM"
    assert et.environment(D, -1e9, -7.0, 6897, 7029, 46, "Large", 1.02)["branch"] == "DIRECTIONAL"
    assert et.environment(D, 1e9, -2.0, 7000, 6900, 50, None, None)["branch"] == "DIRECTIONAL"
    assert et.environment(D, 1e9, 5.0, 7000, 6990, 50, None, None)["branch"] == "WAIT"   # 10 pts = 0.2 EM from flip
    e = et.environment(D, None, None, 7000, None, 50, None, None)
    assert e["branch"] == "WAIT" and e["of"] == 1   # only the Fed check is known


def test_checklist_counts() -> None:
    e = et.environment(D, -1e9, -7.4, 6897, 7029, 46, "Large", 1.02)
    names = [c["name"] for c in e["checks"]]
    assert len(names) == 6 and e["agree"] == 2 and e["of"] == 6


def test_legs_and_fill() -> None:
    legs = et.credit_legs(7000, 40, "put")
    assert legs == [(6960.0, "P", -1), (6935.0, "P", 1)]
    q = {(6960.0, "P"): (2.0, 2.2), (6935.0, "P"): (0.6, 0.7)}
    assert abs(et.fill(legs, q, opening=True) - 1.3) < 1e-9     # sell 6960 at 2.0, buy 6935 at 0.7
    assert abs(et.fill(legs, q, opening=False) - (-1.6)) < 1e-9  # buy back 6960 at 2.2, sell 6935 at 0.6
    assert et.fill(legs, {(6960.0, "P"): (2.0, 2.2)}, opening=True) is None
    assert et.debit_legs(7003, True) == [(7005.0, "C", 1), (7030.0, "C", -1)]
    assert et.debit_legs(7000, False, 40) == [(6980.0, "P", 1), (6955.0, "P", -1)]   # R1: half an EM below
    assert et.settle(legs, 6950) == -10.0 and et.settle(legs, 7100) == 0.0
    assert et.fly_legs(7100, 7080) == [(7080.0, "C", 1), (7100.0, "C", -2), (7120.0, "C", 1)]
    assert et.fly_legs(7050, 7080)[1] == (7050.0, "P", -2)
    assert "M2F" in et.RULES_ON
    assert et.dollars(1.3, 2, 1) == 127.6


def _bars(path: list[float]) -> list[dict]:
    t0 = datetime(2026, 12, 16, 9, 45)
    return [{"ts": t0 + timedelta(minutes=15 * i), "open": p, "high": p + 1, "low": p - 1, "close": p}
            for i, p in enumerate(path)]


def test_first_break() -> None:
    b = _bars([7000, 7002, 6998, 7001, 7004, 7010, 7012] + [7012] * 20)
    br = et.first_break(b)
    assert br and br["up"] and br["ts"].hour == 10 and br["ts"].minute == 45 and br["hi"] == 7003
    assert et.first_break(_bars([7000] * 26)) is None
    late = _bars([7000] * 18 + [6990] + [6990] * 8)   # first close below the first-hour low at 14:15 -> too late
    assert et.first_break(late) is None


def test_walk_target_stop_and_settle() -> None:
    legs = et.credit_legs(7000, 40, "put")
    q = {"09:45": {(6960.0, "P"): (2.0, 2.1), (6935.0, "P"): (0.5, 0.6), "_spot": 7000},
         "10:00": {(6960.0, "P"): (0.8, 0.9), (6935.0, "P"): (0.2, 0.3), "_spot": 7010}}
    r = job._walk(legs, q, "09:45", 7020, 0.5 * 1.4, 2 * 1.4)
    assert r["exit"] == "target" and r["pnl_pts"] == 0.7
    r2 = job._walk(legs, q, "09:45", 7020, None, None)
    assert r2["exit"] == "settled" and r2["pnl_pts"] == 1.4 and r2["usd"] == 137.6
    q["10:00"] = {(6960.0, "P"): (6.0, 6.2), (6935.0, "P"): (1.0, 1.1), "_spot": 6965}
    r3 = job._walk(legs, q, "09:45", 7020, 0.7, 2.8)
    assert r3["exit"] == "stop"
    assert job._walk(legs, q, "09:30", 7020, None, None) is None


def test_score_and_page() -> None:
    trades = [{"trade": "credit put", "variant": "hold", "branch": "SELL_PREMIUM", "usd": 100.0, "day": "2026-12-15",
               "entry": "09:45", "exit": "settled", "exit_at": "16:00"},
              {"trade": "credit call", "variant": "50pct_2x", "branch": "DIRECTIONAL", "usd": -300.0,
               "day": "2026-12-15", "entry": "09:45", "exit": "stop", "exit_at": "11:00"},
              {"trade": "R1 put break", "variant": "3x_target", "branch": "DIRECTIONAL", "usd": 500.0,
               "day": "2026-12-15", "entry": "11:00", "exit": "target", "exit_at": "12:00"},
              {"trade": "mirror call break", "variant": "3x_target", "branch": "WAIT", "usd": -400.0,
               "day": "2026-12-14", "entry": "11:00", "exit": "time", "exit_at": "15:45"},
              {"trade": "M1 gamma zero line broken down", "variant": "3x_target", "branch": "SELL_PREMIUM",
               "usd": 1485.0, "day": "2026-12-14", "entry": "10:50", "exit": "target", "exit_at": "12:20"},
              {"trade": "M4 10:00 call wall broken", "variant": "3x_target", "branch": "WAIT", "usd": -310.0,
               "day": "2026-12-01", "entry": "11:15", "exit": "time", "exit_at": "15:45"}]
    rows = job.score(trades)
    by = {(r["kind"], r["branch"]): r for r in rows}
    assert by[("credit hold", "SELL_PREMIUM")]["allowed"] is True
    assert by[("credit 50pct_2x", "DIRECTIONAL")]["allowed"] is False
    assert by[("R1", "DIRECTIONAL")]["allowed"] is True and by[("R1", "DIRECTIONAL")]["passes"] is False
    assert by[("mirror", "WAIT")]["allowed"] is False
    assert by[("M1", "SELL_PREMIUM")]["allowed"] is True and by[("M4", "WAIT")]["allowed"] is False
    e = et.environment(D, -1e9, -7.4, 6897, 7029, 46, "Large", 1.02)
    e.update(day="2026-12-16", at="09:45")
    h = job.page(e, rows, trades)
    assert "<script" not in h and "Directional only" in h and "-$300" in h and "+$500" in h
    assert "gamma zero line broken down" in h
    assert "Directional only" in job.card_text(e)


def test_scorecard_pass_rule() -> None:
    t = [{"branch": "SELL_PREMIUM", "pnl": 10.0}] * 30
    assert et.scorecard(t)["SELL_PREMIUM"]["passes"] is True
    assert et.scorecard(t[:29])["SELL_PREMIUM"]["passes"] is False
