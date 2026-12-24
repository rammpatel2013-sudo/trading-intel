"""One-read uses the one close (2026-12-23). Replay of 12/22 19:05: the morning auction file still held 12/21's 7,348.56."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.greeks import house_levels
from trading_intel.memory.models import Base, SdLevel
from trading_intel.memory.models_equity import EquityBar
from trading_intel.scheduler.jobs import one_read as job
from trading_intel.synthesis import one_read as orr
from trading_intel.synthesis import one_read_html as oh

EVE = datetime(2026, 12, 22, 19, 5)
OLD = {"ES": {"levels": {"asof": "2026-12-21", "spot": 7348.56, "call_wall": 7400.0, "sigma": 57.9}, "basis": 66.69}}
NEW = {"ES": {"levels": {"asof": "2026-12-22", "spot": 7316.91, "call_wall": 7400.0, "sigma": 62.4}, "basis": 69.34}}


@pytest.fixture
def s(tmp_path, monkeypatch) -> Session:
    e = create_engine("sqlite://")
    Base.metadata.create_all(e, tables=[EquityBar.__table__, SdLevel.__table__])
    monkeypatch.setattr(job, "DATA", tmp_path)
    (tmp_path / "auction_read.json").write_text(json.dumps({"markets": OLD}))
    with Session(e) as x:
        x.add(EquityBar(symbol="SPX", date=date(2026, 12, 21), close=7349.16))
        x.commit()
        yield x


def flip(monkeypatch, ts="2026-12-22T15:59", value=7318.72):
    monkeypatch.setattr(house_levels, "house_levels_at_close", lambda s, sym, day=None: {"flip": value, "spot": 7317.33, "ts": ts})


def fresh(monkeypatch, markets):
    from trading_intel.mcp import auction_tools

    monkeypatch.setattr(auction_tools, "auction_read", lambda s, cv, **k: {"markets": markets})


def test_1222_evening_reads_mixed_at_7318(s, monkeypatch):
    s.add(EquityBar(symbol="SPX", date=date(2026, 12, 22), close=7318.07))
    s.commit()
    flip(monkeypatch)
    fresh(monkeypatch, NEW)
    inp = job.collect(s, EVE)
    assert inp["spot"] == 7318.07 and inp["asof"] == "2026-12-22" and inp["basis"] == 69.34 and not inp["late"]
    d = orr.assemble(inp)
    assert d["bottom"]["title"] == "Mixed: respect both sides." and d["panels"][0]["short"] is True
    assert "close 7,318" in oh.render(d)


def test_close_missing_gives_no_headline_and_no_old_price(s, monkeypatch):
    flip(monkeypatch)
    fresh(monkeypatch, NEW)
    d = orr.assemble(job.collect(s, EVE))
    assert d["bottom"]["state"] == "nodata" and "newest is 12/21" in d["bottom"]["text"]
    page = oh.render(d)
    assert "close not in yet" in page and "7,349" not in page and "7,348" not in page and "Calm" not in page


def test_levels_of_another_day_are_left_out_and_named(s, monkeypatch):
    s.add(EquityBar(symbol="SPX", date=date(2026, 12, 22), close=7318.07))
    s.commit()
    flip(monkeypatch, ts="2026-12-21T15:59")
    fresh(monkeypatch, OLD)
    inp = job.collect(s, EVE)
    assert inp["auction"] == {} and inp["house"] is None and len(inp["late"]) == 2
    d = orr.assemble(inp)
    assert d["bottom"]["state"] == "nodata" and sum(c["what"] == "Not in yet" for c in d["conflicts"]) == 2


def test_next_morning_uses_the_0810_file_without_a_rebuild(s, monkeypatch):
    s.add(EquityBar(symbol="SPX", date=date(2026, 12, 22), close=7318.07))
    s.commit()
    (job.DATA / "auction_read.json").write_text(json.dumps({"markets": NEW}))
    flip(monkeypatch)
    from trading_intel.mcp import auction_tools

    monkeypatch.setattr(auction_tools, "auction_read", lambda *a, **k: pytest.fail("rebuilt"))
    inp = job.collect(s, datetime(2026, 12, 23, 8, 15))
    assert inp["asof"] == "2026-12-22" and inp["auction"] == NEW and inp["spot"] == 7318.07


def test_half_day_flip_is_read_before_1300(s):
    """12/24 closes at 13:00: later rows no longer hold that day's options."""
    for h, m, f in ((12, 59, 7300.0), (13, 5, 7250.0), (15, 59, 7200.0)):
        s.add(SdLevel(symbol="SPX", book="all", ts=datetime(2026, 12, 24, h, m), gamma_flip=f, spot=7310.0))
    s.commit()
    assert house_levels.house_levels_at_close(s, "SPX", day=date(2026, 12, 24))["flip"] == 7300.0
    assert house_levels.house_levels_at_close(s, "SPX")["flip"] == 7300.0
