"""Positioning board (2026-11-30, build-queue 0t) - ladder in shares per $1, OI added overnight, % of ADV, gate."""
from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.compass import posboard as PB
from trading_intel.memory.models import Base, GreeksChain, GreeksSnapshot

DAY = date(2026, 11, 25)          # a Wednesday: this week = expiries through Fri 11/27


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'p.db'}")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[t] for t in ("greeks_chain", "greeks_snapshots")])
    with Session(eng) as s:
        yield s


def _add(s, d, hh, rows, spot=100.0):
    ts = datetime.combine(d, time(hh, 5))
    s.add(GreeksSnapshot(symbol="AAA", ts=ts, spot=spot, source=PB.BANK))   # the run row chain_bank writes too
    for exp, k, cp, oi, gx, iv in rows:
        s.add(GreeksChain(symbol="AAA", ts=ts, expiry=exp, strike=k, cp=cp, oi=oi, gxoi=gx, iv=iv, spot=spot,
                          source=PB.BANK))


def test_board_ladder_oi_added_adv_and_gate(db):
    fri, dec = date(2026, 11, 27), date(2026, 12, 18)
    prev = DAY - timedelta(days=1)
    _add(db, prev, 15, [(fri, 105, "C", 400, 0, 0.3), (fri, 95, "P", 900, 0, 0.35)])
    _add(db, DAY, 10, [(fri, 105, "C", 999, 1, 0.3)])                 # an earlier run of the day: ignored
    _add(db, DAY, 15, [(fri, 105, "C", 1000, 30, 0.3), (fri, 95, "P", 1000, 20, 0.35),
                       (dec, 110, "C", 500, 10, 0.28), (dec, 90, "P", 800, 25, 0.38), (dec, 200, "C", 9, 9, 0.5)])
    db.commit()
    now, prev_df = PB.load_today(db, DAY)
    assert set(now["oi"]) == {1000, 500, 800, 9} and len(prev_df) == 2
    b = PB.board(now, prev_df, DAY, 100.0, adv=1_000_000)
    wk, al = b["week"], b["all"]
    assert [r["k"] for r in wk["rows"]] == [105.0, 95.0] and b["week_exp"] == ["2026-11-27", "2026-11-27"]
    assert wk["rows"][0] == {"k": 105.0, "n": 3000, "ac": 600} and wk["rows"][1] == {"k": 95.0, "n": -2000, "ap": 100}
    assert 200.0 not in [r["k"] for r in al["rows"]]                  # outside +-15% of spot
    assert al["net"] == 3000 + 1000 - 2000 - 2500 and al["gross"] == 3000 + 2000 + 1000 + 2500
    assert al["net_gross"] == pytest.approx(500 / 8500, abs=1e-3)
    assert al["pos"] == {"k": 105.0, "v": 3000, "pct_adv": 0.3} and al["neg"]["k"] == 90.0
    assert al["call_oi"] == {"k": 105.0, "v": 1000} and al["put_oi"] == {"k": 95.0, "v": 1000}
    assert al["flow"]["call_added"] == 600 + 500 and al["flow"]["put_added"] == 100 + 800


def test_history_heatmaps(db):
    days = [DAY - timedelta(days=k) for k in (7, 6, 5, 2, 1, 0)]
    for i, d in enumerate(days):
        exp = d + timedelta(days=30)
        rows = [(exp, k, "P" if k < 100 else "C", 100, 10 + i, 0.30 + (100 - k) * 0.004) for k in range(84, 117, 2)]
        _add(db, d, 15, rows)
    db.commit()
    h = PB.history(db, "AAA", DAY, 100.0)
    assert len(h["days"]) == 6 and len(h["g"]) == 6 and len(h["g"][0]) == PB.HM_LEVELS
    assert h["iv"][-1][PB.IV_POINTS.index(0.0)] == pytest.approx(30.0, abs=0.5)
    assert h["iv"][-1][0] > h["iv"][-1][-1]                           # put side richer
    assert sum(h["g"][-1]) != 0


def test_adv_and_z():
    bars = pd.DataFrame({"date": [DAY - timedelta(days=i) for i in range(30)], "volume": [2e6] * 30})
    assert PB.adv20(bars, DAY) == 2e6 and PB.adv20(None, DAY) is None
    assert PB.zscore([1.0] * 5, 2.0) is None and PB.zscore([0.0, 2.0] * 6, 3.0) == 2.0


def test_market_block_carries_exchange_breadth():
    from trading_intel.scheduler.jobs.compass import _market_block

    rows = [{"symbol": "SPX", "close": 6800.0, "gex": 1.5, "gex_flip": 6700.0, "grp": "index"},
            {"symbol": "AAA", "grp": "stock", "ret1": 0.01}, {"symbol": "BBB", "grp": "stock", "ret1": -0.02}]
    m = _market_block(rows, {"date": "2026-11-30", "up": 1800, "down": 1200})
    assert m["up"] == 1 and m["down"] == 1 and m["exch"]["up"] == 1800
    assert _market_block(rows)["exch"] is None


def test_names_dict_survives_numpy_scalars_20261130():
    # 11/30 compass failed twice: a numpy float in a row hit `x in (None, [], "")` -> "truth value of an empty array"
    import numpy as np

    from trading_intel.scheduler.jobs.compass import _blank, _plain

    assert _plain(np.float64(1.5)) == 1.5 and type(_plain(np.float64(1.5))) is float
    assert type(_plain(np.int64(3))) is int and _plain("x") == "x"
    assert _blank(None) and _blank([]) and _blank("") and not _blank(0.0) and not _blank(_plain(np.float64(0)))
