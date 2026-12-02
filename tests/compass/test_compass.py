"""Compass (Macro view, 2026-11-20): the maths, the scanners, and one job run on SQLite into the derived tables."""

import json
import math
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from trading_intel import compass as C
from trading_intel.chain_bank import BANK_SOURCE
from trading_intel.memory.models import Base, GreeksChain, GreeksSnapshot, OiChainDaily
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_desk import FinraShortVolume
from trading_intel.memory.models_equity import EquityBar, EquityMember
from trading_intel.memory.models_flow import Bars1m
from trading_intel.scheduler.jobs import compass as J

DAY = date(2026, 11, 19)


def test_hv_bb_sigma_rank():
    c = 100 * np.exp(np.cumsum(np.r_[0, np.full(40, 0.01) * np.resize([1, -1], 40)]))
    assert C.hv(c, 10) == pytest.approx(0.01 * math.sqrt(252) * math.sqrt(10 / 9), rel=0.02)
    assert C.bollinger_pctb([1.0] * 19 + [1.0]) is None and 0 <= C.bollinger_pctb(list(range(1, 21))) <= 1.2
    assert C.sigma_move(-0.02, 0.16) == pytest.approx(-0.02 / (0.16 / math.sqrt(252)))
    assert C.rank(list(range(10)), 5) is None and C.rank(list(range(100)), 49) == 0.5
    s = pd.Series([0.5, 0.52, 0.18, 0.51, 0.62, 0.55], index=range(6))
    assert 2 not in C.clean_iv(s).index and len(C.clean_iv(s)) == 5


def test_dark_stats():
    r, z = C.dark_stats([40] * 20 + [70], [100] * 21)
    assert r == 0.7 and z is None                       # flat history -> no z
    r, z = C.dark_stats([40, 42, 38, 41, 39] * 4 + [60], [100] * 21)
    assert r == 0.6 and z > 5


def _session(day, path, vol=None):
    ts = pd.date_range(datetime.combine(day, time(9, 30)), periods=390, freq="min")
    px = np.asarray(path, float)
    return pd.DataFrame({"ts": ts, "open": px, "high": px + 0.05, "low": px - 0.05, "close": px,
                         "volume": vol if vol is not None else np.full(390, 1000.0)})


def test_auction_day_types():
    up = _session(DAY, np.r_[np.full(60, 100.0) + np.resize([0, .2], 60), np.linspace(100.2, 104, 330)])
    a = C.auction(up)
    assert a["day_type"] == "trend" and a["close_vs_value"] in ("above", "in") and a["ib_high"] < a["high"]
    flat = _session(DAY, 100 + 0.5 * np.sin(np.arange(390) / 10))
    b = C.auction(flat, prior={"val": 100.6, "vah": 101.0})
    assert b["day_type"] == "normal" and b["open_vs_value"] == "below" and b["poor_high"] and b["poor_low"]
    assert b["val"] <= b["poc"] <= b["vah"]
    rows = [{"poc": 100.0, "low": 99, "high": 101, "val": 99.5, "vah": 100.5},
            {"poc": 103.0, "low": 102, "high": 104, "val": 102.5, "vah": 103.5},
            {"poc": 103.2, "low": 102.5, "high": 103.8, "val": 102.8, "vah": 103.4}]
    assert C.naked_pocs(rows) == [100.0]
    assert not C.balance(rows) and C.balance(rows[1:] + [{"val": 103.0, "vah": 103.3}])


def test_flags():
    f = C.flags({"sigma_move": -2.4, "iv_rank": 0.95, "iv30": 0.4, "carry": 0.2, "ts_30_90": 1.1, "close": 100,
                 "gex": -1, "gex_flip": 101, "call_wall": 100.5, "dark_ratio": 0.6, "dark_z": 1.5, "ret5": -0.05,
                 "open_vs_value": "below", "close_vs_value": "below", "prem_usd": 5e6, "call_share": 0.2,
                 "vwap": 101, "naked_pocs": [99.5]})
    for k in ("big_move", "iv_high", "carry_rich", "term_inverted", "neg_gamma_flip", "near_wall", "dark_high_falling",
              "outside_value", "put_tilt", "naked_poc"):
        assert k in f, k
    assert "accumulation" not in f and all(k in C.SCANNERS for k in f)
    assert C.flags({}) == []


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    T = Base.metadata.tables
    Base.metadata.create_all(eng, tables=[T[t] for t in ("equity_bars", "equity_members", "greeks_snapshots",
                                                         "greeks_chain", "oi_chain_daily", "finra_short_volume",
                                                         "bars_1m", "compass_daily",
                                                         "tas_daily_flow", "equity_stages", "earnings_events")])
    with Session(eng) as s:
        yield s


