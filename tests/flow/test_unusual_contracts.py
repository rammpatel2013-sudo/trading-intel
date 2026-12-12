"""Unusual contracts (2026-12-05, MOD case): every single-stock print counted per contract, rule v1, live + history."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from trading_intel.flow import unusual_contracts as U
from trading_intel.memory.models import TasUnusualContract

D3, D4 = date(2026, 12, 3), date(2026, 12, 4)
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def engine():
    U.reset_state()
    U.set_od_client(None)                                 # bank OI only unless a test injects a fake
    eng = create_engine("sqlite://", future=True)
    TasUnusualContract.__table__.create(eng)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE compass_daily (symbol TEXT, date DATE, opt_vol20 FLOAT, prem_usd FLOAT)"))
        c.execute(text("CREATE TABLE greeks_chain (symbol TEXT, ts TIMESTAMP, source TEXT, root TEXT, expiry DATE, "
                       "strike FLOAT, cp TEXT, oi INTEGER, volume INTEGER, gxoi FLOAT, vxoi FLOAT)"))
        c.execute(text("CREATE TABLE equity_bars (symbol TEXT, date DATE, open FLOAT, high FLOAT, low FLOAT, "
                       "close FLOAT, volume INTEGER)"))
        c.execute(text("CREATE TABLE earnings_events (symbol TEXT, date DATE, time TEXT)"))
        c.execute(text("CREATE TABLE equity_gate_daily (date DATE, color TEXT, score INTEGER)"))
        c.execute(text("INSERT INTO earnings_events VALUES ('MOD', '2026-11-03', 'AMC')"))
        c.execute(text("INSERT INTO equity_gate_daily VALUES ('2026-12-03', 'red', -2)"))
        for i, d in enumerate(pd.bdate_range(end="2026-12-03", periods=80)):     # an uptrend into 148
            px = 110 + 0.48 * i
            c.execute(text("INSERT INTO equity_bars VALUES ('MOD', :d, :o, :h, :l, :c, 1000000)"),
                      {"d": d.date().isoformat(), "o": px, "h": px + 2, "l": px - 2, "c": px})
        c.execute(text("INSERT INTO equity_bars VALUES ('MOD', '2026-12-04', 147, 149, 140, 142.59, 1)"))
        c.execute(text("INSERT INTO equity_bars VALUES ('MOD', '2026-12-07', 140, 240, 140, 235.0, 1)"))
        for d, v in (("2026-12-02", 7855.0), ("2026-12-03", 6236.75)):
            c.execute(text("INSERT INTO compass_daily VALUES ('MOD', :d, :v, 2700000.0)"), {"d": d, "v": v})
        # chain-bank closes: 12/03 16:05 OI 34 (before Thursday's buy), 12/04 OI 120, 12/07 OI 640 (after Friday)
        for ts, oi in (("2026-12-02 16:05:00", 0), ("2026-12-03 16:05:00", 34), ("2026-12-04 16:05:00", 120),
                       ("2026-12-07 16:05:00", 640)):
            for root in ("MOD", "MOD1"):
                vol = {"2026-12-03 16:05:00": 154}.get(ts, 0) if root == "MOD" else 0
                c.execute(text("INSERT INTO greeks_chain VALUES ('MOD', :ts, 'cvforge_bank', :r, '2027-03-19', 190.0, "
                               "'C', :oi, :v, 50.0, 900.0)"), {"ts": ts, "r": root, "oi": oi if root == "MOD" else 6,
                                                               "v": vol})
            c.execute(text("INSERT INTO greeks_chain VALUES ('MOD', :ts, 'cvforge_bank', 'MOD', '2027-03-19', 135.0, "
                           "'P', 300, 0, 400.0, 100.0)"), {"ts": ts})
    yield eng
    U.reset_state()
    U.set_od_client(None)


class FakeOD:
    """optionsdata.ai chain rows for one contract: OCC start-of-day OI."""

    def __init__(self, oi: dict):
        self.oi, self.calls = oi, 0

    def chain(self, symbol, expiration, strike_min=None, strike_max=None):
        self.calls += 1
        out = []
        for i, ((root, k, cp), (oi, d)) in enumerate(self.oi.items(), 1):
            if k == strike_min:
                out.append({"record": "contract", "iid": str(i), "strike": f"{k:.3f}", "right": "call" if cp == "C"
                            else "put", "root": root})
                out.append({"record": "oi", "iid": str(i), "open_interest": str(oi), "oi_date": d})
        return out


def _tape(rows) -> pd.DataFrame:
    cols = ["time", "symbol", "root", "expiry", "strike", "cp", "price", "size", "side", "delta", "spot"]
    return pd.DataFrame(rows, columns=cols)


def _p(t, size, side="buy", price=7.4, sym=".MOD270319C190", root="MOD", strike=190, cp="C", spot=143.0):
    return [f"2026-12-04T{t}", sym, root, "2027-03-19", strike, cp, price, size, side, 0.28, spot]


def test_rule_judges_the_name_against_itself():
    assert U.rule(765, 120, 6236.75)[0]                    # MOD Friday: 6.4x OI, 12% of the normal day
    flag, x, share = U.rule(154, 34, 7855.0)               # MOD Thursday: 4.5x OI but only 2% of the normal day
    assert not flag and x == pytest.approx(4.53, abs=0.01) and share == pytest.approx(0.0196, abs=1e-3)
    assert not U.rule(765, 300, 6236.75)[0]                # big, but under 3x OI
    assert not U.rule(99, 0, 500.0)[0]                     # under 100 lots
    assert not U.rule(300, 10, 1_000_000.0)[0]             # SPY-sized name: 300 lots is nothing
    assert U.rule(300, 0, None)[0] and not U.rule(299, 0, None)[0]   # no normal day on file -> 300 lots
    assert not U.rule(500, None, 1000.0)[0]                # no open interest known -> never flagged


def test_underlying_maps_adjusted_roots():
    assert U.underlying("MOD1") == "MOD" and U.underlying("NVDA") == "NVDA"
    assert U.underlying("BRKB1", {"BRKB": 1.0}) == "BRKB"


def test_print_seen_in_many_polls_is_counted_once(engine):
    """2026-12-11: a print that stays in the pulled window for many polls (quiet hours) is counted once."""
    sf = sessionmaker(engine)
    p = [_p("10:00:00", 150, price=6.66)]
    with sf() as s:
        for _ in range(8):
            U.capture(s, _tape(p), trade_date=D4)
    (st,) = U._STATE.values()
    assert sum(a.lots for a in st.aggs.values()) == 150


def test_small_clips_add_up_and_flag_the_contract(engine):
    """The real MOD case: 538 lots in sub-$25k clips inside one minute - the old tape never stored one of them."""
    sf = sessionmaker(engine)
    early = [_p(f"1{h}:0{m}:00", 9, price=6.66) for h in range(0, 4) for m in range(0, 5)]   # 180 lots all day
    clips = [_p(f"15:55:{s:02d}", 32) for s in range(0, 51, 3)]                                  # 17 x 32 = 544 lots
    with sf() as s:
        assert U.capture(s, _tape(early), trade_date=D4) == 0          # 180 lots = 2.9% of MOD's day: not yet
        assert U.capture(s, _tape(early[-5:] + clips), trade_date=D4) == 1   # overlap with the last poll is skipped
        (r,) = s.execute(select(TasUnusualContract)).scalars().all()
    assert r.lots == 180 + 544 and r.buy_lots == r.lots and r.symbol == "MOD" and r.root == "MOD"
    assert r.oi_prev == 34 and r.x_oi == pytest.approx(724 / 34, abs=0.01)    # bank OI (a day older)
    assert r.pct_name == pytest.approx(724 / 6236.75 * 100, abs=0.01)
    assert r.flagged_ts == datetime(2026, 12, 4, 15, 55, 48) and r.dte == 105
    assert r.otm_pct == pytest.approx((190 / 143 - 1) * 100, abs=0.01)
    assert (r.peak_min_lots, r.peak_min_prints, r.peak_min_ts) == (544, 17, datetime(2026, 12, 4, 15, 55))


def test_live_open_interest_from_optionsdata(engine):
    """The live chain carries today's start-of-day OI (120 on 12/04), the bank only Thursday's start (34)."""
    sf = sessionmaker(engine)
    od = FakeOD({("MOD", 190.0, "C"): (120, "2026-12-04")})
    U.set_od_client(od)
    with sf() as s:
        U.capture(s, _tape([_p("15:55:00", 300)]), trade_date=D4)          # 300 = 2.5x of 120: no flag
        assert not s.execute(select(TasUnusualContract)).scalars().all()
        U.capture(s, _tape([_p("15:55:00", 300), _p("15:55:40", 465)]), trade_date=D4)
        (r,) = s.execute(select(TasUnusualContract)).scalars().all()
    assert (r.lots, r.oi_prev) == (765, 120) and r.x_oi == pytest.approx(6.38, abs=0.01)
    assert od.calls == 1                                   # the contract's OI is asked once a day


def test_adjusted_root_keeps_its_own_open_interest(engine):
    sf = sessionmaker(engine)
    with sf() as s:
        U.capture(s, _tape([_p("15:55:00", 400, sym=".MOD1270319C190", root="MOD1")]), trade_date=D4)
        (r,) = s.execute(select(TasUnusualContract)).scalars().all()
    assert (r.root, r.symbol, r.oi_prev) == ("MOD1", "MOD", 6)


def test_index_roots_are_left_out(engine):
    sf = sessionmaker(engine)
    with sf() as s:
        df = _tape([_p("15:55:00", 5000, sym=".SPXW261204C7000", root="SPXW", strike=7000)])
        assert U.capture(s, df, trade_date=D4) == 0
    assert not U._STATE[D4].aggs


def test_flagged_rows_keep_growing_and_survive_a_restart(engine):
    sf = sessionmaker(engine)
    with sf() as s:
        U.capture(s, _tape([_p("15:55:00", 500)]), trade_date=D4)
        U.capture(s, _tape([_p("15:55:00", 500), _p("15:56:00", 40, side="sell", price=7.2)]), trade_date=D4)
        U.reset_state()                                                     # daemon restart: memory gone
        U.capture(s, _tape([_p("15:55:00", 500), _p("15:56:00", 40, side="sell", price=7.2),
                            _p("15:56:20", 4, side="sell", price=7.2)]), trade_date=D4)
        (r,) = s.execute(select(TasUnusualContract)).scalars().all()
    assert (r.lots, r.buy_lots, r.sell_lots, r.n_prints) == (544, 500, 44, 3)
    assert r.flagged_ts == datetime(2026, 12, 4, 15, 55)


def test_build_tag_and_next_day_open_interest(engine):
    sf = sessionmaker(engine)
    with sf() as s:
        U.capture(s, _tape([["2026-12-03T11:05:06", ".MOD270319C190", "MOD", "2027-03-19", 190, "C", 8.8, 400,
                             "buy", 0.3, 150.5]]), trade_date=D3)
    U.reset_state()
    with sf() as s:
        U.capture(s, _tape([_p("15:55:00", 700)]), trade_date=D4)
        rows = {r.trade_date: r for r in s.execute(select(TasUnusualContract)).scalars()}
        assert (rows[D3].oi_prev, rows[D4].oi_prev) == (0, 34) and not rows[D3].build and rows[D4].build
        assert U.fill_next_oi(s, D3) == 1 and U.fill_next_oi(s, D4) == 1
        s.expire_all()
        rows = {r.trade_date: r for r in s.execute(select(TasUnusualContract)).scalars()}
    assert (rows[D3].oi_next, rows[D3].oi_read) == (120, "mixed")     # +120 on 400 lots: less than half opened
    assert (rows[D4].oi_next, rows[D4].oi_read) == (640, "opened")    # +606 on 700 lots


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_feed_writes_day_files_and_index(engine, tmp_path, monkeypatch):
    sf = sessionmaker(engine)
    with sf() as s:
        U.capture(s, _tape([["2026-12-03T11:05:06", ".MOD270319C190", "MOD", "2027-03-19", 190, "C", 8.8, 400,
                             "buy", 0.3, 150.5]]), trade_date=D3)
    U.reset_state()
    with sf() as s:
        U.capture(s, _tape([_p("15:55:00", 700), _p("15:55:30", 100, side="sell")]), trade_date=D4)
    feed = _load_script("unusual_feed")
    monkeypatch.setattr(feed, "DIR", tmp_path / "unusual")
    obj = feed.run(sf, D4)
    assert obj["n"] == 1 and obj["builds"] == 1 and obj["rule"]["x_oi"] == 3.0
    (row,) = obj["rows"]
    assert (row["s"], row["lots"], row["buy_pct"], row["tf"], row["build"]) == ("MOD", 800, 88, "15:55", True)
    assert (row["pk"], row["pkn"], row["pkt"], row["pk_pct"]) == (800, 2, "15:55", 100)
    assert (tmp_path / "unusual.html").read_bytes() == (ROOT / "scripts" / "cvxmap" / "unusual_page.html").read_bytes()
    old = json.loads((tmp_path / "unusual" / "20261203.json").read_text(encoding="utf-8"))
    assert old["rows"][0]["oi_read"] == "mixed" and old["rows"][0]["oi_next"] == 120
    idx = json.loads((tmp_path / "unusual" / "index.json").read_text(encoding="utf-8"))
    assert [d["day"] for d in idx["days"]] == ["2026-12-04", "2026-12-03"]


def test_mcp_history_filters(engine):
    from trading_intel.mcp.unusual_tools import unusual

    sf = sessionmaker(engine)
    with sf() as s:
        U.capture(s, _tape([_p("15:55:00", 700), _p("15:55:01", 400, sym=".MOD270319P135", strike=135, cp="P")]),
                  trade_date=D4)
    with sf() as s:
        res = unusual(s)                                  # newest session
        assert res["sessions"] == ["2026-12-04"] and res["count"] == 1   # the 135 put: 400 vs OI 300 = 1.3x, no flag
        assert unusual(s, cp="P")["count"] == 0 and unusual(s, min_x_oi=25)["count"] == 0
        assert unusual(s, symbol="mod", min_pct_name=10)["rows"][0]["lots"] == 700
        assert unusual(s, day="2026-12-01")["found"] is False
        assert unusual(s, min_dte=106)["count"] == 0 and unusual(s, min_dte=105, min_otm_pct=30)["count"] == 1
        assert unusual(s, min_peak_pct=100)["count"] == 1      # all 700 lots in the 15:55 minute


def test_capture_job_hook_is_isolated(engine, monkeypatch):
    """A failing scan must never stop the raw tape capture."""
    from trading_intel.scheduler.jobs import tas_capture_job

    src = (ROOT / "trading_intel" / "scheduler" / "jobs" / "tas_capture_job.py").read_text(encoding="utf-8")
    assert "unusual_contracts.capture(session, df, trade_date=session_day)" in src
    assert 'bound.warning("tas_capture.unusual_failed"' in src
    assert tas_capture_job is not None


def test_vendor_frame_shape_and_speed(engine):
    """The Convex client's frame: expiration / opt_kind / aggressor_side, Eastern-aware times; 40,000 prints a poll."""
    import time as _time

    from trading_intel.clients.convex import parse_occ_symbol

    syms = [".MOD270319C190"] * 600 + [f".NVDA26121{i % 9}C{150 + i % 40}" for i in range(39_400)]
    t = pd.date_range("2026-12-04 15:50", periods=len(syms), freq="10ms", tz="America/New_York")
    df = pd.DataFrame({"time": t, "symbol": syms, "price": 7.4, "size": [1] * len(syms), "aggressor_side": "buy",
                       "spot": 143.0})
    parsed = df["symbol"].map(parse_occ_symbol)
    df["root"], df["expiration"] = parsed.map(lambda x: x[0]), parsed.map(lambda x: x[1])
    df["strike"], df["opt_kind"] = parsed.map(lambda x: x[2]), parsed.map(lambda x: x[3])
    sf = sessionmaker(engine)
    with sf() as s:
        t0 = _time.perf_counter()
        U.capture(s, df, trade_date=D4)
        took = _time.perf_counter() - t0
        (r,) = s.execute(select(TasUnusualContract)).scalars().all()
    assert (r.lots, r.buy_lots, r.first_ts) == (600, 600, datetime(2026, 12, 4, 15, 50))
    assert took < 5.0, took
