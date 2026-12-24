"""swing_features reads every number from its owner and pulls nothing (2026-12-23, 2026-12-24)."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import GreeksSnapshot, Signal, SwingFeature
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar
from trading_intel.scheduler.jobs import swing_features as F
from trading_intel.scheduler.jobs import swing_signals as S

DAY = date(2026, 12, 22)


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    for m in (SwingFeature, CompassDaily, EquityBar, GreeksSnapshot, Signal):
        m.__table__.create(eng)
    with eng.begin() as c:
        c.exec_driver_sql("create table quotes_daily (symbol text, date date, rv20 float)")
        c.exec_driver_sql(f"insert into quotes_daily values ('NVDA', '{DAY}', 0.40)")
    with Session(eng) as s:
        for i in range(1, 31):
            s.add(CompassDaily(symbol="NVDA", date=DAY - timedelta(days=i), iv30=0.30 + i / 1000, skew25=0.01, gex=float(i)))
        s.commit()
        yield s


def _prices(db, n=80):
    d, k = DAY, 0
    while k < n:
        if d.weekday() < 5:
            db.add(EquityBar(symbol="NVDA", date=d, close=140.0 - k * 0.5 + (k % 3)))
            k += 1
        d -= timedelta(days=1)


def test_numbers_and_ranks_are_the_owners(db):
    db.add(CompassDaily(symbol="NVDA", date=DAY, iv30=0.50, skew25=0.032, gex=0.5))
    db.commit()
    r = F.owner_values(db, ["NVDA", "ZS"], DAY)
    n = r["NVDA"]
    assert (n["atm_iv"], n["skew_25d"], n["gex"], n["rv20"]) == (0.50, 0.032, 0.5, 0.40) and n["iv_rv"] == pytest.approx(1.25)
    assert n["atm_iv_rank_252d"] == 1.0 and n["gex_pctile_252d"] == 0.0 and n["iv_rv_pctile_252d"] is None
    assert set(r["ZS"].values()) == {None}                                  # no owner row: blank, never a second guess


def test_price_and_net_delta_come_from_the_stored_bars_and_the_closing_chain(db):
    _prices(db)
    for i in range(0, 40):
        ts = datetime(2026, 12, 22, 16, 5) - timedelta(days=i)
        db.add(GreeksSnapshot(symbol="NVDA", ts=ts, spot=140.0, dex_total=-371511.0 if i == 0 else float(i), source="cvforge_bank"))
        db.add(GreeksSnapshot(symbol="NVDA", ts=ts, spot=140.0, dex_total=5.0, source="convex"))      # the other source is never mixed in
    db.commit()
    row, = F.build_rows(db, ["NVDA", "ZS"], DAY)                            # ZS has no close: no row
    assert row["spot"] == 140.0 and row["dex"] == -371511.0 and row["dex_pctile_252d"] == 0.0
    from trading_intel.prices import technicals
    import pandas as pd

    c = pd.Series([b.close for b in db.query(EquityBar).order_by(EquityBar.date)])
    assert row["sma50"] == pytest.approx(c.tail(50).mean()) and row["rsi14"] == pytest.approx(technicals.rsi(c).iloc[-1])
    assert row["px_vs_sma50"] == pytest.approx(140.0 / row["sma50"] - 1)


def test_a_missing_close_gives_no_row_not_an_older_one(db):
    _prices(db)
    db.commit()
    assert F.build_rows(db, ["NVDA"], date(2026, 12, 23)) == []


def test_no_vendor_and_no_work_without_a_day(capsys):
    from pathlib import Path

    src = Path(F.__file__).read_text(encoding="utf-8")
    assert "clients" not in src and "client." not in src
    F.main([])                                                              # the old 17:00 line: says where the work is done
    assert "house_vol" in capsys.readouterr().out
    assert F.run(None, date(2026, 12, 19)) == 0                             # a Saturday


def test_signals_wait_for_the_days_own_rows(db, monkeypatch):
    seen = []
    monkeypatch.setattr(S, "run_all", lambda s, **k: seen.append(k["as_of"]))
    monkeypatch.setattr(S, "persist", lambda s, g: 1)
    db.add(SwingFeature(id=1, symbol="NVDA", ts=DAY - timedelta(days=1), spot=1.0))
    db.commit()
    assert S.run(db, as_of=DAY) == 0 and seen == []                         # yesterday's row is not today's signal
    db.add(SwingFeature(id=2, symbol="NVDA", ts=DAY, spot=1.0))
    db.commit()
    assert S.run(db, as_of=DAY) == 1 and seen == [DAY]