def test_job_build(db, tmp_path):
    days = [d for d in (DAY - timedelta(days=k) for k in range(200, -1, -1)) if d.weekday() < 5]
    rng = np.random.default_rng(1)
    for sym, start in (("SPY", 600.0), ("NVDA", 150.0), ("TLT", 90.0)):
        px = start * np.exp(np.cumsum(rng.normal(0, 0.012, len(days))))
        px[-1] = px[-2] * 0.97                                   # -3% on the day
        for d, p in zip(days, px):
            db.add(EquityBar(symbol=sym, date=d, open=p, high=p * 1.005, low=p * 0.995, close=float(p), volume=1_000_000))
    db.add(EquityMember(symbol="NVDA", index_code="SP500", start_date=date(2020, 1, 1), end_date=None, source="t"))
    for i, d in enumerate(days[-60:]):
        db.add(OiChainDaily(symbol="NVDA", ts=d, source="convex_eod", spot=150, atm_iv_30d=0.40 + 0.002 * i,
                            call_wall=200.0, put_wall=100.0))
        db.add(FinraShortVolume(date=d, symbol="NVDA", short_volume=40 + (i % 3) + (30 if d == DAY else 0), total_volume=100))
    from trading_intel.memory.models import TasDailyFlow
    from trading_intel.memory.models_equity import EquityStage

    db.add(TasDailyFlow(trade_date=DAY, root="NVDA", total_notional=5e7, pct_buy=0.62, net_dollar_delta=1e7,
                        net_premium_call_put=2e7))
    db.add(EquityStage(date=DAY, symbol="NVDA", code="4A", stage=4, xatr=1.0, wstage=4, mrs=-3.0))
    snap_ts = datetime.combine(DAY, time(16, 5))
    db.add(GreeksSnapshot(symbol="SPY", ts=snap_ts, spot=600, iv30=0.18, iv90=0.17, ts_30_90=1.06, skew25_30=0.05,
                          gex_total=-5.0, gex_flip=float(db.scalar(select(EquityBar.close).where(EquityBar.symbol == "SPY", EquityBar.date == DAY))) * 1.01,
                          call_premium_usd=1e6, put_premium_usd=9e6, source=BANK_SOURCE))
    db.add(GreeksChain(symbol="SPY", ts=snap_ts, expiry=DAY + timedelta(days=8), strike=600, cp="C", oi=10, gxoi=50,
                       iv=0.18, spot=600, source=BANK_SOURCE))
    for m in range(390):
        t = datetime.combine(DAY, time(9, 30)) + timedelta(minutes=m)
        db.add(Bars1m(symbol="SPY", ts=t, source="fmp", open=600, high=600.2, low=599.8, close=600 - m * 0.01, volume=1000))
    for d in days[-30:-5]:          # 0088: one-time history rows feed the skew rank; TLT's must survive the build
        db.add(CompassDaily(symbol="SPY", date=d, skew25=0.03, iv30=0.2, skew_src="hist"))
    db.add(CompassDaily(symbol="TLT", date=DAY, skew25=0.02, skew25_60=0.01, iv60=0.15, skew_src="hist"))
    db.commit()
    out = J.run(db, day=DAY, steps=("auction", "build"), out_dir=tmp_path)
    assert not out["errors"] and out["auction"]["names"] == 1 and out["build"]["rows"] == 3
    j = json.loads((tmp_path / "compass.json").read_text())
    nv, spy = j["names"]["NVDA"], j["names"]["SPY"]
    assert nv["iv_src"] == "convex_eod" and nv["iv_rank"] == 1.0 and "iv_high" in nv["flags"]
    assert nv["sigma_move"] == pytest.approx(nv["ret1"] / (0.518 / math.sqrt(252)), rel=0.01)
    assert nv["dark_ratio"] == pytest.approx(0.71, abs=0.02) and "dark_spike" in nv["flags"]
    assert spy["iv_src"] == BANK_SOURCE and "term_inverted" in spy["flags"] and "neg_gamma_flip" in spy["flags"]
    assert "put_tilt" in spy["flags"] and spy["poc"] is not None and spy["call_wall"] == 600
    p_spy = json.loads((tmp_path / "compass_p" / "SPY.json").read_text())
    assert j["groups"]["Indices"][0] == "SPY" and len(p_spy["d"]) == 120 and p_spy["date"] == "2026-11-19"
    assert p_spy["gamma"]["k"] == [600.0]
    pb = p_spy["pb"]                                    # 2026-11-30 (0t): positioning board from the bank chain
    assert pb["all"]["rows"] == [{"k": 600.0, "n": 5000}] and pb["all"]["pos"]["k"] == 600.0
    assert pb["all"]["pos"]["pct_adv"] == pytest.approx(5000 * 600 * 0.01 / 1_000_000 * 100, rel=1e-6)
    assert pb["week"]["net"] == 5000 and pb["adv"] == 1_000_000 and j["market"]["ref"] == "SPY"
    assert sorted(f.stem for f in (tmp_path / "compass_p").glob("*.json")) == ["NVDA", "SPY", "TLT"]   # every name
    sc = {s["id"]: s for s in j["scanners"]}
    assert "NVDA" in sc["iv_high"]["hits"] and sc["iv_high"]["meaning"]
    assert db.scalar(select(func.count()).select_from(CompassDaily).where(CompassDaily.date == DAY)) == 3
    assert db.scalar(select(func.count()).select_from(CompassDaily).where(CompassDaily.poc.is_not(None))) == 1
    assert spy["skew_rank"] == 1.0                                  # 25 history days below today's 0.05
    tlt = db.scalars(select(CompassDaily).where(CompassDaily.symbol == "TLT", CompassDaily.date == DAY)).one()
    assert tlt.skew25 == 0.02 and tlt.iv60 == 0.15 and tlt.skew_src == "hist"   # no bank skew -> history kept
    spy_row = db.scalars(select(CompassDaily).where(CompassDaily.symbol == "SPY", CompassDaily.date == DAY)).one()   # one row: auction + read
    assert spy_row.day_type and spy_row.auc_minutes == 390 and spy_row.iv_src == BANK_SOURCE  # history IV30 (0088)
    row = db.scalars(select(CompassDaily).where(CompassDaily.symbol == "NVDA", CompassDaily.date == DAY)).one()     # 0075 columns, one table
    assert row.tas_buy_pct == 0.62 and row.tas_net_cp_usd == 2e7 and row.vp_poc_3m is not None
    assert row.dv_rank is not None and row.dv_days >= 100 and nv["wstage"] == 4 and nv["tas_buy_pct"] == 0.62
    assert [x["symbol"] for x in j["levels"]["index"]] == ["SPY"] and "unusual" in j["levels"]
    J.run(db, day=DAY, steps=("build",), out_dir=tmp_path)                         # re-run: upsert, no duplicates
    assert db.scalar(select(func.count()).select_from(CompassDaily).where(CompassDaily.date == DAY)) == 3
    assert spy_row.skew_src == "bank"
    assert J.run(db, day=date(2026, 11, 21), out_dir=tmp_path) == {"skipped": "not_a_trading_session"}


