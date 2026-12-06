"""Unusual contracts - context (2026-12-05 evening): Flowseidon confluence checks + the MOD-like pattern score."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from tests.flow.test_unusual_contracts import D4, _load_script, _p, _tape, engine  # noqa: F401 - shared fixture
from trading_intel.flow import unusual_context as C
from trading_intel.flow import unusual_contracts as U
from trading_intel.memory.models import TasUnusualContract


def test_ma_context_uptrend_and_reclaim():
    closes = [100.0] * 60 + [100 + i for i in range(1, 21)]           # flat, then up 20 days
    highs, lows = [c + 1 for c in closes], [c - 1 for c in closes]
    out = C.ma_context(closes, highs, lows, 121.0, "C")
    assert out["trend"].startswith("above 8/21/50") and "50-day rising" in out["trend"]
    assert out["trend_ok"] is True and out["invalid_px"] == min(lows[-20:])
    assert out["ext_atr"] > 2                                           # stretched far above the 21-day
    assert C.ma_context(closes, highs, lows, 121.0, "P")["trend_ok"] is False
    dip = [100.0] * 60 + [99.0] * 3 + [101.0, 102.0]                    # under the 50-day 2 days ago, back above now
    assert "reclaimed 50-day" in C.ma_context(dip, [c + 1 for c in dip], [c - 1 for c in dip], 103.0, "C")["trend"]


def test_levels_pick_the_biggest_strikes_near_price():
    rows = [(100.0, 10.0, 5.0), (110.0, -40.0, 1.0), (110.0, 5.0, 1.0), (120.0, 1.0, 90.0), (300.0, 999.0, 999.0)]
    assert C.levels(rows, 105.0) == (110.0, 120.0)                    # 300 is outside +-40%
    assert C.levels([], 105.0) == (None, None)


def test_next_earnings_known_or_estimated():
    assert C.next_earnings([date(2026, 11, 3), date(2027, 2, 2)], D4) == (date(2027, 2, 2), False, date(2026, 11, 3))
    assert C.next_earnings([date(2026, 11, 3)], D4) == (date(2027, 2, 2), True, date(2026, 11, 3))
    assert C.next_earnings([], D4) == (None, True, None)


def _mod_row(**kw):
    r = {"otm_pct": 33.2, "buy_lots": 700, "sell_lots": 40, "lots": 765, "spread_lots": 0,
         "next_earn": date(2027, 2, 2), "last_earn": date(2026, 11, 3), "day_move": -3.6, "peak_min_prints": 17,
         "accum_days": 1, "dte": 105, "pct_name": 12.3, "prem_x_name": 0.2, "cp": "C"}
    r.update(kw)
    return r


def test_informed_score_mod_and_what_breaks_it():
    assert C.informed(_mod_row(), D4) == (8, ["otm", "bought", "single", "no_earn", "calm", "worked", "horizon", "big"])
    assert C.informed(_mod_row(next_earn=date(2026, 12, 15)), D4)[0] == 7           # earnings bet explains it
    assert "single" not in C.informed(_mod_row(spread_lots=600), D4)[1]            # a structure, not a bet
    assert "calm" not in C.informed(_mod_row(day_move=12.0), D4)[1]                # the news is already out
    assert C.informed(_mod_row(otm_pct=-5, buy_lots=10, sell_lots=700), D4)[0] == 6


def test_confluence_counts_the_checks():
    r = {"cp": "C", "trend_ok": True, "spot": 143.0, "strike": 190.0, "gamma_level": 160.0, "vanna_level": None,
         "ext_atr": 0.5}
    assert C.confluence(r, "green") == 5 and C.confluence(r, "red") == 4
    assert C.confluence({**r, "ext_atr": 3.1, "gamma_level": 120.0}, "red") == 2


def test_feed_fills_context_and_moves_for_mod(engine, tmp_path, monkeypatch):  # noqa: F811
    sf = sessionmaker(engine)
    with sf() as s:
        U.capture(s, _tape([_p(f"15:55:{x:02d}", 41) for x in range(0, 51, 3)]), trade_date=D4)   # 17 clips
    feed = _load_script("unusual_feed")
    monkeypatch.setattr(feed, "DIR", tmp_path / "unusual")
    feed._CACHE.clear()
    obj = feed.run(sf, D4)
    (row,) = obj["rows"]
    assert row["inf"] == 8 and row["build"] is True and row["acc"] == 1                 # Thursday 154 vs 34 OI
    assert row["trend_ok"] is True and row["mkt"] == "red" and row["conf"] == 4   # flow, trend, vanna level at 190, not stretched; market red
    assert row["vl"] == 190.0 and row["earn"] == "2027-02-02" and row["earn_est"] is True
    assert obj["modlike"] == 1
    with sf() as s:
        assert C.fill_moves(s, D4) == 1
        r = s.execute(select(TasUnusualContract)).scalars().one()
    assert r.close_day == pytest.approx(142.59) and r.move_1d == pytest.approx((235 / 142.59 - 1) * 100, abs=0.01)
    assert r.move_5d is None                                                             # not 5 closes yet
    assert isinstance(r.ctx_at, datetime)
