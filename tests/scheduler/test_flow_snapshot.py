"""Tests for the options-flow collector — SQLite, fake source."""

from __future__ import annotations

import gzip
import json
from datetime import date, datetime

import pandas as pd
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from trading_intel.config import Settings
from trading_intel.memory.models import FlowSnapshot, TasPrint
from trading_intel.scheduler.jobs import flow_snapshot


class FakeSource:
    def flow_chain(self, symbol, **_):
        return pd.DataFrame(
            [
                {"opt_kind": "call", "expiration": pd.Timestamp("2026-05-22"), "strike": 100.0,
                 "premium": 3_000_000.0, "iv": 0.22},
                {"opt_kind": "put", "expiration": pd.Timestamp("2026-05-22"), "strike": 95.0,
                 "premium": 1_000_000.0, "iv": 0.30},
            ]
        )

    def time_and_sales(self, symbol, **_):
        raise AssertionError("packages must come from tas_prints, the vendor tape ignores the symbol")


def _legs(root, ts, day=None, premium=(600_000.0, 200_000.0)):
    """Two legs printed in the same instant = one call spread."""
    return [
        TasPrint(captured_at=ts, ts=ts, trade_date=day or ts.date(), symbol=f".{root}260522C{k:g}", root=root,
                 expiry=date(2026, 5, 22), strike=k, cp="C", side=side, price=1.0, size=500, notional=n,
                 spread_leg=True)
        for k, side, n in ((100.0, "buy", premium[0]), (105.0, "sell", premium[1]))
    ]


class EmptyFlowSource(FakeSource):
    def flow_chain(self, symbol, **_):
        return pd.DataFrame()


def _settings(**kw) -> Settings:
    base = dict(
        CONVEX_EMAIL="x@e.com", CONVEX_PASSWORD="x", FRED_API_KEY="x",
        DISCORD_WEBHOOK_URL="https://e.com/h",
        DATABASE_URL="postgresql+psycopg://intel:intel@localhost:5432/trading_intel",
        WATCHLIST="SPY",
    )
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://")
    FlowSnapshot.__table__.create(engine)
    TasPrint.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _count(session: Session) -> int:
    return session.execute(select(func.count()).select_from(FlowSnapshot)).scalar_one()


def test_run_writes_aggregate_and_payloads(session: Session, monkeypatch):
    now = datetime(2026, 5, 22, 15, 0)
    monkeypatch.setattr(flow_snapshot, "eastern_now", lambda: now)
    session.add_all(_legs("SPY", now) + _legs("SPXW", now, premium=(9e6, 8e6))
                    + _legs("SPY", datetime(2026, 5, 21, 15, 0), premium=(5e6, 4e6)))
    session.commit()
    flow_snapshot.run(session, FakeSource(), settings=_settings(), force=True)
    row = session.execute(select(FlowSnapshot)).scalar_one()
    assert row.call_notional == pytest.approx(3_000_000.0)
    assert row.put_notional == pytest.approx(1_000_000.0)
    assert row.put_call_ratio == pytest.approx(1_000_000.0 / 3_000_000.0)
    assert row.tilt == "offensive (call-heavy)"
    assert row.n_prints == 2
    # top_prints JSON is sanitized (expiration as string).
    assert row.top_prints[0]["expiration"] == "2026-05-22"
    # One multi-leg package detected ($800K total >= 250K min).
    assert len(row.packages) == 1
    assert row.packages[0]["n_legs"] == 2
    assert "call spread" in row.packages[0]["kind"]
    # only this name and this day: not the bigger SPXW spread, not yesterday's
    assert row.packages[0]["root"] == "SPY"
    assert row.packages[0]["total_premium"] == pytest.approx(800_000.0)


def test_run_idempotent_same_minute(session: Session):
    s = _settings()
    flow_snapshot.run(session, FakeSource(), settings=s, force=True)
    n1 = _count(session)
    flow_snapshot.run(session, FakeSource(), settings=s, force=True)
    assert _count(session) == n1


def test_run_skips_symbol_with_no_flow(session: Session):
    flow_snapshot.run(session, EmptyFlowSource(), settings=_settings(), force=True)
    assert _count(session) == 0


def test_run_off_hours_guard(session: Session, monkeypatch):
    monkeypatch.setattr(flow_snapshot, "is_market_hours", lambda _n: False)
    flow_snapshot.run(session, FakeSource(), settings=_settings(), force=False)
    assert _count(session) == 0


def test_clean_packages_takes_out_other_names_and_keeps_a_copy(session: Session, tmp_path):
    ts = datetime(2026, 12, 18, 15, 0)
    spx, qnt = {"root": "SPXW", "n_legs": 2}, {"root": "QNT", "n_legs": 2}
    session.add_all([
        FlowSnapshot(symbol="QNT", ts=ts, source="convex", put_notional=5.0, packages=[spx, qnt]),
        FlowSnapshot(symbol="SPX", ts=ts, source="convex", packages=[spx]),
        FlowSnapshot(symbol="NVDA", ts=ts, source="convex", packages=None),
    ])
    session.commit()
    assert flow_snapshot.clean_packages(session, tmp_path) == 1
    got = {r.symbol: r for r in session.execute(select(FlowSnapshot)).scalars()}
    assert got["QNT"].packages == [qnt] and got["QNT"].put_notional == 5.0
    assert got["SPX"].packages == [spx] and got["NVDA"].packages is None
    (undo,) = tmp_path.glob("*.jsonl.gz")
    with gzip.open(undo, "rt") as fh:
        assert json.loads(fh.read())["packages"] == [spx, qnt]
    assert flow_snapshot.clean_packages(session, tmp_path) == 0      # safe to run again
