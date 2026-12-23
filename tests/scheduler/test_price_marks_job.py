"""jobs/price_marks against a small database, a vendor that is down, and the start slots (2026-12-23)."""
import importlib.util
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.market import prices as P
from trading_intel.memory.models_compass import CompassDaily as C
from trading_intel.memory.models_equity import EquityBar, EquityBarWeekOld, EquityProfile
from trading_intel.scheduler.jobs import foundation_heal as fh
from trading_intel.scheduler.jobs import price_marks as J

ET = ZoneInfo("America/New_York")
MON, TUE = date(2026, 12, 21), date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 20, 10)


class NoWait:
    def wait(self):
        return None


@pytest.fixture()
def s():
    eng = create_engine("sqlite://")
    for t in (EquityBar, EquityBarWeekOld, EquityProfile, C):
        t.__table__.create(eng)
    with Session(eng) as x:
        yield x


def add(s, sym, rows, compass=(TUE,)):
    for d, o, h, lo, c in rows:
        s.add(EquityBar(symbol=sym, date=d, open=o, high=h, low=lo, close=c, volume=10))
    for d in compass:
        s.add(C(symbol=sym, date=d))
    s.commit()


def minute(d, hh, mm, px):
    return {"t": datetime(d.year, d.month, d.day, hh, mm, tzinfo=ET).timestamp() * 1000, "o": px, "h": px, "l": px, "c": px}


def test_evenings():
    assert J.finished_evenings(NOW, 2) == [MON, TUE]
    assert J.finished_evenings(datetime(2026, 12, 22, 19, 59), 1) == [MON]
    assert J.finished_evenings(datetime(2026, 12, 26, 1, 30), 1) == [date(2026, 12, 24)]


def test_records_use_old_weeks_on_todays_scale(s):
    add(s, "ABC", [(MON, 10, 11, 9, 10), (TUE, 10, 12, 10, 11)])
    s.add(EquityBarWeekOld(symbol="ABC", week=date(2021, 1, 4), open=50, high=60, low=40, close=50))
    s.add(EquityProfile(symbol="ABC", hist_ref_date=MON, hist_ref_close=20.0))        # a 2-for-1 since it was pulled
    add(s, "SNDX", [(MON, 900, 1000, 900, 977), (TUE, 110, 119, 108, 117)])
    out = J.save_records(s, TUE)
    assert out["names"] == 2 and out["blank_price_scale_broken"] == ["SNDX"]
    card = P.day_card(s, "abc", TUE)
    assert card["ath"]["value"] == 30 and card["ath"]["on"] == date(2021, 1, 4) and card["ath"]["since"] == date(2021, 1, 4)
    assert card["atl"]["value"] == 9 and card["ath_close"]["value"] == 25
    assert card["open"] == {**card["open"], "value": 10.0, "source": "equity_bars"} and card["rth_high"]["value"] == 12
    assert card["post_high"]["value"] is None and card["post_high"]["why"] == "not pulled yet"
    assert P.day_card(s, "SNDX", TUE)["ath"]["why"] == "not stored"


def test_ext_fills_what_is_missing_once(s):
    add(s, "ABC", [(TUE, 10, 12, 10, 11)], compass=(MON, TUE))
    add(s, "QUIET", [(TUE, 5, 5, 5, 5)])
    add(s, "SPX", [(TUE, 7000, 7100, 6900, 7050)])
    asked = []

    def minutes(sym, a, b):
        asked.append((sym, a, b))
        if sym == "SPY":
            return [minute(a, 19, 50, 700)]
        return [minute(TUE, 8, 0, 10.5), minute(TUE, 18, 0, 13)] if sym == "ABC" else []

    out = J.save_ext(s, minutes, [MON, TUE], pacer=NoWait())
    assert out["name_days"] == 3 and out["with_trades"] == 1 and not any(x[0] == "SPX" for x in asked)
    r = s.get(C, ("ABC", TUE))
    s.refresh(r)
    assert (r.px_pre_high, r.px_post_high, r.px_ext_src) == (10.5, 13, "cvforge_mas")
    assert P.day_card(s, "QUIET", TUE)["pre_low"]["why"] == "nobody traded then"
    assert J.save_ext(s, minutes, [MON, TUE], pacer=NoWait())["wanted"] == 0


def test_an_evening_the_vendor_does_not_serve_yet_is_left_for_the_next_start(s):
    add(s, "ABC", [(TUE, 10, 12, 10, 11)])
    out = J.save_ext(s, lambda *_: [minute(TUE, 17, 5, 700)], [TUE], pacer=NoWait())
    assert out["served"] == [] and s.get(C, ("ABC", TUE)).px_ext_src is None


