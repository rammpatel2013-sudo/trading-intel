"""Fund-size check for the leveraged-ETF close flow (2026-12-07).

Real case: the vendor share count put TSLL at ~3.75B shares ($44.8B) on 12/04 when the fund is ~312M shares
(~$3.7B). Its 12/04 prior close 11.94, 12/07 15:40 bar 8.83, ~$0.43B traded a day.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from trading_intel.etf_flows import share_check as sc

DAY = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 15, 45)
BAD = 3_753_000_000
GOOD = 312_150_000


def test_check_flags_a_fund_far_bigger_than_its_trading() -> None:
    ok, days = sc.check(BAD, 11.94, 4.32e8, single_stock=True)
    assert not ok and days == pytest.approx(103.7, abs=0.5)
    ok, days = sc.check(GOOD, 11.94, 4.32e8, single_stock=True)
    assert ok and days < 10
    # an index fund held long-term (SSO ~ 35 days) passes; the looser limit is for those
    assert sc.check(66e6, 100.0, 2e8, single_stock=False)[0]
    # can't test -> passes
    assert sc.check(BAD, 11.94, None, True) == (True, None)
    assert sc.check(None, 11.94, 4e8, True) == (True, None)
    assert "TSLL" in sc.why("TSLL", BAD, 11.94, 104, True) and "looks wrong" in sc.why("TSLL", BAD, 11.94, 104, True)


def test_normal_volume_needs_three_full_sessions() -> None:
    assert sc.normal_dollar_volume([(4e8, 390), (5e8, 390)]) is None
    assert sc.normal_dollar_volume([(4e8, 390), (5e8, 390), (1e9, 20)]) is None  # a part day doesn't count
    assert sc.normal_dollar_volume([(4e8, 390), (5e8, 390), (6e8, 390)]) == 5e8


class QuoteCvf:
    """Only the FMP quote endpoint (pull=False passes never ask for bars)."""

    def __init__(self, shares: float | None) -> None:
        self.shares = shares
        self.calls: list[str] = []

    def fmp(self, endpoint: str, params: dict):  # noqa: ANN201
        self.calls.append(endpoint)
        assert endpoint == "quote"
        return [{"symbol": params["symbol"], "sharesOutstanding": self.shares}]


@pytest.fixture()
def session():
    import trading_intel.memory.models_close_flow  # noqa: F401
    import trading_intel.memory.models_flow  # noqa: F401
    from trading_intel.memory.models import Base, LetfSharesSnapshot
    from trading_intel.memory.models_flow import Bars1m
    from trading_intel.scheduler.jobs import letf_close_live as job

    job._QUOTE_TRIED.clear()
    eng = create_engine("sqlite://")
    tables = [Base.metadata.tables[t] for t in ("bars_1m", "letf_close_flow", "letf_shares_snapshots", "quotes_daily")]
    Base.metadata.create_all(eng, tables=tables)
    s = sessionmaker(bind=eng)()
    # five full sessions 11/30-12/04: 120 bars x 300k shares x ~$12 = ~$0.43B a day
    for d in (date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)):
        start = datetime.combine(d, time(14, 0))
        for i in range(120):
            px = 11.94 if i == 119 else 12.0
            s.add(Bars1m(symbol="TSLL", ts=start + timedelta(minutes=i), source="fmp", open=px, high=px, low=px,
                         close=px, volume=300_000))
        s.add(Bars1m(symbol="TSLA", ts=datetime.combine(d, time(15, 59)), source="fmp", open=410.52,
                     high=410.52, low=410.52, close=410.52, volume=1))
    s.add(Bars1m(symbol="TSLL", ts=datetime(2026, 12, 7, 15, 40), source="fmp", open=8.83, high=8.83, low=8.83,
                 close=8.83, volume=100))
    s.add(Bars1m(symbol="TSLA", ts=datetime(2026, 12, 7, 15, 40), source="fmp", open=368.06, high=368.06,
                 low=368.06, close=368.06, volume=1))
    for d in (date(2026, 12, 4), DAY):
        s.add(LetfSharesSnapshot(symbol="TSLL", ts=d, shares_outstanding=BAD, source="cvforge_fmp"))
    s.commit()
    yield s
    s.close()


def _tsll(res: dict) -> dict:
    g = next(x for x in res["groups"] if x["group"] == "MAG7")
    return next(f for f in g["funds"] if f["symbol"] == "TSLL")


def test_bad_count_is_replaced_by_the_quote_count(session) -> None:  # noqa: ANN001
    from trading_intel.memory.models import LetfSharesSnapshot
    from trading_intel.scheduler.jobs import letf_close_live as job

    cvf = QuoteCvf(GOOD)
    res = job.one_pass(session, cvf, NOW, pull=False)
    f = _tsll(res)
    assert f["aum_usd"] == pytest.approx(GOOD * 11.94)
    assert f["rebalance_usd"] == pytest.approx(GOOD * 11.94 * (8.83 / 11.94 - 1))  # ~ -$0.97B, not -$11.6B
    assert "quote feed" in f["size_check"]
    row = session.execute(select(LetfSharesSnapshot).where(LetfSharesSnapshot.symbol == "TSLL",
                                                           LetfSharesSnapshot.ts == DAY)).scalar_one()
    assert row.shares_outstanding == GOOD and row.source == "cvforge_quote"
    # the next pass reads the banked good count: no warning, no second quote look-up
    job.one_pass(session, cvf, NOW + timedelta(minutes=2), pull=False)
    assert cvf.calls == ["quote"]


def test_borrows_the_nearest_good_banked_count(session) -> None:  # noqa: ANN001
    from trading_intel.memory.models import LetfSharesSnapshot
    from trading_intel.scheduler.jobs import letf_close_live as job

    session.add(LetfSharesSnapshot(symbol="TSLL", ts=date(2026, 11, 20), shares_outstanding=GOOD))
    session.commit()
    res = job.one_pass(session, QuoteCvf(BAD), NOW, pull=False)  # quote count is just as wrong
    f = _tsll(res)
    assert f["aum_usd"] == pytest.approx(GOOD * 11.94) and "11/20" in f["size_check"]


def test_left_out_when_nothing_passes(session, tmp_path) -> None:  # noqa: ANN001
    from trading_intel.scheduler.jobs import letf_close_live as job

    res = job.one_pass(session, None, NOW, pull=False)
    f = _tsll(res)
    assert f["used"] == "missing" and f["rebalance_usd"] is None and "left out" in f["size_check"]
    g = next(x for x in res["groups"] if x["group"] == "MAG7")
    assert g["size_notes"] and res["size_notes"]
    html = job.write_outputs(session, res, tmp_path).read_text(encoding="utf-8")
    assert "Size check" in html and "TSLL" in html


def test_redo_replaces_a_stored_pass_and_the_mcp_shows_the_check(session, tmp_path) -> None:  # noqa: ANN001
    from trading_intel.mcp.close_flow_tools import close_flow
    from trading_intel.memory.models import LetfSharesSnapshot
    from trading_intel.memory.models_close_flow import LetfCloseFlow
    from trading_intel.scheduler.jobs import letf_close_live as job

    session.add(LetfCloseFlow(grp="MAG7", ts=NOW, date=DAY, rebalance_usd=-8.6e9, direction="SELL",
                              strength="EXTREME", funds=[]))
    session.add(LetfSharesSnapshot(symbol="TSLL", ts=date(2026, 12, 8), shares_outstanding=GOOD,
                                   source="cvforge_quote"))
    session.commit()
    assert job.redo_day(session, None, DAY, folder=tmp_path) == 1
    rows = session.execute(select(LetfCloseFlow).where(LetfCloseFlow.grp == "MAG7")).scalars().all()
    assert len(rows) == 1 and rows[0].rebalance_usd == pytest.approx(GOOD * 11.94 * (8.83 / 11.94 - 1))
    assert (tmp_path / job.PAGE).exists()
    out = close_flow(session, "2026-12-07", with_funds=False)
    assert "12/08" in out["groups"]["MAG7"]["latest"]["size_checks"][0]
