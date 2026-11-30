"""McElligott round 2, Q2 (2026-11-30): vol-control read computed from closes."""
from __future__ import annotations

from datetime import date, timedelta

from trading_intel.flows import cta
from trading_intel.flows import vol_control_read as vc
from trading_intel.timeutils import is_trading_session


def _series(n: int, shocks: dict[int, float] | None = None):
    """n sessions ending Fri 2026-11-27; +-0.4% days, with the given moves ``k`` sessions before the end."""
    days, d = [], date(2026, 11, 27)
    while len(days) < n:
        if is_trading_session(d):
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()
    closes, p = [], 6000.0
    for i in range(n):
        move = (shocks or {}).get(n - 1 - i, 0.004 if i % 2 else -0.004)
        p *= 1.0 + move
        closes.append(p)
    return days, closes


def test_up_shock_cuts_exposure_like_a_down_shock():
    d, c = _series(400)
    base = vc.read(d, c)
    d1, up = _series(400, {2: 0.046})
    d2, dn = _series(400, {2: -0.046})
    e_up, e_dn = vc.read(d1, up)["exposure_now"], vc.read(d2, dn)["exposure_now"]
    assert e_up < base["exposure_now"] and abs(e_up - e_dn) < 0.05 and e_dn < 0.5 * base["exposure_now"]
    assert base["one_shock_day"]["flow_usd"] < 0 and base["one_shock_day"]["same_for_up_and_down"]


def test_roll_off_dates_and_notes():
    d, c = _series(400, {5: -0.0377, 4: 0.0462})
    r = vc.read(d, c)
    assert [b["sessions_ago"] for b in r["big_days"]] == [5, 4]
    late = r["big_days"][1]
    assert late["leaves_1m"] == vc.sessions_after(d[-1], 17).isoformat() == r["last_big_day_leaves_1m"]
    assert any("UP days" in n for n in r["notes"]) and r["rv21_pctile"] > 90
    # calm month: exposure climbs back once the shocks leave, not before
    path = r["calm_month"]["path"]
    assert path[-1]["exposure"] > path[0]["exposure"] and r["calm_month"]["end_flow_usd"] > 0
    assert r["calm_month"]["first_meaningful_buy"] is not None


def test_sessions_after_skips_weekend_and_holiday():
    assert vc.sessions_after(date(2026, 11, 25), 1) == date(2026, 11, 27)   # Thanksgiving closed
    assert vc.sessions_after(date(2026, 11, 27), 1) == date(2026, 11, 30)


def test_cta_score_100_and_key_moves():
    p, c = 6000.0, []
    for i in range(300):
        p *= 1.001 + (0.004 if i % 2 else -0.004)
        c.append(p)
    m = cta.model(c)
    assert m["score_100"] == round(m["score"] * 100, 1)
    assert [k["move_pct"] for k in m["key_moves"]] == [-4.0, -2.0, 2.0, 4.0]
