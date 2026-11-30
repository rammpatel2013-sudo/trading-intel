"""flow_intelligence reads the whole root family (2026-11-23).

11/23: get_flow_intelligence("SPX") asked for root == "SPX" only, so every SPXW print (all 0DTE and
weeklies) was left out and the "<7 days" bucket read $0.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.flow.roots import root_family
from trading_intel.mcp.flow_intelligence_tool import flow_intelligence
from trading_intel.memory.models import TasDailyContract, TasDailyFlow, TasPrint

D = date(2026, 11, 23)


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://")
    for t in (TasPrint, TasDailyFlow, TasDailyContract):
        t.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _print(root: str, expiry: date, cp: str, side: str, notional: float) -> TasPrint:
    ts = datetime(2026, 11, 23, 10, 0)
    return TasPrint(captured_at=ts, ts=ts, trade_date=D, symbol=f".{root}X", root=root, expiry=expiry,
                    strike=7000.0, cp=cp, side=side, size=10, notional=notional)


def test_root_family():
    assert root_family("spx") == ("SPX", "SPXW", "SPXO")
    assert root_family("NVDA") == ("NVDA",)


def test_spx_read_counts_spxw_0dte(session: Session):
    session.add_all([
        _print("SPX", date(2026, 12, 18), "P", "sell", 1_000_000.0),
        _print("SPXW", D, "C", "buy", 400_000.0),            # 0DTE
        _print("SPXW", date(2026, 11, 25), "P", "buy", 100_000.0),
        _print("QQQ", D, "C", "buy", 9_000_000.0),           # other name - never counted
    ])
    session.add_all([
        TasDailyFlow(trade_date=D, root="SPX", prints=1, total_notional=1_000_000.0, call_notional=0.0,
                     put_notional=1_000_000.0, buy_notional=0.0, sell_notional=1_000_000.0,
                     net_dollar_delta=10.0, pct_buy=0.0),
        TasDailyFlow(trade_date=D, root="SPXW", prints=2, total_notional=500_000.0, call_notional=400_000.0,
                     put_notional=100_000.0, buy_notional=500_000.0, sell_notional=0.0,
                     net_dollar_delta=5.0, pct_buy=1.0),
    ])
    session.commit()
    out = flow_intelligence(session, "SPX", trade_date=D)
    assert out["n_prints"] == 3
    assert out["premium_by_dte"]["<7"] == pytest.approx(500_000.0)
    assert out["net_premium_4way"]["call_buy"] == pytest.approx(400_000.0)
    acc = out["accumulation"]
    assert acc["prints"] == 3
    assert acc["call_notional"] == pytest.approx(400_000.0)
    assert acc["net_dollar_delta"] == pytest.approx(15.0)
    assert acc["pct_buy"] == pytest.approx(500_000.0 / 1_500_000.0)


def test_latest_day_found_from_spxw_alone(session: Session):
    session.add(_print("SPXW", D, "C", "buy", 50_000.0))
    session.commit()
    out = flow_intelligence(session, "SPX")
    assert out["trade_date"] == D.isoformat()
    assert out["accumulation"] is None
