"""Tests for the next-day call (trading_intel/strategies/next_day_call.py + scheduler/jobs/next_day_call.py page).
Created 2026-12-15. Pure: no DB."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from trading_intel.scheduler.jobs import next_day_call as job
from trading_intel.strategies import next_day_call as nd


def _days(n: int = 300, vix_last: float = 25.0, vix3m_last: float = 26.0, gex_last: float = -1e9,
          ts_spike: bool = False) -> list[dict]:
    out, px = [], 7000.0
    d0 = date(2025, 9, 1)
    for i in range(n):
        px *= 1 + 0.002 * math.sin(i / 7)
        out.append({"date": (d0 + timedelta(days=i)).isoformat(), "high": px * 1.005, "low": px * 0.995,
                    "close": px, "vix": 15 + 5 * math.sin(i / 11), "vix9d": 15.0, "vix3m": 20.0,
                    "vxn": 20 + 5 * math.sin(i / 11), "gex": 2e9 + 1e9 * math.sin(i / 5), "skew": 140.0})
    out[-1].update(vix=vix_last, vix9d=vix_last * 1.02, vix3m=vix3m_last, gex=gex_last)
    if ts_spike:
        out[-3].update(vix=27.0, vix3m=25.0)
    return out


def test_features_and_size_large_when_vol_high_and_gamma_low() -> None:
    f = nd.features(_days())
    assert f is not None and f["ivp"] > 67 and f["gexp"] < 5
    assert nd.size_read(f) == "Large"
    head, _ = nd.bring("Large", True)
    assert head == "Show up ready"


def test_quiet_read() -> None:
    days = _days(vix_last=10.5, vix3m_last=14.0, gex_last=4e9)
    f = nd.features(days)
    assert nd.size_read(f) == "Quiet"
    assert nd.bring("Quiet", False)[0] == "Trade small or skip"


def test_features_need_history() -> None:
    assert nd.features(_days(50)) is None


def test_capitulation_label_votes_up() -> None:
    days = _days(ts_spike=True, vix_last=24.0, vix3m_last=25.0)
    hi = max(x["high"] for x in days[-20:])
    days[-1].update(close=hi * 0.95, high=hi * 0.955, low=hi * 0.945)
    f = nd.features(days)
    assert nd.ladder(f) == "CAPITULATION"
    d = nd.direction("SPX", [], None, "CAPITULATION")
    assert d["lean"] == "up" and d["status"].startswith("hint")


def test_direction_ignores_no_edge_tells() -> None:
    d = nd.direction("SPX", [{"name": "Selling tail", "dir": "down"}], {"close_pct": 40, "close": 1, "vah": 2},
                     "TREND DOWN")
    assert d["lean"] == "none" and d["no_edge_tells"][0]["name"] == "Selling tail"
    d2 = nd.direction("SPX", [{"name": "High made last", "dir": "up"}, {"name": "Waterfall POCs (4 lower)"}],
                      None, "HOLD")
    assert d2["lean"] == "none"  # one up, one down -> no lean
    d3 = nd.direction("SPX", [], {"close_pct": 90, "close": 10, "vah": 9}, "HOLD")
    assert d3["lean"] == "up" and len(d3["votes"]) == 2


def _auction() -> dict:
    return {"basis": 65.5, "headline": "x", "levels": {"flips": {"book": 7021.0}, "call_wall": 7000.0,
                                                        "put_wall": 6800.0},
            "scenarios": {"line": {"lo": 6872.0, "hi": 6883.75}, "cap": {"lo": 7022.5, "hi": 7037.0},
                          "pivot": 6926.25, "flip_up": 7086.5, "list": [{"title": "Continuation", "if": "a",
                                                                         "then": "b"}]}}


def test_make_call_converts_levels_to_cash_and_sets_range() -> None:
    f = nd.features(_days())
    c = nd.make_call("SPX", f, _auction(), [], None)
    assert c["levels"]["line"] == [6806.5, 6818.2]
    assert c["levels"]["pivot"] == 6860.8
    assert c["size"] == "Large" and c["trend_odds"] == 40
    assert c["range_pts"] == round(f["close"] * 1.40 / 100)
    assert c["range_lo"] < f["close"] < c["range_hi"]


def _rth(day: date, path: list[float]) -> list[dict]:
    out = []
    t = datetime.combine(day, datetime.min.time()).replace(hour=9, minute=30)
    for i, p in enumerate(path):
        out.append({"ts": t + timedelta(minutes=15 * i), "open": p, "high": p + 2, "low": p - 2, "close": p})
    return out


def test_trend_day_and_grade() -> None:
    day = date(2026, 12, 16)
    up = _rth(day, [6900 + 4 * i for i in range(26)])
    assert nd.trend_day(up) is True
    chop = _rth(day, [6900 + (5 if i % 2 else -5) for i in range(26)])
    assert nd.trend_day(chop) is False
    f = nd.features(_days())
    c = nd.make_call("SPX", f, _auction(), [], None)
    c["close"] = 6890.0
    c["direction"]["lean"] = "up"
    g = nd.grade(c, up)
    assert g["dir_right"] is True and g["trend_day"] is True and g["up_day"] is True
    assert g["size_right"] in (True, False)
    t = nd.tally([g, None, g])
    assert t["n"] == 2 and t["dir_right"] == 2 and t["trend_hi_days"] == 2


def test_grade_empty_session() -> None:
    f = nd.features(_days())
    assert nd.grade(nd.make_call("SPX", f, None, [], None), []) is None


def test_page_renders_without_scripts() -> None:
    f = nd.features(_days())
    c = nd.make_call("SPX", f, _auction(), [], None)
    c["for_day"] = "2026-12-16"
    res = {"day": "2026-12-15", "for_day": "2026-12-16", "calls": {"SPX": c, "NDX": {"symbol": "NDX", "error": "no"}},
           "tally": {"SPX": {"n": 0}, "NDX": {"n": 0}}, "last_grade": {"SPX": None, "NDX": None}}
    h = job.page(res)
    assert "<script" not in h and "Show up ready" in h and "The line" in h and "no graded calls yet" in h


def test_next_session_skips_weekend_and_holiday() -> None:
    assert job.next_session(date(2026, 12, 18)) == date(2026, 12, 21)
    assert job.next_session(date(2026, 12, 24)) == date(2026, 12, 28)


def test_todays_bars_are_stored_before_the_call_is_made(monkeypatch):
    """2026-12-21: the bars came five minutes after the job, so every evening run failed."""
    from contextlib import nullcontext

    from trading_intel.memory import db
    from trading_intel.scheduler.jobs import next_day_call as job

    order = []
    monkeypatch.setattr(db, "make_session_factory", lambda st: lambda: nullcontext(None))
    monkeypatch.setattr(job, "bank_bars", lambda s, st: order.append("bars"))
    monkeypatch.setattr(job, "grade_open", lambda s, day, dry=False: order.append("grade") or [])
    monkeypatch.setattr(job, "make", lambda s, day, dry=False: order.append("call") or {"calls": {"SPX": {}}, "for_day": "x"})
    monkeypatch.setattr(job, "save", lambda res: None)
    assert job.main(["--no-telegram", "--date", "2026-12-21"]) == 0
    assert order == ["bars", "grade", "call"]
