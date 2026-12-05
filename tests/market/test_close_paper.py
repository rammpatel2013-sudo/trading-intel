"""close_paper (2026-12-05): zero line, buyers' midpoint, scoring; the job on SQLite."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.market import close_paper as CP


def test_zero_line_between_put_and_call_walls():
    book = [(7250.0, "P", 5000, 0.15), (7350.0, "C", 5000, 0.15)]
    z = CP.zero_line(book, 7300.0)
    assert z is not None and abs(z - 7300) < 2           # symmetric walls: the flip sits in the middle


def test_centre_mid_and_minimum():
    assert CP.centre_mid([(7350.0, "C", 100), (7250.0, "P", 100)]) == (7300.0, 200)
    assert CP.centre_mid([(7350.0, "C", 10), (7250.0, "P", 100)])[0] is None


def test_score_side():
    assert CP.score_side(7300.0, 7310.0, 7305.0) == (1, True)
    assert CP.score_side(7300.0, 7290.0, 7305.0) == (-1, False)
    assert CP.score_side(7300.0, None, 7305.0) == (None, None)
    assert CP.score_side(7300.0, 7310.0, None) == (1, None)


def test_job_on_sqlite(monkeypatch):
    import trading_intel.memory.models_paper  # noqa: F401
    from trading_intel.memory.models import Base, OiChainEod, TasPrint
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.memory.models_paper import ClosePaperMark
    from trading_intel.scheduler.jobs import close_paper as J

    d = date(2026, 12, 4)
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[n] for n in
                                          ("oi_chain_eod", "tas_prints", "equity_bars", "close_paper_marks")])
    with Session(eng) as s:
        for k, cp in ((7250.0, "P"), (7350.0, "C")):
            s.add(OiChainEod(symbol="SPX", ts=datetime(2026, 12, 4), source="convex_am", expiry=d, strike=k, cp=cp,
                             oi=5000, iv=0.15))
        s.add(EquityBar(symbol="SPX", date=d, close=7296.0))
        for hh, mm, k, cp in ((13, 40, 7340.0, "C"), (13, 45, 7260.0, "P"), (14, 40, 7330.0, "C"), (14, 45, 7270.0, "P")):
            s.add(TasPrint(captured_at=datetime(2026, 12, 5), ts=datetime(2026, 12, 4, hh, mm), trade_date=d,
                           symbol="x", root="SPXW", expiry=d, strike=k, cp=cp, side="buy", price=1.0, size=60,
                           source="t", spot=7310.0))
        for hh, mm in ((14, 0), (15, 0), (15, 30)):
            s.add(TasPrint(captured_at=datetime(2026, 12, 5), ts=datetime(2026, 12, 4, hh, mm), trade_date=d,
                           symbol="s", root="SPX", expiry=date(2026, 12, 18), strike=7000.0, cp="P", side="sell",
                           price=1.0, size=1, source="t", spot=7310.0))
        s.commit()
        rows = J.score_day(s, d)
        got = {(r.test, r.mark): r for r in s.scalars(select(ClosePaperMark))}
        lines = J.report(s)
    assert len(rows) == 3 and len(lines) == 4
    z = got[("z16", "15:30")]
    assert z.pred == -1 and z.hit is True                # spot 7310 above the line near 7300 -> down; closed 7296
    m = got[("mid", "14:00")]
    assert m.level == pytest.approx(7300.0) and m.err_level == pytest.approx(4.0) and m.err_spot == pytest.approx(14.0)