def test_a_split_is_carried_back_with_a_copy_and_can_be_undone(s, tmp_path):
    days = [date(2026, 12, 17), date(2026, 12, 18), MON, TUE]
    add(s, "SPLT", [(d, 900, 910, 890, 900) for d in days[:3]] + [(TUE, 100, 101, 99, 100)])
    add(s, "CRASH", [(MON, 50, 50, 50, 50), (TUE, 10, 10, 10, 10)])
    add(s, "CALM", [(MON, 50, 50, 50, 50), (TUE, 51, 51, 51, 51)])
    vend = {"SPLT": pd.DataFrame([{"date": pd.Timestamp(d), "open": 100, "high": 101, "low": 99, "close": 100, "volume": 90} for d in days]),
            "CRASH": pd.DataFrame([{"date": pd.Timestamp(d), "open": p, "high": p, "low": p, "close": p, "volume": 1}
                                   for d, p in ((MON, 50), (TUE, 10))])}
    out = J.fix_splits(s, lambda sym, first: vend[sym], MON, pacer=NoWait(), keep_dir=tmp_path)
    assert out == {"checked": 2, "fixed": {"SPLT": 3}, "real_moves": 1, "not_fixed": {}}
    s.expire_all()
    b = s.get(EquityBar, ("SPLT", MON))
    assert (b.close, b.volume) == (100, 90) and s.get(EquityBar, ("CRASH", MON)).close == 50
    assert J.restore_splits(s, next(tmp_path.glob("splits_*.gz"))) == 3
    s.expire_all()
    assert s.get(EquityBar, ("SPLT", MON)).close == 900


def test_a_vendor_that_is_down_costs_only_its_own_step(s):
    add(s, "ABC", [(MON, 10, 11, 9, 10), (TUE, 10, 12, 10, 11)])

    class Down:
        def aggs(self, *a, **k):
            raise RuntimeError("502")

        fmp = aggs

    out = J.run(s, Down(), now=NOW, pacer=NoWait())
    assert out["records"]["names"] == 1 and [e.split(":")[0] for e in out["errors"]] == ["ext"]
    with pytest.raises(ConnectionError):
        list(J.pull(lambda x: 1 / 0, list(range(100)), NoWait()))


def _feed():
    p = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "price_feed.py"
    spec = importlib.util.spec_from_file_location("price_feed_marks", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def test_the_price_owner_starts_it_once_per_slot():
    F = _feed()  # noqa: N806
    assert F.marks_slot(NOW) == "2026-12-22 20:10" and F.marks_slot(NOW + timedelta(minutes=20)) is None
    assert F.marks_slot(datetime(2026, 12, 26, 1, 35)) is None                 # the night after Christmas Day
    assert F.marks_slot(datetime(2026, 12, 19, 1, 35)) == "2026-12-19 01:30"      # Friday's evening
    ran = []

    class Proc:
        def __init__(self, cmd, cwd):
            ran.append(cmd)

        def poll(self):
            return 0

    m = F.Marks(Proc)
    assert m.tick(NOW) and not m.tick(NOW + timedelta(minutes=1)) and ran[0][-1] == "price_marks"


def test_stream_rows_one_field_off_are_recognised():
    ts = datetime(2026, 12, 22, 9, 30)
    assert fh.shifted(ts, 150.0, 727.84, 728.73) and not fh.shifted(ts, 728.9, 728.73, 1594409.0)
    assert not fh.shifted(ts, 150.0, 151.0, 5000.0)                              # a $150 share with real volume


def test_stream_repair_puts_the_fields_back(monkeypatch):
    from trading_intel.memory.models_flow import Bars1m
    from trading_intel.scheduler.jobs import compass

    eng = create_engine("sqlite://")
    Bars1m.__table__.create(eng)
    days = []
    monkeypatch.setattr(compass, "run_auction", lambda s, d, names: days.append(d))
    monkeypatch.setattr(fh, "eastern_now", lambda: datetime(2026, 12, 23, 10, 0, tzinfo=ET))
    with Session(eng) as x:
        x.add(Bars1m(symbol="SPY", ts=datetime(2026, 12, 22, 9, 30), source="schwab", open=150, high=728.9, low=728.96,
                     close=727.84, volume=728.73))
        x.commit()
        assert fh.heal_stream(x, 2) == {"rows": {"SPY": 1}, "auction_days": 2} and days == [MON, TUE]
        b = x.execute(select(Bars1m)).scalar_one()
        assert (b.open, b.high, b.low, b.close, b.volume) == (728.9, 728.96, 727.84, 728.73, None)
        assert fh.heal_stream(x, 2)["rows"] == {}
