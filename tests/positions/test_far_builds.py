"""far_builds (2026-12-15): far-dated SPX builds flagged from the full chain - record + flag, never signed."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import trading_intel.memory.models_ledger_full  # noqa: F401
from trading_intel.memory.models import Base, OiChainEod
from trading_intel.memory.models_ledger_full import PosFullLedger
from trading_intel.positions import far_builds as FB

JUN, JAN = date(2027, 6, 17), date(2027, 1, 15)
D9, D10 = date(2026, 12, 9), date(2026, 12, 10)
SPOT = 7258.0


def _row(oi, vol=0.0, vb=0.0, vs=0.0):
    return {"oi": oi, "vol": vol, "vb": vb, "vs": vs}


def test_classify_flags_upside_put_block_and_pending():
    chain = {
        ("AM", JUN, 8475.0, "C"): _row(1375, 10036, 9, 10027),  # the 12/9 block, +9,005 OI
        ("AM", JUN, 6000.0, "P"): _row(100, 3000, 0, 3000),  # far put, +2,900
        ("PM", JAN, 7300.0, "C"): _row(0, 1500, 1500, 0),  # near-money block open
        ("PM", JAN, 8600.0, "C"): _row(5000, 500, 500, 0),  # small: not flagged
        ("PM", date(2026, 12, 18), 8000.0, "C"): _row(0, 9000, 9000, 0),  # under 30 days: out
    }
    nxt = {
        ("AM", JUN, 8475.0, "C"): _row(10380),
        ("AM", JUN, 6000.0, "P"): _row(3000),
        ("PM", JAN, 7300.0, "C"): _row(1400),
        ("PM", JAN, 8600.0, "C"): _row(5400),
        ("PM", date(2026, 12, 18), 8000.0, "C"): _row(9000),
    }
    tape = {("AM", JUN, 8475.0, "C"): {"lots": 8820.0, "buy": 0.0, "sell": 8820.0, "max": 1200.0}}
    out = FB.classify(D9, SPOT, chain, nxt, tape, {("AM", JUN, 8475.0, "C"): -10031.0})
    up = out["upside"][0]
    assert up["contract"] == "2027-06-17 8475C AM" and up["oi_added"] == 9005.0
    assert up["tape_seen_pct"] == 88 and up["biggest_print"] == 1200.0 and up["ledger_pos"] == -10031.0
    assert up["convex_buy_minus_sell"] == -10018.0
    assert [r["strike"] for r in out["far_put"]] == [6000.0]
    assert [r["strike"] for r in out["block_open"]] == [7300.0]
    assert out["pending"] == [] and out["financing"] == []
    # newest session: OI not known yet -> big far calls wait as pending
    pend = FB.classify(D9, SPOT, chain, None, tape, {})
    assert [r["strike"] for r in pend["pending"]] == [8475.0]
    assert pend["upside"] == [] and pend["pending"][0]["oi_added"] is None


def test_classify_drops_box_legs_and_missing_next_rows():
    chain = {
        ("AM", JAN, 8000.0, "C"): _row(0, 5000), ("AM", JAN, 8000.0, "P"): _row(0, 5000),
        ("AM", JAN, 9000.0, "C"): _row(0, 5000),  # missing from the next pull: unknown, skipped
    }
    nxt = {("AM", JAN, 8000.0, "C"): _row(4500), ("AM", JAN, 8000.0, "P"): _row(4000)}
    out = FB.classify(D9, SPOT, chain, nxt, {}, {})
    assert out["upside"] == [] and out["block_open"] == []
    assert {r["cp"] for r in out["financing"]} == {"C", "P"}


def test_pairs_and_card():
    a = {"expiry": "2027-02-26", "cp": "C", "strike": 8250.0, "oi_added": 4000.0}
    d = {"expiry": "2027-02-26", "cp": "C", "strike": 8350.0, "oi_added": 3500.0}
    b = {"expiry": "2027-02-26", "cp": "C", "strike": 8400.0, "oi_added": 3700.0}
    c = {"expiry": "2027-02-26", "cp": "C", "strike": 8600.0, "oi_added": 9000.0}
    assert FB.pairs([a, b, c, d]) == ["2027-02-26 8350/8400C ~3,500"]  # closest sizes first, each leg once
    assert FB.card({"found": False}) is None
    empty = {"found": True, "upside": [], "far_put": [], "block_open": [], "pending": []}
    assert FB.card(empty) is None


@pytest.fixture()
def s():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(
        eng, tables=[Base.metadata.tables[n] for n in ("oi_chain_eod", "pos_full_ledger")]
    )
    with Session(eng) as ses:
        yield ses


def _chain_row(d, src, exp, k, cp, oi, vol=0.0, vb=0.0, vs=0.0):
    return OiChainEod(symbol="SPX", ts=datetime(d.year, d.month, d.day), source=src, expiry=exp,
                      strike=k, cp=cp, dte=(exp - d).days, oi=oi, volume=vol, vol_buy=vb, vol_sell=vs)


def test_far_builds_from_db_and_label_check(s, monkeypatch):
    monkeypatch.setattr(FB, "_spot", lambda session, d: SPOT)
    s.add_all([
        _chain_row(D9, "cvx_full_set", JUN, 8475.0, "C", 1375, 10036, 9, 10027),
        _chain_row(D10, "cvx_full_set", JUN, 8475.0, "C", 10380, 27, 26, 1),
        _chain_row(D9, "cvx_full", JAN, 7000.0, "C", 100, 1), _chain_row(D10, "cvx_full", JAN, 7000.0, "C", 100),
        PosFullLedger(trade_date=D9, settle="AM", expiry=JUN, strike=8475.0, cp="C", dte=190,
                      net=-10018.0, oi_am=1375, pos=-10031.0, pos_cap=-10031.0),
    ])
    s.commit()
    out = FB.far_builds(s, D9)
    assert out["found"] and out["session"] == "2026-12-09" and out["oi_from"] == "2026-12-10"
    up = out["upside"][0]
    assert up["oi_added"] == 9005.0 and up["convex_buy_minus_sell"] == -10018.0
    assert up["ledger_pos"] == -10031.0 and up["tape_lots"] == 0.0
    assert out["unseen_on_tape"] == ["2027-06-17 8475C AM"]
    assert "8475C" in FB.card(out)
    # default = the newest session whose OI change is known (12/9 here), newest (12/10) checked for pending
    assert FB.far_builds(s)["session"] == "2026-12-09"
    lab = {r["contract"]: r for r in FB.label_check(s)}["2027-06-17 8475C"]
    assert lab["volsignals"] == 10000 and lab["ledger_pos"] == -10031 and lab["same_side"] is False
    assert FB.far_builds(s, date(2026, 12, 11))["found"] is False
