"""es_stream collector (2026-12-10): events -> futures_l1_1s + bars_1m rows (SQLite) + es_live.json; restart reload."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import date, datetime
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

from trading_intel.memory.models import Signal  # noqa: E402
from trading_intel.memory.models_flow import FLOW_TABLES, Bars1m, FuturesL1s  # noqa: E402


@pytest.fixture()
def col(tmp_path, monkeypatch):
    eng = create_engine("sqlite://")
    for t in FLOW_TABLES:
        t.__table__.create(eng)
    Signal.__table__.create(eng)
    monkeypatch.setattr(es, "OUT", str(tmp_path / "es_live.json"))
    monkeypatch.setattr(es, "LOGF", str(tmp_path / "es_stream.log"))
    monkeypatch.setattr(es, "PAGE_OUT", str(tmp_path / "auction_live.html"))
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
    assert js["absorb"]["ES"]["events"] == [] and "NQ" in js["absorb"]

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


def test_not_a_session_exits_but_copies_the_page(monkeypatch, tmp_path) -> None:
    _clock(monkeypatch, datetime(2026, 12, 12, 9, 0))      # Saturday
    monkeypatch.setattr(es, "LOGF", os.devnull)
    monkeypatch.setattr(es, "PAGE_OUT", str(tmp_path / "auction_live.html"))
    assert es.run() == 0
    assert "Auction live" in Path(es.PAGE_OUT).read_text(encoding="utf-8")


def test_basis_future_minus_index() -> None:
    syms = {"ES": {"last": 7040.25}, "NQ": {"last": 25933.75}}
    opt = {"SPX": {"spot": 7048.43}, "NDX": {"spot": 25974.64}}
    assert es.basis(syms, opt) == {"ES": -8.18, "NQ": -40.89}
    assert es.basis(syms, {}) == {"ES": None, "NQ": None}


def _od_rows(exp: str, fwd: float) -> list[dict]:
    rows = []
    base = 1000 if exp.endswith("10") else 2000 if exp.endswith("11") else 3000
    for i, (k, right) in enumerate([(fwd - 50, "put"), (fwd + 50, "call"), (fwd * 1.2, "call")]):
        iid = str(base + i)
        rows += [{"record": "contract", "iid": iid, "strike": str(k), "right": right, "expiration": exp, "root": "NDXP",
                  "symbol": "X"},
                 {"record": "option_analytics", "iid": iid, "iv": "0.3", "gamma": "0.0004", "delta": "0.5",
                  "forward": str(fwd), "tau_minutes": "300"},
                 {"record": "quote", "iid": iid, "bid": "10", "ask": "11", "bid_time": "1796940000000000000"},
                 {"record": "trade", "iid": iid, "vendor_day_volume": "7"},
                 {"record": "oi", "iid": iid, "open_interest": "20"}]
    return rows


class FakeOD:
    def __init__(self) -> None:
        self.calls = []

    def expirations(self, symbol):
        return [date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 14), date(2027, 1, 15)]

    def chain(self, symbol, expiration, strike_min=None, strike_max=None):
        self.calls.append(expiration.isoformat())
        return _od_rows(expiration.isoformat(), 26000.0)


def test_options_worker_spx_ndx_and_bank(col, monkeypatch, tmp_path) -> None:
    from trading_intel.memory.models import GreeksChain

    GreeksChain.__table__.create(col.factory.kw["bind"])
    live = {"ts": "2026-12-10T10:00:00", "SPX": {"spot": 5000.0, "iv": 0.2, "T_greeks": 0.0005, "step": 5,
            "rows": [{"k": 5000.0, "gex": 0.1, "gexV": 0.0, "cGEX": 0.2, "pGEX": 0.1, "cOI": 10, "pOI": 5,
                      "cIV": 0.2, "pIV": 0.2}]}}
    lp = tmp_path / "live.json"
    lp.write_text(json.dumps(live))
    monkeypatch.setattr(es, "LIVE", str(lp))
    monkeypatch.setattr(es.time, "sleep", lambda s: None)
    _clock(monkeypatch, datetime(2026, 12, 10, 10, 0, 0))
    w = es.OptionsWorker(col.factory, None)
    w.od = FakeOD()
    w.tick()
    out = w.snapshot()
    assert out["SPX"]["found"] and out["SPX"]["zero"]["call_wall"] == 5000.0
    n = out["NDX"]
    assert n["found"] and n["spot"] == 26000.0
    assert n["zero"]["call_wall"] == 26050.0 and n["zero"]["put_wall"] == 25950.0
    assert set(w.od.calls) == {"2026-12-10", "2026-12-11", "2026-12-14"}      # week pull: expiries to 7 days only
    with col.factory() as s:
        got = s.execute(select(GreeksChain)).scalars().all()
    assert {(g.expiry.isoformat(), g.cp) for g in got} == {("2026-12-10", "C"), ("2026-12-10", "P"),
                                                           ("2026-12-11", "C"), ("2026-12-11", "P")}  # ±5% only
    assert all(g.source == "od_min" and g.symbol == "NDX" and g.oi == 20 and g.volume == 7 for g in got)
    w.od.calls.clear()
    w.tick()                                                  # nothing due yet: no calls
    assert w.od.calls == []
    _clock(monkeypatch, datetime(2026, 12, 10, 17, 30))
    w.t_spx = 0
    w.tick()                                                  # after 16:16: the SPX file only, no NDX pulls
    assert w.od.calls == []


def test_write_carries_opt_and_basis(col) -> None:
    class W:
        def snapshot(self):
            return {"SPX": {"found": True, "spot": 7000.0}}

    col.worker = W()
    ts = datetime(2026, 12, 10, 10, 0)
    col.bars["ES"][ts] = {"symbol": "ES", "ts": ts, "close": 7005.0, "high": 7006.0, "low": 7004.0, "volume": 10,
                          "source": "schwab"}
    col.write(datetime(2026, 12, 10, 10, 1))
    js = json.load(open(es.OUT, encoding="utf-8"))
    assert js["opt"]["SPX"]["spot"] == 7000.0 and js["basis"]["ES"] == 5.0


def test_absorption_alert_writes_signal_and_survives_a_restart(col, monkeypatch) -> None:
    """2026-12-17: an absorption event -> one signals row + one Telegram send; after a restart it is shown, not re-sent."""
    sent = []

    class _TG:
        def send_message(self, text: str) -> bool:
            sent.append(text)
            return True

    col.tg = _TG()
    _clock(monkeypatch, datetime(2026, 12, 10, 11, 30))
    t = datetime(2026, 12, 10, 11, 21, 55)
    ev = {"kind": "confirmed", "symbol": "ES", "side": "low", "wall": 7199.0, "idx": 7130.0, "label": "Thu 17 Dec value low",
          "book": "value", "ext": 7199.0, "t_ext": t, "net": 2059, "share": 0.67, "vol_x": 1.8, "range_x": 0.9,
          "px": 7202.5, "ts": t, "invalid": 7198.0}
    col.alert(ev)
    for _ in range(50):
        if sent:
            break
        time.sleep(0.02)
    assert sent and "trapped" in sent[0] and "value low" in sent[0]
    with col.factory() as s:
        rows = s.execute(select(Signal)).scalars().all()
        assert [(r.symbol, r.signal_type) for r in rows] == [("ES", "wall_absorption")]
    again = es.Collector(col.factory)
    again.load_today()
    det = again.absorb["ES"]
    assert len(det.events) == 1 and det.seen == [("low", 7199.0)]
