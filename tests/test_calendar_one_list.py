"""2026-12-12 single-definition stage 0: ONE early-close / holiday calendar.

trading_intel.timeutils owns it; scripts/cvxmap/market_cal.py keeps a copy for the cockpit container (no
trading_intel there). This test keeps the two equal, and checks the half-day clock end to end: 0DTE time,
same-day settlement and the live feed's IV clock all stop at 13:00 on a half day.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

from trading_intel import timeutils as tu

CVX = Path(__file__).resolve().parents[1] / "scripts" / "cvxmap"


def _load(name: str):
    if str(CVX) not in sys.path:
        sys.path.insert(0, str(CVX))
    spec = importlib.util.spec_from_file_location(name, CVX / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_market_cal_equals_timeutils():
    mc = _load("market_cal")
    assert {d: tuple(v) for d, v in mc.EARLY_CLOSE.items()} == {d: tuple(v) for d, v in tu.EARLY_CLOSE.items()}
    assert {d.isoformat() for d in mc.HOLIDAYS} == {d for d in tu._US_MARKET_HOLIDAYS if d >= "2026-01-01"}


def test_close_flow_reexports_the_one_list():
    from trading_intel.etf_flows import close_flow

    assert close_flow.EARLY_CLOSE is tu.EARLY_CLOSE
    assert close_flow.session_close(dt.date(2026, 12, 24)) == dt.time(13, 0)


def test_tape_health_uses_the_one_list():
    from trading_intel.scheduler.jobs import tape_health

    assert tape_health.EARLY_CLOSE is tu.EARLY_CLOSE
    assert tape_health.rth_slots(dt.date(2026, 12, 24))[-1] == "12:30"
    assert tape_health.rth_slots(dt.date(2026, 12, 23))[-1] == "15:30"


def test_half_day_session_close_and_minutes():
    assert tu.session_close(dt.date(2026, 12, 24)) == dt.time(13, 0)
    assert tu.session_close(dt.date(2026, 12, 23)) == dt.time(16, 0)
    assert tu.minutes_to_close(dt.datetime(2026, 12, 24, 12, 0)) == 60
    assert tu.minutes_to_close(dt.datetime(2026, 12, 24, 14, 0)) == 1
    assert tu.minutes_to_close(dt.datetime(2026, 12, 23, 12, 0)) == 240


def test_half_day_0dte_years_and_settlement():
    d = dt.date(2026, 12, 24)
    y = tu.same_day_years(d, dt.datetime(2026, 12, 24, 11, 0))
    assert abs(y * tu._YEAR_S - 2 * 3600) < 1  # 11:00 -> 13:00, not -> 16:00
    assert tu.same_day_expired(d, dt.datetime(2026, 12, 24, 13, 15))
    assert not tu.same_day_expired(d, dt.datetime(2026, 12, 24, 13, 14))
    assert not tu.same_day_expired(dt.date(2026, 12, 23), dt.datetime(2026, 12, 23, 13, 15))
    # as-of read of an older half-day book: the 3.5-hour session, never below one hour
    assert abs(tu.same_day_years(d, dt.datetime(2026, 12, 26, 9, 0)) * tu._YEAR_S - 3.5 * 3600) < 1


def test_live_feed_iv_clock_stops_at_the_early_close():
    L = _load("cvx_live")
    assert L.expiry_min(dt.date(2026, 12, 24)) == 13 * 60
    assert L.expiry_min(dt.date(2026, 12, 23)) == 16 * 60


def test_vol_tab_straddle_clock():
    from trading_intel.scheduler.jobs import vol_tab

    assert abs(vol_tab.odte_years(dt.date(2026, 12, 23)) * 525600 - 390) < 1e-9
    assert abs(vol_tab.odte_years(dt.date(2026, 12, 24)) * 525600 - 210) < 1e-9
