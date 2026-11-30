"""Theme baskets (2026-11-28, build-queue 0n): basket math, quadrants, DB read, job (bars only for non-1500 names)."""

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import TasDailyFlow
from trading_intel.memory.models_equity import EquityBar, EquityFundamental, EquityMember
from trading_intel.themes import BASKETS, all_names
from trading_intel.themes import board as B
from trading_intel.themes.page import render

DAY = date(2026, 11, 27)


def _line(n: int, start: float, step: float) -> list[float]:
    return [start + step * i for i in range(n)]


def test_quadrants():
    assert B.quadrant(2, 1) == "leading" and B.quadrant(2, -1) == "weakening"
    assert B.quadrant(-2, 1) == "improving" and B.quadrant(-2, -1) == "lagging" and B.quadrant(None, 1) is None


def test_basket_row_returns_breadth_flow():
    closes = {"SPY": _line(60, 100, 0.0), "AAA": _line(60, 100, 1.0), "BBB": _line(60, 100, 0.5)}
    flow = {"AAA": {"net1": 5e6, "net5": 9e6, "call1": 3e6, "prem1": 4e6}}
    r = B.basket_row("T", ("AAA", "BBB", "CCC"), closes, flow, {"AAA": {"div30": 2.0, "dskew": -1.0}})
    assert r["n"] == 2 and r["no_bars"] == ["CCC"]
    assert r["above20"] == 100 and r["above50"] == 100
    assert r["vs20"] > 0 and r["quadrant"] in ("leading", "weakening")
    assert r["net_delta_1d"] == 5e6 and r["call_share"] == 75 and r["d_iv30"] == 2.0
    assert r["best"]["symbol"] == "AAA"


def test_basket_with_no_bars():
    r = B.basket_row("T", ("XXX",), {"SPY": _line(60, 100, 0)}, {}, {})
    assert r["n"] == 0 and r["no_bars"] == ["XXX"]
    assert "no bars yet" in render({"day": "2026-11-27", "baskets": [r]})


def test_members_unique_per_basket_and_small_caps_in():
    for name, m in BASKETS.items():
        assert len(m) == len(set(m)), name
    assert {"AAOI", "USAR", "LAC", "SERV"} <= set(all_names())


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    for t in (EquityBar, EquityMember, EquityFundamental, TasDailyFlow):
        t.__table__.create(eng)
    with Session(eng) as s:
        yield s


def _bars(s: Session, sym: str, start: float, step: float, n: int = 60):
    for i in range(n):
        s.add(EquityBar(symbol=sym, date=DAY - timedelta(days=n - 1 - i), close=start + step * i))


def test_board_reads_db_and_page_renders(session):
    _bars(session, "SPY", 500, 0.0)
    for sym in BASKETS["Photonics"]:
        _bars(session, sym, 50, 0.5)
    session.add(TasDailyFlow(trade_date=DAY, root="COHR", net_dollar_delta=2e6, call_notional=1e6,
                             total_notional=1.5e6))
    session.commit()
    res = B.board(session)
    assert res["day"] == DAY.isoformat()
    ph = next(r for r in res["baskets"] if r["basket"] == "Photonics")
    assert ph["n"] == len(BASKETS["Photonics"]) and ph["vs20"] > 0 and ph["net_delta_1d"] == 2e6
    assert res["baskets"][0]["basket"] == "Photonics"          # sorted by 20-day vs SPY
    page = render(res)
    assert "<svg" in page and "Photonics" in page and "leading" in page


def test_job_pulls_bars_only_outside_1500(session, tmp_path):
    from trading_intel.scheduler.jobs import theme_baskets as J

    session.add(EquityMember(symbol="NVDA", index_code="SP500", start_date=None, end_date=None, source="t"))
    session.commit()
    _bars(session, "SPY", 500, 0.0)
    session.commit()
    asked: list[str] = []

    class Src:
        def fetch_many(self, syms, fn, label=""):
            asked.extend(syms)
            return {}

        def bars(self, s, start):
            return []

    out = J.run(session, src=Src(), day=DAY, force=True, out_dir=tmp_path)
    assert "NVDA" not in asked and "AAOI" in asked and "SPY" not in asked
    assert (tmp_path / "themes.html").exists() and out["baskets"] == len(BASKETS)
