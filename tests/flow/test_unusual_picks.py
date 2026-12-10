"""Unusual contracts - PICKS v2 (2026-12-10): the short list on top of the MOD-like score."""
from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from trading_intel.flow import unusual_context as C
from trading_intel.memory.models import TasUnusualContract

ROOT = Path(__file__).resolve().parents[2]
D4, D8 = date(2026, 12, 4), date(2026, 12, 8)


def _mod_eod(**kw) -> dict:
    """The real MOD 190C history row of Fri 12/04 (sides barely seen: 39 sold of 765)."""
    r = {"trade_date": D4, "source": "eod_chain", "symbol": "MOD", "root": "MOD", "expiry": date(2027, 3, 19),
         "strike": 190.0, "cp": "C", "lots": 765, "buy_lots": 0, "sell_lots": 39, "premium_usd": 585225.0,
         "x_oi": 6.38, "pct_name": 9.74, "prem_x_name": 0.225, "otm_pct": 33.25, "dte": 105,
         "informed": 5, "informed_tags": "otm,no_earn,calm,horizon,big"}
    r.update(kw)
    return r


def _live(**kw) -> dict:
    r = _mod_eod(trade_date=D8, source="convex_tape", symbol="CAT", root="CAT", buy_lots=700, sell_lots=60,
                 informed=7, informed_tags="otm,bought,single,no_earn,worked,horizon,big")
    r.update(kw)
    return r


def test_mod_friday_is_a_pick_without_its_side():
    assert C.pick_ok(_mod_eod())                                # EOD history skips the bought test


@pytest.mark.parametrize("change", [
    {"x_oi": 4.9}, {"otm_pct": 14.0}, {"otm_pct": None}, {"dte": 29}, {"dte": 151}, {"premium_usd": 249_000.0},
    {"prem_x_name": 0.1, "pct_name": 7.9}, {"informed_tags": "otm,calm,horizon,big"},
])
def test_each_gate_can_drop_it(change):
    assert not C.pick_ok(_mod_eod(**change))


def test_big_by_contracts_alone_is_enough():
    assert C.pick_ok(_mod_eod(prem_x_name=None, pct_name=8.0))


def test_live_rows_must_be_mostly_bought_with_sides_seen():
    assert C.pick_ok(_live())
    assert not C.pick_ok(_live(buy_lots=300, sell_lots=460))      # mostly sold
    assert not C.pick_ok(_live(buy_lots=300, sell_lots=0))        # under half the lots have a side
    assert not C.pick_ok(_live(buy_lots=0, sell_lots=0))


def test_one_pick_per_stock_per_day_the_biggest_premium():
    rows = [_live(strike=740.0, premium_usd=833_000.0), _live(strike=760.0, premium_usd=400_000.0),
            _live(strike=780.0, premium_usd=900_000.0, x_oi=2.0), _mod_eod()]
    assert C.mark_picks(rows) == 2
    assert [r["pick"] for r in rows] == [True, False, False, True]


@pytest.fixture
def sf():
    eng = create_engine("sqlite://", future=True)
    TasUnusualContract.__table__.create(eng)
    return sessionmaker(eng)


def _insert(sf, rows: list[dict]) -> None:
    with sf() as s:
        for r in rows:
            s.add(TasUnusualContract(**r))
        s.commit()


def test_sql_predicate_matches_python(sf):
    rows = [_mod_eod(), _mod_eod(strike=200.0, dte=29), _live(), _live(strike=760.0, buy_lots=100, sell_lots=600),
            _live(strike=780.0, informed_tags=None), _live(strike=800.0, prem_x_name=None, pct_name=8.5),
            _live(strike=820.0, otm_pct=None)]
    _insert(sf, rows)
    with sf() as s:
        got = s.execute(text(f"SELECT strike, CASE WHEN {C.pick_sql()} THEN 1 ELSE 0 END FROM tas_unusual_contract "
                             "ORDER BY trade_date, strike")).all()
    want = sorted(((r["trade_date"], r["strike"]), int(C.pick_ok(r))) for r in rows)
    assert [int(p) for _, p in got] == [p for _, p in want]


def test_feed_marks_picks_in_day_index_and_stocks(sf, tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("unusual_feed", ROOT / "scripts" / "unusual_feed.py")
    F = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(F)
    monkeypatch.setattr(F, "DIR", tmp_path / "unusual")
    _insert(sf, [_mod_eod(), _mod_eod(strike=200.0, premium_usd=100_000.0), _live()])
    for d in (D4, D8):
        F.write_day(sf, d)
    F.write_index(sf)
    F.write_stocks(sf)
    day = json.loads((tmp_path / "unusual" / "20261204.json").read_text(encoding="utf-8"))
    assert day["picks"] == 1 and [r.get("pick", False) for r in sorted(day["rows"], key=lambda r: r["k"])] == [True, False]
    idx = json.loads((tmp_path / "unusual" / "index.json").read_text(encoding="utf-8"))
    assert {x["day"]: x["picks"] for x in idx["days"]} == {"2026-12-08": 1, "2026-12-04": 1}
    st = json.loads((tmp_path / "unusual" / "stocks.json").read_text(encoding="utf-8"))
    assert st["MOD"][0][0] == "2026-12-04" and st["MOD"][0][5] == 1 and st["CAT"][0][5] == 1


def test_mcp_picks_only(sf):
    from trading_intel.mcp.unusual_tools import unusual

    _insert(sf, [_live(), _live(strike=760.0, buy_lots=100, sell_lots=600)])
    with sf() as s:
        got = unusual(s, day="2026-12-08", picks_only=True)
        assert got["count"] == 1 and got["rows"][0]["strike"] == 190.0 and got["rows"][0]["pick"] is True
        allr = unusual(s, day="2026-12-08")
        assert allr["count"] == 2 and allr["rows"][0]["pick"] is True       # picks sort first
        hist = unusual(s, symbol="CAT", stock_history=True)
    assert hist["rows"][0]["pick"] is True