def test_enrich_sets_convexity_flag_and_levels():
    from trading_intel.compass import enrich as E

    days = [d for d in (DAY - timedelta(days=k) for k in range(300, -1, -1)) if d.weekday() < 5]
    px = np.linspace(80, 100, len(days))
    bars = pd.DataFrame({"date": days, "close": px, "high": px + 1, "low": px - 1, "volume": np.full(len(days), 1e6)})
    r = {"symbol": "AAA", "grp": "stock", "iv_src": "convex_eod", "close": 100.0, "iv30": 0.3, "iv_rank": 0.1,
         "carry": -0.02, "ts_30_90": 0.9, "skew_rank": 0.5, "prem_usd": 2e6, "flags": []}
    lv = E.enrich(r, bars, {"tas_buy_pct": 0.7, "tas_prem_usd": 1e6, "tas_net_delta_usd": 1.0, "tas_net_cp_usd": 2.0},
                  {"code": "2B", "wstage": 2, "mrs": 5.0}, None, DAY)
    assert "cx_up" in r["flags"] and r["cx_score"] > 0 and r["tas_buy_pct"] == 0.7
    assert r["vp_poc_3m"] and r["dv_rank"] and lv["m3"]["bars"]
    r2 = dict(r, flags=[])
    E.enrich(r2, bars, None, {"code": "2B", "wstage": 2, "mrs": 5.0}, DAY + timedelta(days=10), DAY)   # earnings soon
    assert not any(f.startswith("cx_") for f in r2["flags"])
