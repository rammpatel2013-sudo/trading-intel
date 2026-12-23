"""D18 price names (2026-12-12): trading_intel/market/prices.py - live pick, calculated live, header order, marks."""

from __future__ import annotations

from datetime import date, datetime

from trading_intel.market import prices as P

NOW = 1_000_000.0
D = date(2026, 12, 11)   # a Friday session


def test_freshest_fresh_source_wins_and_ties_go_to_schwab():
    o = P.pick_live([{"src": "schwab", "px": 6800.0, "at": NOW - 5}, {"src": "cvforge", "px": 6801.0, "at": NOW - 1}],
                    NOW)
    assert o == {"px": 6801.0, "src": "cvforge", "age": 1.0, "fresh": True}
    o = P.pick_live([{"src": "cvforge", "px": 6801.0, "at": NOW - 1}, {"src": "schwab", "px": 6800.0, "at": NOW - 1}],
                    NOW)
    assert o["src"] == "schwab"


def test_nothing_fresh_returns_newest_marked_stale():
    o = P.pick_live([{"src": "schwab", "px": 6800.0, "at": NOW - 500}, {"src": "od", "px": 6799.0, "at": NOW - 300}],
                    NOW)
    assert o["fresh"] is False and o["src"] == "od" and o["age"] == 300.0
    assert P.pick_live([], NOW) == {"px": None, "src": None, "age": None, "fresh": False}
    assert P.pick_live([{"src": "schwab", "px": 0, "at": NOW}], NOW)["px"] is None


def test_calculated_live_is_last_close_times_futures_move():
    assert P.calculated_live(6800.0, 6868.0, 6850.0) == round(6800 * 6868 / 6850, 4)
    assert P.calculated_live(None, 6868.0, 6850.0) is None
    assert P.calculated_live(6800.0, 6868.0, 0) is None


def test_header_order_live_then_calculated_then_closes():
    live = {"px": 6810.0, "src": "schwab", "age": 1.0, "fresh": True}
    stale = {**live, "fresh": False}
    calc = {"px": 6820.0, "src": "last close x ES move", "age": 2.0}
    assert P.header_price(live, calc, None, 6800.0)["name"] == "live"
    assert P.header_price(stale, calc, None, 6800.0)["name"] == "calculated_live"
    h = P.header_price(stale, None, 6805.0, 6800.0)
    assert h["name"] == "todays_close" and h["px"] == 6805.0
    h = P.header_price(stale, None, None, 6800.0)
    assert h["name"] == "last_close" and h["label"] == P.LABELS["last_close"]


def test_windows_night_starts_18_the_evening_before():
    w = P.windows(D)
    assert w.night == (datetime(2026, 12, 10, 18, 0), datetime(2026, 12, 11, 9, 30))
    assert w.rth == (datetime(2026, 12, 11, 9, 30), datetime(2026, 12, 11, 16, 0))
    assert w.whole[0] == w.night[0] and w.whole[1] == w.rth[1]


def test_day_marks_day_high_low_is_night_plus_rth_and_night_takes_the_gap_off():
    own = [(datetime(2026, 12, 11, 9, 30), 6800, 6805, 6795, 6802),
           (datetime(2026, 12, 11, 15, 59), 6802, 6820, 6801, 6815)]
    fut = [(datetime(2026, 12, 10, 20, 0), 6850, 6870, 6840, 6860)]   # ES, 50 over cash
    m = P.day_marks(own, D, fut_bars=fut, gap=50.0, has_premarket=False)
    assert m["open"] == 6800 and m["rth_high"] == 6820 and m["rth_low"] == 6795
    assert m["night_high"] == 6820.0 and m["night_low"] == 6790.0
    assert m["day_high"] == 6820 and m["day_low"] == 6790.0
    assert m["pre_high"] is None


def test_day_marks_without_futures_has_no_night():
    own = [(datetime(2026, 12, 11, 4, 5), 600, 601, 599, 600), (datetime(2026, 12, 11, 10, 0), 600, 603, 600, 602)]
    m = P.day_marks(own, D)
    assert m["night_high"] is None and m["pre_low"] == 599 and m["day_low"] == 599 and m["day_high"] == 603


