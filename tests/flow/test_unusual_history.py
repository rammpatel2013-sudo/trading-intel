"""Unusual contracts history from the end-of-day chain (2026-12-07): rule v1 + context on past sessions."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from trading_intel.flow import unusual_history as H
from trading_intel.memory.models import TasUnusualContract

D3, D4, D7 = date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 7)
ROOT = Path(__file__).resolve().parents[2]
EXP = "2027-03-19"


@pytest.fixture
def engine():
    eng = create_engine("sqlite://", future=True)
    TasUnusualContract.__table__.create(eng)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE oi_chain_eod (symbol TEXT, ts TIMESTAMP, source TEXT, expiry DATE, strike FLOAT, "
                       "cp TEXT, volume INTEGER, oi INTEGER, oi_change INTEGER, bid_price FLOAT, ask_price FLOAT, "
                       "iv FLOAT, gxoi FLOAT, vxoi FLOAT)"))
        c.execute(text("CREATE TABLE greeks_chain (symbol TEXT, ts TIMESTAMP, source TEXT, root TEXT, expiry DATE, "
                       "strike FLOAT, cp TEXT, oi INTEGER, volume INTEGER, bid FLOAT, ask FLOAT, px_vwap FLOAT, "
                       "iv FLOAT, gxoi FLOAT, vxoi FLOAT)"))
        c.execute(text("CREATE TABLE tas_prints (trade_date DATE, root TEXT, expiry DATE, strike FLOAT, cp TEXT, "
                       "side TEXT, size INTEGER)"))
        c.execute(text("CREATE TABLE compass_daily (symbol TEXT, date DATE, opt_vol20 FLOAT, prem_usd FLOAT)"))
        c.execute(text("CREATE TABLE equity_bars (symbol TEXT, date DATE, open FLOAT, high FLOAT, low FLOAT, "
                       "close FLOAT, volume INTEGER)"))
        c.execute(text("CREATE TABLE earnings_events (symbol TEXT, date DATE, time TEXT)"))
        c.execute(text("CREATE TABLE equity_gate_daily (date DATE, color TEXT, score INTEGER)"))
        c.execute(text("INSERT INTO earnings_events VALUES ('MOD', '2026-11-03', 'AMC')"))
        c.execute(text("INSERT INTO equity_gate_daily VALUES ('2026-12-03', 'red', -2)"))
        days = list(pd.bdate_range(end="2026-12-03", periods=80))
        for i, d in enumerate(days):
            px = 110 + 0.48 * i
            for sym in ("MOD", "SPY", "XYZ"):
                c.execute(text("INSERT INTO equity_bars VALUES (:s, :d, :o, :h, :l, :c, 1)"),
                          {"s": sym, "d": d.date().isoformat(), "o": px, "h": px + 2, "l": px - 2, "c": px})
        for sym, d, px in (("MOD", "2026-12-04", 142.59), ("MOD", "2026-12-07", 235.0), ("SPY", "2026-12-04", 1.0),
                           ("SPY", "2026-12-07", 1.0), ("XYZ", "2026-12-04", 150.0)):
            c.execute(text("INSERT INTO equity_bars VALUES (:s, :d, :c, :c, :c, :c, 1)"), {"s": sym, "d": d, "c": px})
        for d, v in (("2026-12-02", 7855.0), ("2026-12-03", 6236.75)):
            c.execute(text("INSERT INTO compass_daily VALUES ('MOD', :d, :v, 2700000.0)"), {"d": d, "v": v})
            c.execute(text("INSERT INTO compass_daily VALUES ('XYZ', :d, 1000.0, 50000.0)"), {"d": d})
        # the end-of-day chain: MOD Mar-27 190C - Thu 154 lots vs 34 open, Fri 765 vs 120, Mon open 640
        for d, vol, oi, ch in (("2026-12-02", 0, 34, 0), ("2026-12-03", 154, 34, 0), ("2026-12-04", 765, 120, 86),
                               ("2026-12-07", 2000, 640, 520)):
            c.execute(text("INSERT INTO oi_chain_eod VALUES ('MOD', :ts, 'convex_eod', :e, 190.0, 'C', :v, :oi, :ch, "
                           "7.2, 7.6, 0.62, 50.0, 900.0)"), {"ts": d + " 00:00:00", "e": EXP, "v": vol, "oi": oi,
                                                             "ch": ch})
            c.execute(text("INSERT INTO oi_chain_eod VALUES ('MOD', :ts, 'convex_eod', :e, 135.0, 'P', 40, 300, 0, "
                           "1.0, 1.2, 0.7, 400.0, 100.0)"), {"ts": d + " 00:00:00", "e": EXP})
            c.execute(text("INSERT INTO oi_chain_eod VALUES ('MOD', :ts, 'cvx_full', :e, 190.0, 'C', 9999, 1, 0, "
                           "1, 1, 1, 1, 1)"), {"ts": d + " 00:00:00", "e": EXP})        # other sources ignored
        # the 16:05 bank: AAPL marks the first bank day; XYZ is only in the bank
        c.execute(text("INSERT INTO greeks_chain VALUES ('AAPL', '2026-12-03 16:05:00', 'cvforge_bank', 'AAPL', :e, "
                       "200, 'C', 1, 1, 1, 1, 1, 0.3, 1, 1)"), {"e": EXP})
        c.execute(text("INSERT INTO greeks_chain VALUES ('XYZ', '2026-12-04 16:05:00', 'cvforge_bank', 'XYZ', "
                       "'2026-12-18', 160.0, 'C', 10, 400, 2.0, 2.2, 2.1, 0.5, 5.0, 3.0)"))
        c.execute(text("INSERT INTO greeks_chain VALUES ('MOD', '2026-12-04 16:05:00', 'cvforge_bank', 'MOD', :e, "
                       "190.0, 'C', 120, 1, 7, 7, 7, 0.6, 1, 1)"), {"e": EXP})       # MOD is in the chain: bank skipped
        c.execute(text("INSERT INTO tas_prints VALUES ('2026-12-04', 'MOD', :e, 190.0, 'C', 'buy', 39)"), {"e": EXP})
    return eng


def test_history_flags_mod_friday_with_context(engine, monkeypatch):
    monkeypatch.setattr(H, "eastern_now", lambda: datetime(2026, 12, 8, 9, 0))
    sf = sessionmaker(engine)
    tops = {}
    got = H.run_range(sf, D4, D4, write_top=lambda d, t: tops.setdefault(d, t), log=lambda *_: None)
    assert got[D4] == 2
    with sf() as s:
        rows = {r.symbol: r for r in s.execute(select(TasUnusualContract)).scalars()}
    m = rows["MOD"]
    assert (m.source, m.lots, m.oi_prev, m.x_oi) == ("eod_chain", 765, 120, 6.38)
    assert m.pct_name == pytest.approx(765 / 6236.75 * 100, abs=0.01)
    assert m.premium_usd == pytest.approx(765 * 100 * 7.4) and m.avg_price == pytest.approx(7.4)
    assert (m.buy_lots, m.sell_lots, m.n_prints, m.spread_lots) == (39, 0, 0, None)
    assert m.accum_days == 1 and m.build                 # Thursday traded more than its open interest
    assert (m.oi_next, m.oi_read) == (640, "opened")
    assert m.spot == 142.59 and m.close_day == 142.59 and m.move_1d == pytest.approx(64.81, abs=0.01)
    assert m.vanna_level == 190.0 and m.market == "red" and m.confluence is not None
    tags = m.informed_tags.split(",")
    assert "single" not in tags                         # spread legs unknown in history: no point given
    assert {"otm", "bought", "no_earn", "worked", "horizon", "big"} <= set(tags) and m.informed >= 6
    x = rows["XYZ"]                                      # bank-only name: flagged from the 16:05 run
    assert (x.lots, x.oi_prev, x.source) == (400, 10, "eod_chain") and x.avg_price == pytest.approx(2.1)
    t = tops[D4]["MOD"]
    assert t[0][:9] == [EXP, 190.0, "C", 765, 120, 6.38, 86, 154, 100]
    assert len(t) == 2 and set(tops[D4]) == {"MOD", "XYZ"}


def test_thursday_is_not_flagged_and_live_rows_are_kept(engine, monkeypatch):
    monkeypatch.setattr(H, "eastern_now", lambda: datetime(2026, 12, 8, 9, 0))
    sf = sessionmaker(engine)
    with sf() as s:
        s.add(TasUnusualContract(trade_date=D4, root="MOD", expiry=date(2027, 3, 19), strike=190.0, cp="C",
                                 symbol="MOD", lots=724, n_prints=60, source="convex_tape", rule="v1", oi_prev=120,
                                 build=False))
        s.commit()
    H.run_range(sf, D3, D4, log=lambda *_: None)
    with sf() as s:
        rows = list(s.execute(select(TasUnusualContract).where(TasUnusualContract.symbol == "MOD")).scalars())
    assert [(r.trade_date, r.source, r.lots) for r in rows] == [(D4, "convex_tape", 724)]   # 12/03 only 2% of a day
    assert (rows[0].oi_next, rows[0].oi_read) == (640, "opened")                            # tape row still checked


def test_no_chain_no_rows(engine):
    sf = sessionmaker(engine)
    assert H.run_range(sf, date(2026, 11, 2), date(2026, 11, 3), log=lambda *_: None) == {}


def test_feed_writes_history_views(engine, tmp_path, monkeypatch):
    """Day files for every session, the per-stock index, the top-contracts table, and the morning catch-up."""
    monkeypatch.setattr(H, "eastern_now", lambda: datetime(2026, 12, 8, 9, 0))
    spec = importlib.util.spec_from_file_location("unusual_feed", ROOT / "scripts" / "unusual_feed.py")
    F = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(F)
    monkeypatch.setattr(F, "DIR", tmp_path / "unusual")
    sf = sessionmaker(engine)
    assert F.catch_up_history(sf, D7) == [D4]           # the previous session ran once its chain was on file
    assert F.catch_up_history(sf, D7) == []             # ... and only once
    F.write_day(sf, D4)
    F.write_index(sf)
    F.write_stocks(sf)
    st = json.loads((tmp_path / "unusual" / "stocks.json").read_text(encoding="utf-8"))
    assert st["MOD"][0][:2] == ["2026-12-04", 1] and st["MOD"][0][2] == 1     # day, flags, MOD-like count
    top = json.loads((tmp_path / "unusual" / "top_20261204.json").read_text(encoding="utf-8"))
    assert top["MOD"][0][3] == 765
    day = json.loads((tmp_path / "unusual" / "20261204.json").read_text(encoding="utf-8"))
    mod = next(r for r in day["rows"] if r["s"] == "MOD")
    assert mod["src"] == "eod" and mod["oi_read"] == "opened" and "n" not in mod      # empty fields dropped


def test_mcp_range_and_stock_history(engine, monkeypatch):
    from trading_intel.mcp.unusual_tools import unusual

    monkeypatch.setattr(H, "eastern_now", lambda: datetime(2026, 12, 8, 9, 0))
    sf = sessionmaker(engine)
    H.run_range(sf, D4, D4, log=lambda *_: None)
    with sf() as s:
        got = unusual(s, date_from="2026-11-01", date_to="2026-12-05", symbol="MOD")
        assert got["sessions"] == ["2026-12-04"] and got["rows"][0]["source"] == "eod_chain"
        hist = unusual(s, symbol="mod", stock_history=True)
    assert hist["sessions"] == 1 and hist["rows"][0]["date"] == "2026-12-04"
    assert hist["rows"][0]["modlike"] == 1 and hist["rows"][0]["top"].startswith("2027-03-19 190C 765 lots")


def test_adjusted_root_names_read_from_the_bank(engine):
    """2026-12-10 MOD / MOD1: the chain kept the MOD1 contract (OI 3) on the plain key; the bank has both roots."""
    with engine.begin() as c:
        c.execute(text("INSERT INTO oi_chain_eod VALUES ('MOD', '2026-12-04 00:00:00', 'convex_eod', '2027-02-19', "
                       "190.0, 'C', 0, 3, 0, 1, 1, 0.6, 1, 1)"))
        for root, oi in (("MOD", 502), ("MOD1", 3)):
            c.execute(text("INSERT INTO greeks_chain VALUES ('MOD', '2026-12-04 16:05:00', 'cvforge_bank', :r, "
                           "'2027-02-19', 190.0, 'C', :oi, 0, 1, 1, 1, 0.6, 1, 1)"), {"r": root, "oi": oi})
    sf = sessionmaker(engine)
    with sf() as s:
        assert H.adjusted_names(s, D4, ["MOD", "XYZ"]) == {"MOD"}
        lines = H.load_day(s, D4, ["MOD"], [])
        assert lines[("MOD", date(2027, 2, 19), 190.0, "C")]["oi"] == 502
        assert lines[("MOD1", date(2027, 2, 19), 190.0, "C")]["oi"] == 3
        assert lines[("MOD", date(2027, 3, 19), 190.0, "C")]["oi"] == 120     # the rest of MOD from the bank too
        # before the bank existed (no bank list) the chain is read as before
        assert H.load_day(s, D4, ["MOD"], None)[("MOD", date(2027, 2, 19), 190.0, "C")]["oi"] == 3


def test_redo_adjusted_rebuilds_only_the_hit_names(engine, monkeypatch):
    monkeypatch.setattr(H, "eastern_now", lambda: datetime(2026, 12, 8, 9, 0))
    sf = sessionmaker(engine)
    H.run_range(sf, D4, D4, log=lambda *_: None)
    with engine.begin() as c:
        c.execute(text("INSERT INTO greeks_chain VALUES ('MOD', '2026-12-04 16:05:00', 'cvforge_bank', 'MOD1', "
                       "'2027-02-19', 190.0, 'C', 3, 0, 1, 1, 1, 0.6, 1, 1)"))
        c.execute(text("UPDATE tas_unusual_contract SET oi_next = 6 WHERE symbol = 'MOD'"))
        c.execute(text("UPDATE greeks_chain SET volume = 765 WHERE symbol = 'MOD' AND root = 'MOD' AND strike = 190"))
        c.execute(text("INSERT INTO greeks_chain VALUES ('MOD', '2026-12-04 16:05:00', 'cvforge_bank', 'MOD', :e, "
                       "135.0, 'P', 300, 40, 1, 1.2, 1.1, 0.7, 400, 100)"), {"e": EXP})
    got, names = H.redo_adjusted(sf, D4, D4, log=lambda *_: None)
    assert names == {"MOD"} and D4 in got
    with sf() as s:
        rows = s.execute(select(TasUnusualContract).where(TasUnusualContract.symbol == "MOD")).scalars().all()
        assert rows and all(r.oi_next != 6 for r in rows)
