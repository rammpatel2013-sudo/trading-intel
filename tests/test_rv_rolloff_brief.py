"""RV roll-off calendar for the daily brief (2026-12-02)."""
from datetime import date, timedelta

from trading_intel.synthesis.rv_rolloff_brief import build_rv_rolloff, rv_rolloff_html
from trading_intel.timeutils import is_trading_session


def _series(n: int, shock_at: int, shock: float, end: date) -> list[tuple[date, float]]:
    days: list[date] = []
    d = end
    while len(days) < n:
        if is_trading_session(d):
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()
    px, out = 100.0, []
    for i, day in enumerate(days):
        if i == shock_at:
            px *= 1 + shock
        elif i > 0:
            px *= 1.001 if i % 2 else 0.999
        out.append((day, px))
    return out


def test_big_day_leaves_on_the_right_session_and_rv_drops():
    s = _series(40, shock_at=40 - 18, shock=-0.045, end=date(2026, 12, 1))
    rv = build_rv_rolloff(s, vix=10.0)
    assert rv is not None
    ev21 = [e for e in rv["events"] if e["window"] == 21]
    assert len(ev21) == 1
    e = ev21[0]
    assert e["day_out"] == s[40 - 18][0].isoformat()
    # the shock is the 4th-oldest return in the 21-session window -> leaves on the 4th session
    assert e["date"] == "2026-12-07"
    assert e["rv_after"] < e["rv_before"] / 3
    assert round(e["move_pct"], 1) == -4.5
    assert rv["vix_cross"] == "2026-12-07"
    assert rv["rv_now"][21] > 10


def test_calm_tape_has_no_events_and_renders_plain_line():
    s = _series(40, shock_at=-1, shock=0.0, end=date(2026, 12, 1))
    rv = build_rv_rolloff(s, vix=15.0)
    assert rv is not None and rv["events"] == [] and rv["headline"] is None
    html = rv_rolloff_html({"rv_rolloff": rv})
    assert "No big day" in html and "<svg" in html


def test_render_has_table_and_chart():
    s = _series(40, shock_at=40 - 18, shock=-0.045, end=date(2026, 12, 1))
    html = rv_rolloff_html({"rv_rolloff": build_rv_rolloff(s, vix=20.0)})
    assert "Realized-vol roll-off calendar" in html and "Mon Dec 07" in html and "<polyline" in html


def test_short_series_and_empty_ctx():
    assert build_rv_rolloff([(date(2026, 12, 1), 100.0)] * 5) is None
    assert rv_rolloff_html({}) == ""