def test_price_at_takes_last_bar_before():
    bars = [(datetime(2026, 12, 11, 15, 58), 0, 0, 0, 1.0), (datetime(2026, 12, 11, 15, 59), 0, 0, 0, 2.0),
            (datetime(2026, 12, 11, 16, 0), 0, 0, 0, 3.0)]
    assert P.price_at(bars, datetime(2026, 12, 11, 16, 0)) == 2.0
    assert P.price_at([], datetime(2026, 12, 11, 16, 0)) is None


def test_futures_front_rolls_eight_days_before_expiry():
    assert P.futures_front("ES", date(2026, 12, 9)) == "/ESZ26"
    assert P.futures_front("ES", date(2026, 12, 12)) == "/ESH27"
    assert P.futures_front("NQ", date(2027, 1, 4)) == "/NQH27"
    assert P.futures_front("ES", date(2027, 3, 12)) == "/ESM27"


def test_every_name_has_a_label_and_px_columns_match_marks():
    assert set(P.NAMES) <= set(P.LABELS)
    m = P.day_marks([], D)
    assert set(P.PX_COLUMNS.values()) == set(m)


# ── one close (2026-12-22) ──
def _bars(*rows):
    from datetime import date as D

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory.models_equity import EquityBar

    e = create_engine("sqlite://")
    EquityBar.__table__.create(e)
    s = Session(e)
    s.add_all([EquityBar(symbol=a, date=D.fromisoformat(d), close=c, close_src=x) for a, d, c, x in rows])
    s.commit()
    return s


def test_finished_session_needs_ten_minutes_after_the_bell():
    from datetime import date, datetime

    assert P.finished_session(datetime(2026, 12, 22, 16, 9)) == date(2026, 12, 21)
    assert P.finished_session(datetime(2026, 12, 22, 16, 10)) == date(2026, 12, 22)
    assert P.finished_session(datetime(2026, 12, 24, 13, 10)) == date(2026, 12, 24)      # half day
    assert P.finished_session(datetime(2026, 12, 27, 12, 0)) == date(2026, 12, 24)       # Sunday after Christmas


def test_a_missing_close_is_none_with_the_reason_never_the_day_before():
    """12/22 evening: SPX had no 12/22 bar and pages showed 12/21's 7,349.16 as today's price."""
    from datetime import datetime

    s = _bars(("SPX", "2026-12-21", 7349.16, None), ("NDX", "2026-12-22", 27520.4, "schwab"))
    now = datetime(2026, 12, 22, 19, 5)
    c = P.latest_close(s, "SPX", now)
    assert c["value"] is None and c["why"] == "no SPX close stored for 12/22 (newest is 12/21)"
    n = P.latest_close(s, "NDX", now)
    assert n["value"] == 27520.4 and n["final"] is False and n["source"] == "equity_bars/schwab"


def test_a_close_series_ends_on_the_asked_day_or_says_why():
    from datetime import date

    s = _bars(("SPX", "2026-12-18", 7301.33, None), ("SPX", "2026-12-21", 7349.16, None))
    assert [v for _, v in P.closes(s, "SPX", 5, date(2026, 12, 21))["rows"]] == [7301.33, 7349.16]
    r = P.closes(s, "SPX", 5, date(2026, 12, 22))
    assert r["rows"] == [] and "newest is 12/21" in r["why"]


def test_last_close_and_todays_close_without_a_day_mean_today(monkeypatch):
    from datetime import datetime

    from trading_intel import timeutils

    s = _bars(("SPX", "2026-12-21", 7349.16, None), ("SPX", "2026-12-22", 7318.07, None))
    monkeypatch.setattr(timeutils, "eastern_now", lambda: datetime(2026, 12, 22, 19, 5))
    assert P.price(s, "SPX", "last_close")["value"] == 7349.16
    assert P.price(s, "SPX", "todays_close")["value"] == 7318.07
    monkeypatch.setattr(timeutils, "eastern_now", lambda: datetime(2026, 12, 23, 10, 0))
    assert P.price(s, "SPX", "todays_close")["value"] is None
    assert P.price(s, "SPX", "last_close")["value"] == 7318.07
