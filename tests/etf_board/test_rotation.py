"""Hidden-rotation read on the ETF board (2026-11-23): trading_intel/etf_board/rotation.py + the build wiring."""

import math
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.etf_board import rotation as rot
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar
from trading_intel.memory.models_etf import EtfHolding
from trading_intel.memory.models_flow import Bars1m, FlowUndDaily
from trading_intel.scheduler.jobs import etf_board as J


def _line(n, drift, turn_at=None, drift2=None):
    out, c = [], 100.0
    for i in range(n):
        c *= 1 + (drift2 if turn_at is not None and i >= turn_at else drift)
        out.append(c)
    return out


def test_rrg_quadrants():
    spy = _line(90, 0.001)
    lead = rot.rrg(rot.rs_series(_line(90, 0.004), spy))               # steadily beating SPY
    lag = rot.rrg(rot.rs_series(_line(90, -0.002), spy))               # steadily behind
    turn = rot.rrg(rot.rs_series(_line(90, -0.004, 80, 0.006), spy))   # long slide, then 10 days of catch-up
    assert lead["quadrant"] == "leading" and lead["rs_ratio"] > 100 and lead["rs_mom"] >= 100
    assert lag["quadrant"] == "lagging"
    assert turn["quadrant"] == "improving" and turn["rs_ratio"] < 100 < turn["rs_mom"]
    assert len(lead["tail"]) == len(rot.TAIL) and lead["tail"][-1] == [lead["rs_ratio"], lead["rs_mom"]]
    assert rot.rrg(rot.rs_series(_line(40, 0.01), _line(40, 0.0)))["quadrant"] is None  # too short -> blank


def test_legs_read_and_score():
    row = {"bsr": 3.0, "building": 0.2, "iv_chg_5d": -1.2, "iv": 0.20, "price_vol": 1.5}
    lg = rot.legs(row, 0.030, 0.045)                     # skew down 1.5 pts = upside bid
    assert lg == {"flow": 1, "vol": 1, "skew": 1}
    assert rot.read("lagging", lg) == "quiet buying" and rot.read("leading", lg) == "confirmed in"
    out = rot.legs({"bsr": -4.0, "building": -0.1, "iv_chg_5d": 0.9}, 0.05, 0.04)
    assert out == {"flow": -1, "vol": -1, "skew": -1}
    assert rot.read("leading", out) == "quiet selling" and rot.read("lagging", out) == "confirmed out"
    assert rot.read("leading", {"flow": 1, "vol": -1, "skew": 0}) == "mixed"
    assert rot.legs({"bsr": 2.0, "building": -0.3}, None, None) == {"flow": 0, "vol": 0, "skew": 0}  # disagree -> 0
    assert rot.score(lg, "improving") == 4 and rot.score(out, "weakening") == -4


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    for m in (EquityBar, Bars1m, FlowUndDaily, CompassDaily, EtfHolding):
        m.__table__.create(eng)
    with Session(eng) as s:
        yield s


def test_build_adds_rotation_from_owner_tables(session, tmp_path, monkeypatch):
    day = date(2026, 11, 20)
    d, k = day - timedelta(days=140), 0
    while d < day:
        if d.weekday() < 5:
            k += 1
            for sym, c in (("SPY", 100 * 1.001 ** k), ("QQQ", 100 * 1.001 ** k),
                           ("XLE", 100 * 0.996 ** min(k, 92) * 1.007 ** max(0, k - 92))):
                session.add(EquityBar(symbol=sym, date=d, open=c, high=c, low=c, close=c, volume=1000))
        d += timedelta(days=1)
    for i, v in enumerate((0.06, 0.06, 0.055, 0.05, 0.045, 0.04)):  # XLE puts getting cheaper vs calls
        session.add(CompassDaily(symbol="XLE", date=day - timedelta(days=7 - i), grp="Sectors", skew25=v))
    session.commit()
    monkeypatch.setattr(J, "COCKPIT_DATA", tmp_path)
    rows = {r["symbol"]: r for r in J.build(session, day, store=False)}
    xle, spy = rows["XLE"], rows["SPY"]
    assert xle["quadrant"] == "improving" and xle["rs_ratio"] < 100 < xle["rs_mom"]
    assert xle["skew_chg"] == pytest.approx(-2.0) and xle["leg_skew"] == 1
    assert xle["rot_read"] in rot.READS and xle["tail"] and xle["rel20"] is not None
    assert spy["rs_ratio"] is None and spy["rot_read"] is None          # SPY is the yardstick
    assert rows["UNG"]["quadrant"] is None                               # no bars -> blank, no crash
    assert math.isfinite(xle["rot_score"])


def test_paper_track_scores_calls_vs_spy():
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(40)]
    spy = {d: 100.0 for d in days}
    up = {d: 100.0 + i for i, d in enumerate(days)}            # beats SPY every day
    dn = {d: 100.0 - i * 0.5 for i, d in enumerate(days)}      # lags SPY
    calls = [(days[0], "UP", "quiet buying"), (days[1], "DN", "quiet selling"), (days[2], "DN", "quiet buying"),
             (days[30], "UP", "mixed"), (days[38], "UP", "quiet buying")]   # day 38: too recent for 5 sessions
    t = rot.track(calls, {"UP": up, "DN": dn}, spy, days)
    qb, qs = t["quiet buying"], t["quiet selling"]
    assert qb[5]["n"] == 2 and qb[5]["right_pct"] == 50.0          # UP went the read's way, DN did not
    assert qs[10]["n"] == 1 and qs[10]["right_pct"] == 100.0 and qs[10]["avg_excess_pct"] == pytest.approx(-5.03)
    assert t["all ETF-days"][5]["n"] == 4 and t["mixed"][20]["n"] == 0  # day 30 + 20 sessions runs past the data
    assert t["confirmed in"][5]["n"] == 0 and t["confirmed in"][5]["avg_excess_pct"] is None


def test_build_stores_the_call_and_tracks_it(session, tmp_path, monkeypatch):
    import json

    day = date(2026, 11, 20)
    d, k = day - timedelta(days=200), 0
    while d <= day:
        if d.weekday() < 5:
            k += 1
            for sym, c in (("SPY", 100.0), ("QQQ", 100.0), ("XLE", 100 * 1.004 ** k)):
                session.add(EquityBar(symbol=sym, date=d, open=c, high=c, low=c, close=c, volume=1000))
        d += timedelta(days=1)
    session.add(CompassDaily(symbol="XLE", date=day - timedelta(days=14), rot_read="confirmed in", rot_score=3))
    session.commit()
    monkeypatch.setattr(J, "COCKPIT_DATA", tmp_path)
    J.build(session, day)
    row = session.get(CompassDaily, ("XLE", day))
    assert row.rot_read in rot.READS and row.rot_score is not None          # today's call kept (0080)
    tr = json.loads((tmp_path / "etf_board.json").read_text(encoding="utf-8"))["track"]
    assert tr["calls"] >= 2 and tr["by_read"]["confirmed in"]["5"]["n"] == 1
    assert tr["by_read"]["confirmed in"]["5"]["right_pct"] == 100.0
