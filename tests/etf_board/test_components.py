"""Component breadth under the ETF board (2026-11-23): etf_board/components.py + holdings collect + build wiring."""

from datetime import date, timedelta

import numpy as np
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.etf_board import components as comp
from trading_intel.etf_board import under
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar, EquityFundamental, EquityMember
from trading_intel.memory.models_etf import EtfHolding
from trading_intel.memory.models_flow import Bars1m, FlowUndDaily
from trading_intel.scheduler.jobs import etf_board as J


def _days(n, end=date(2026, 11, 20)):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def test_breakout_working_and_failed():
    base = np.full(80, 100.0)
    ok = base.copy()
    ok[70:] = 106.0                                  # broke out 10 sessions ago and stayed up
    bad = base.copy()
    bad[70:75] = 106.0
    bad[75:] = 97.0                                  # broke out, then fell back under the old high
    assert comp.breakout(ok) == (100.0, True)
    assert comp.breakout(bad) == (100.0, False)
    assert comp.breakout(base) is None               # no new high
    late = base.copy()
    late[-2:] = 110.0                                # too fresh (< 5 sessions) to judge
    assert comp.breakout(late) is None


def test_breadth_slope_turning_and_leg():
    dates = _days(200)
    n = len(dates)
    t = np.arange(n)
    up = 100 + 0.2 * t                                         # steady riser: 50-day average rising
    down = 150 - 0.2 * t
    turn = np.where(t < n - 15, 150 - 0.3 * t, 150 - 0.3 * (n - 15) + 1.5 * (t - (n - 15)))  # turned up 15 days ago
    closes = {"UP": dict(zip(dates, up)), "DN": dict(zip(dates, down)), "TU": dict(zip(dates, turn))}
    b = comp.breadth(dates, {"UP": 30.0, "DN": 30.0, "TU": 40.0, "MISSING": 10.0}, closes)
    assert b["cover"] == round(100 / 110, 3) and b["n_bars"] == 3
    assert b["ma50_up"] == 0.7                                  # UP + TU rising, DN falling
    assert b["ma50_chg"] >= 0.4 and b["leg"] == 1               # TU's average turned up inside 2 weeks
    assert len(b["series"]) == comp.SERIES and b["ma150_up"] is not None
    assert comp.leg(-0.10, 5, 0.2) == -1 and comp.leg(0.10, 5, 0.2) == 0 and comp.leg(None, 2, 1.0) == 0
    assert comp.norm_symbol("brk.b") == "BRK-B"


class _Src:
    def __init__(self):
        self.calls = []

    def etf_holdings(self, etf):
        self.calls.append(etf)
        return [{"asset": "AAA", "weightPercentage": 60.0}, {"asset": "BBB.L", "weightPercentage": 40.0}] \
            if etf == "XLE" else []

    def fetch_many(self, syms, fn, label=""):
        return {}


def _session():
    eng = create_engine("sqlite://")
    for m in (EquityBar, Bars1m, FlowUndDaily, CompassDaily, EtfHolding, EquityMember, EquityFundamental):
        m.__table__.create(eng)
    return Session(eng)


def test_collect_holdings_weekly_and_build_reads_them(tmp_path, monkeypatch):
    day = date(2026, 11, 20)
    with _session() as s:
        src = _Src()
        out = under.collect_holdings(s, src, day)
        assert out["holdings_rows"] == 2 and "SPY" in out["holdings_empty"] and out["component_bar_symbols"] == 2
        got = {(r.etf, r.symbol): r.weight for r in s.execute(select(EtfHolding)).scalars()}
        assert got == {("XLE", "AAA"): 60.0, ("XLE", "BBB-L"): 40.0}
        n = len(src.calls)
        under.collect_holdings(s, src, day + timedelta(days=2))        # inside the week: XLE not pulled again
        assert "XLE" not in src.calls[n:]
        dates = _days(200, day)
        for i, d in enumerate(dates):
            for sym, c in (("SPY", 100 + 0.1 * i), ("XLE", 100.0), ("AAA", 100 + 0.3 * i), ("BBB-L", 200 - 0.3 * i)):
                s.add(EquityBar(symbol=sym, date=d, open=c, high=c, low=c, close=c, volume=1000))
        s.commit()
        monkeypatch.setattr(J, "COCKPIT_DATA", tmp_path)
        rows = {r["symbol"]: r for r in J.build(s, day, store=False)}
        xle = rows["XLE"]
        assert xle["cb_ma50_up"] == 0.6 and xle["cb_cover"] == 1.0 and xle["cb_n"] == 2
        assert len(xle["cb_series"]) == comp.SERIES and len(xle["cb_px"]) == comp.SERIES
        assert xle["cb_leg"] == 0 and xle["leg_breadth"] == 0           # steady: no turn, no breakouts
        assert rows["UNG"]["cb_ma50_up"] is None and rows["UNG"]["leg_breadth"] is None   # futures ETF
