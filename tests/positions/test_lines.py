"""X-harvest R2 + R4 (2026-11-30): quiet builds and big dealer-short-gamma lines from the position book."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import TasPrint
from trading_intel.memory.models_positions import PosBookDaily
from trading_intel.positions import lines

DAY, EXP = date(2026, 11, 27), date(2026, 12, 31)


@pytest.fixture()
def s():
    eng = create_engine("sqlite://")
    PosBookDaily.__table__.create(eng)
    TasPrint.__table__.create(eng)
    with Session(eng) as session:
        yield session


def _line(k, cp, oi, d_oi, g, **kw):
    return PosBookDaily(date=DAY, symbol="SPX", root="SPXW", expiry=EXP, strike=k, cp=cp, oi=oi, d_oi=d_oi,
                        mm_gamma_usd_1pct=g, spot=7200.0, **kw)


def _print(k, cp, size, n=1):
    return [TasPrint(captured_at=datetime(2026, 11, 27, 10, i), ts=datetime(2026, 11, 27, 10, i), trade_date=DAY,
                     symbol=f".SPXW261231{cp}{k}", root="SPXW", expiry=EXP, strike=k, cp=cp, side="buy", price=1.0 + i,
                     size=size, notional=100.0 * size, source="convex_index") for i in range(n)]


def test_quiet_build_needs_oi_growth_and_no_big_print(s):
    s.add_all([_line(7450.0, "C", 9000, 2692, 1e8, tape_buy=900, tape_sell=100),
               _line(7300.0, "C", 9000, 4000, 1e8), _line(7000.0, "P", 500, 300, -1e8)])
    s.add_all(_print(7450.0, "C", 60, n=12) + _print(7300.0, "C", 2500))
    s.commit()
    r = lines.quiet_builds(s, DAY)
    assert [x["strike"] for x in r["rows"]] == [7450.0] and r["n_checked"] == 2 and r["unseen_on_tape"] == []
    row = r["rows"][0]
    assert row["biggest_print"] == 60 and row["prints"] == 12 and row["tape_side"] == "bought"
    assert row["pct_from_spot"] == pytest.approx(3.47, abs=0.01)


def test_big_lines_share_and_alert(s):
    s.add_all([_line(7250.0, "P", 50000, 0, -3e9), _line(7000.0, "P", 9000, -1000, -6e9 / 1.0),
               _line(6900.0, "P", 100, 0, -1e9), _line(7400.0, "C", 100, 0, 4e9)])
    s.commit()
    r = lines.big_lines(s, None, top=2)
    assert r["date"] == DAY.isoformat() and r["dealer_short_gamma_usd_1pct"] == -1e10
    top = r["lines"][0]
    assert top["strike"] == 7000.0 and top["share_of_short_gamma_pct"] == 60.0 and top["alert"]
    assert top["es_per_1pct"] == round(-6e9 / (7200 * 50)) and len(r["lines"]) == 2 and r["alerts"]
    assert r["net_usd_1pct"] == -6e9
