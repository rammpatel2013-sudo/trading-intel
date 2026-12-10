"""es_stream collector (2026-12-10): events -> futures_l1_1s + bars_1m rows (SQLite) + es_live.json; restart reload."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("TI_DIR", str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "cvxmap"))

_cwd = os.getcwd()
import es_stream as es  # noqa: E402

os.chdir(_cwd)

from trading_intel.memory.models_flow import FLOW_TABLES, Bars1m, FuturesL1s  # noqa: E402


@pytest.fixture()
def col(tmp_path, monkeypatch):
    eng = create_engine("sqlite://")
    for t in FLOW_TABLES:
        t.__table__.create(eng)
    monkeypatch.setattr(es, "OUT", str(tmp_path / "es_live.json"))
    monkeypatch.setattr(es, "LOGF", str(tmp_path / "es_stream.log"))
    return es.Collector(sessionmaker(bind=eng, expire_on_commit=False, future=True))


def _clock(monkeypatch, t: datetime) -> None:
    monkeypatch.setattr(es, "eastern_now", lambda: t)


def _l1(sym: str, **f) -> dict:
    return {"kind": "l1", "symbol": sym, "fields": f}


def test_events_to_db_and_json_then_reload(col, monkeypatch) -> None:
    bar = {"kind": "bar", "row": {"symbol": "ES", "ts": datetime(2026, 12, 10, 9, 30), "source": "schwab",
                                  "open": 7090.0, "high": 7092.0, "low": 7088.0, "close": 7091.0, "volume": 900}}
    steps = [
        (datetime(2026, 12, 10, 9, 30, 1), [_l1("ES", bid=7090.75, ask=7091.0, last=7091.0, total_volume=1000), bar]),
        (datetime(2026, 12, 10, 9, 30, 2), [_l1("ES", last=7091.0, total_volume=1040),
                                             _l1("NQ", bid=1.0, ask=2.0, last=2.0, total_volume=5)]),
        (datetime(2026, 12, 10, 9, 30, 3), [_l1("ES", last=7090.75, total_volume=1050)]),
        (datetime(2026, 12, 10, 9, 30, 4), [{"kind": "notify"}]),
    ]
    for t, evs in steps:
        _clock(monkeypatch, t)
        assert asyncio.run(col.on_events(evs)) is True
    col.last_write = 0.0
    _clock(monkeypatch, datetime(2026, 12, 10, 9, 30, 5))
    asyncio.run(col.on_events([]))

    with col.factory() as s:
        rows = s.execute(select(FuturesL1s).where(FuturesL1s.symbol == "ES").order_by(FuturesL1s.ts)).scalars().all()
        assert [(r.vol, r.buy_vol, r.sell_vol) for r in rows] == [(0, 0, 0), (40, 40, 0), (10, 0, 10)]
        assert all(r.ingested_at is not None for r in rows)
        assert s.scalar(select(func.count()).select_from(Bars1m)) == 1
    js = json.load(open(es.OUT, encoding="utf-8"))
    assert js["status"] == "live" and js["symbols"]["ES"]["cvd"] == 30 and js["symbols"]["ES"]["last"] == 7090.75
    assert js["symbols"]["ES"]["rth"]["vol"] and "NQ" in js["symbols"]

    again = es.Collector(col.factory)
    _clock(monkeypatch, datetime(2026, 12, 10, 9, 31))
    again.load_today()
    assert len(again.secs["ES"]) == 3 and len(again.bars["ES"]) == 1


def test_stops_at_17(col, monkeypatch) -> None:
    _clock(monkeypatch, datetime(2026, 12, 10, 17, 0, 1))
    assert asyncio.run(col.on_events([])) is False


def test_db_failure_keeps_rows_for_retry(col, monkeypatch) -> None:
    _clock(monkeypatch, datetime(2026, 12, 10, 10, 0, 0))
    col.pend_secs = [{"symbol": "ES", "ts": datetime(2026, 12, 10, 10, 0), "source": "schwab", "vol": 1.0}]

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(es, "upsert", boom)
    col.write(datetime(2026, 12, 10, 10, 0, 0))
    assert len(col.pend_secs) == 1 and Path(es.OUT).exists()


def test_not_a_session_exits(monkeypatch) -> None:
    _clock(monkeypatch, datetime(2026, 12, 12, 9, 0))      # Saturday
    monkeypatch.setattr(es, "LOGF", os.devnull)
    assert es.run() == 0
