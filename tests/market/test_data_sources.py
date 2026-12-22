"""data_sources (2026-12-21): the list of places live volume comes from, and the live marks on it."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market import data_sources as ds
from trading_intel.memory.models import DataSource

NOW = datetime(2026, 12, 22, 10, 30)


@pytest.fixture
def s():
    eng = create_engine("sqlite://")
    DataSource.__table__.create(eng)
    with Session(eng) as x:
        yield x


def test_order_is_convex_then_day_volume_then_optionsdata():
    r = ds.registry(ds.LIVE_VOLUME)
    assert [x["source"] for x in r[:3]] == ["convex", "convex day_volume", "optionsdata"]
    assert [x["rank"] for x in r] == list(range(1, len(r) + 1)) and len({x["source"] for x in r}) == len(r)
    for x in r:                                    # fits the columns of 0119
        for f, n in (("source", 24), ("field", 80), ("covers", 120), ("refresh", 24), ("stored_in", 120), ("role", 16), ("note", 200)):
            assert len(x[f]) <= n, (x["source"], f)


def test_live_marks(s):
    live = {"ts": "2026-12-22T10:29:05", "SPX": {"vol_src": {"convex": 82.0, "convex day_volume": 18.0, "optionsdata": 0.0}}}
    od = {"generated": "2026-12-22T10:29:40", "SPX": {"rows": [1]}}
    assert ds.mark_live_volume(s, live, od, NOW) == 3
    got = {x["source"]: x for x in ds.get_data_sources(s)["sources"]}
    assert got["convex day_volume"]["share_of_spx_0dte_volume_pct"] == 18.0
    assert got["optionsdata"]["last_ok"] == "2026-12-22T10:30" and got["schwab chain"]["last_ok"] is None
    later = NOW + timedelta(hours=1)               # both files stopped: nothing is marked healthy, old marks stay
    assert ds.mark_live_volume(s, live, od, later) == 0
    assert {x["source"]: x for x in ds.get_data_sources(s)["sources"]}["convex"]["last_ok"] == "2026-12-22T10:30"
    assert ds.sync(s, later) == len(ds.registry())


def test_empty_table_answers_from_the_code_list(s):
    assert ds.get_data_sources(s)["from"].startswith("code list")
