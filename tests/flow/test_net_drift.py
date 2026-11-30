"""Net drift (2026-11-25): series math, OTM / RTH filters, divergence marks, page render, DB read on SQLite."""

import importlib.util
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.flow import net_drift as nd
from trading_intel.memory.models import TasPrint
from trading_intel.memory.models_flow import FlowChart15s

DAY = date(2026, 11, 25)


def _p(hm: str, cp: str, k: float, side: str, usd: float, spot: float, size: int = 10) -> dict:
    h, m = hm.split(":")
    return {"ts": datetime(2026, 11, 25, int(h), int(m)), "cp": cp, "strike": k, "side": side,
            "notional": usd, "size": size, "spot": spot}


def test_series_signs_otm_and_cumulative():
    rows = nd.build_series([
        _p("09:31", "C", 7010, "buy", 1_000_000, 7000),
        _p("09:31", "C", 6990, "buy", 9_000_000, 7000),  # ITM call -> left out
        _p("09:32", "P", 6990, "sell", 2_000_000, 7000),
        _p("09:32", "P", 6980, "buy", 500_000, 7001, size=4),
        _p("09:33", "C", 7020, "mid", 3_000_000, 7002),  # unsigned -> 0
    ])
    assert [r["minute"] for r in rows] == ["09:31", "09:32", "09:33"]
    assert rows[0]["call"] == 1_000_000 and rows[0]["net_contracts"] == 10
    assert rows[1]["put"] == -1_500_000 and rows[1]["call"] == 1_000_000
    assert rows[1]["net_contracts"] == 10 - 4  # puts sold +10, puts bought -4
    assert rows[2]["spot"] == 7002 and rows[2]["call"] == 1_000_000


def test_divergence_bull_starts_once():
    prints = []
    for i in range(40):
        hm = f"10:{i:02d}"
        spot = 7000 - i  # falling
        prints.append(_p(hm, "C", 7100, "buy", 100_000, spot))
        prints.append(_p(hm, "P", 6900, "sell", 100_000, spot))
    divs = nd.divergences(nd.build_series(prints))
    assert len(divs) == 1 and divs[0]["kind"] == "bull_div"
    assert divs[0]["call_chg"] >= nd.DIV_MIN_USD


def test_no_divergence_when_flow_agrees_with_price():
    prints = [_p(f"10:{i:02d}", "P", 6900, "buy", 200_000, 7000 - i) for i in range(40)]
    assert nd.divergences(nd.build_series(prints)) == []


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    TasPrint.__table__.create(eng)
    FlowChart15s.__table__.create(eng)
    with Session(eng) as s:
        yield s


def _row(ts: datetime, root: str, cp: str, k: float, side: str, usd: float, expiry: date = DAY, fin=False):
    return TasPrint(captured_at=ts, ts=ts, trade_date=DAY, symbol=f".{root}{k}{cp}{ts:%H%M%S}", root=root,
                    expiry=expiry, strike=k, cp=cp, side=side, price=1.0, size=10, notional=usd, spot=7000.0,
                    source="convex_index", is_financing=fin)


def test_net_drift_reads_family_0dte_rth(session):
    session.add_all([
        _row(datetime(2026, 11, 25, 9, 45), "SPXW", "C", 7050, "buy", 2e6),
        _row(datetime(2026, 11, 25, 9, 46), "SPX", "P", 6950, "sell", 1e6),
        _row(datetime(2026, 11, 25, 9, 47), "SPXW", "C", 7050, "buy", 5e6, expiry=date(2026, 11, 26)),  # not 0DTE
        _row(datetime(2026, 11, 25, 9, 48), "SPXW", "C", 7050, "buy", 7e6, fin=True),  # financing
        _row(datetime(2026, 11, 25, 8, 0), "SPXW", "C", 7050, "buy", 9e6),  # pre-market
        _row(datetime(2026, 11, 25, 9, 50), "QQQ", "C", 7050, "buy", 4e6),  # other symbol
    ])
    session.commit()
    r = nd.net_drift(session, "SPX", DAY)
    assert r["found"] and r["calls_usd"] == 2_000_000 and r["puts_usd"] == -1_000_000
    assert r["lean"] == "bullish" and r["scope"]["roots"] == ["SPX", "SPXW", "SPXO"]
    assert nd.net_drift(session, "SPX", DAY, until="09:45")["puts_usd"] == 0
    assert nd.net_drift(session, "SPX", DAY, expiry="all")["calls_usd"] == 7_000_000


def test_page_renders(session):
    session.add(_row(datetime(2026, 11, 25, 9, 45), "SPXW", "C", 7050, "buy", 2e6))
    session.commit()
    path = Path(__file__).resolve().parents[2] / "scripts" / "net_drift_page.py"
    spec = importlib.util.spec_from_file_location("net_drift_page", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    page = mod.render([nd.net_drift(session, "SPX", DAY), nd.net_drift(session, "QQQ", DAY)], DAY)
    assert "<svg" in page and "Calls +$2.00M" in page and "No prints" in page
