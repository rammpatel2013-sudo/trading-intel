"""Gap intel (2026-11-28, build-queue 0o): ATR, wall words, row flags, universe, DB read + job with a fake client."""

from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market import gaps as G
from trading_intel.memory.models import EarningsEvent, TasDailyFlow
from trading_intel.memory.models_equity import EquityBar
from trading_intel.memory.models_flow import Bars1m

DAY = date(2026, 11, 27)        # Friday after Thanksgiving; prior session = Wed 11/25
PREV = date(2026, 11, 25)


def test_atr_and_wall_words():
    assert G.atr([11] * 15, [9] * 15, [10] * 15) == 2.0
    assert G.atr([1], [1], [1]) is None
    assert G.wall_read(105, 100, 104, 95).startswith("gapped through call wall 104")
    assert "above" in G.wall_read(102, 100, 104, 95)
    assert G.wall_read(94, 100, 104, 95).startswith("gapped through put wall 95")
    assert G.wall_read(99, 100, None, None) is None


def test_row_flags():
    r = G.row("AAA", 100, 104, 50_000, 2.0, 1_000_000, {"net": 3e6, "call_share": 70}, (110, 90), "before open",
              ["Photonics"])
    assert r["gap_pct"] == 4.0 and r["gap_atr"] == 2.0 and r["big"] and r["tape_agrees"] is True
    assert r["pm_vol_pct_adv"] == 5.0 and r["wall"].startswith("call wall 110")
    r2 = G.row("BBB", 100, 99.5, 0, 2.0, None, {"net": 3e6}, (None, None), None, [])
    assert not r2["big"] and r2["tape_agrees"] is False


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    for t in (EquityBar, Bars1m, TasDailyFlow, EarningsEvent):
        t.__table__.create(eng)
    with Session(eng) as s:
        yield s


def _seed(s: Session):
    for sym in ("AAOI", "ZZZ"):
        for i in range(30):
            d = PREV - timedelta(days=29 - i)
            s.add(EquityBar(symbol=sym, date=d, high=101, low=99, close=100, volume=1_000_000))
    s.add(TasDailyFlow(trade_date=PREV, root="ZZZ", total_notional=9e8, net_dollar_delta=-2e6,
                       call_notional=1e8))
    s.add(EarningsEvent(symbol="ZZZ", date=PREV, time="AMC"))
    s.commit()


def test_universe_has_earnings_first_then_themes_then_tape(session):
    _seed(session)
    u = G.universe(session, DAY)
    assert u[0] == "ZZZ" and "AAOI" in u and "SPY" not in u and len(u) <= G.GAP_MAX


def test_job_pulls_and_page(session, tmp_path):
    from trading_intel.scheduler.jobs import gap_intel as J

    _seed(session)
    J.PAUSE_S = 0

    class Client:
        def aggs(self, sym, **kw):
            if sym not in ("AAOI", "ZZZ"):
                return pd.DataFrame(columns=["t"])
            px = 104.0 if sym == "AAOI" else 96.0
            rows = []
            for ts in (datetime(2026, 11, 25, 18, 0), datetime(2026, 11, 27, 8, 0), datetime(2026, 11, 27, 9, 15)):
                ms = int(pd.Timestamp(ts, tz="America/New_York").timestamp() * 1000)
                rows.append({"t": ms, "o": px, "h": px, "l": px, "c": px, "v": 1000})
            return pd.DataFrame(rows)

    out = J.run(session, client=Client(), day=DAY, force=True, out_dir=tmp_path, cap=20)
    assert out["bars_stored"] == 6 and out["up"] == 1 and out["down"] == 1
    res = G.gaps(session, DAY, ["AAOI", "ZZZ"])
    up, dn = res["up"][0], res["down"][0]
    assert up["symbol"] == "AAOI" and up["gap_atr"] == 2.0 and "Photonics" in up["themes"]
    assert dn["symbol"] == "ZZZ" and dn["earnings"].startswith("after close") and dn["tape_agrees"] is True
    page = (tmp_path / "gaps.html").read_text(encoding="utf-8")
    assert "AAOI" in page and "big for this name" in page and "earnings" in page
