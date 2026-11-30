"""The newest day's COR3M/COR10D/COR90D must not stay blank when Cboe's CSV lags (11/20 blank, 2026-11-22)."""
from datetime import date

from trading_intel.scheduler.jobs.beta_reset import fill_latest

D19, D20 = date(2026, 11, 19), date(2026, 11, 20)


def test_fills_only_the_missing_newest_day():
    cor = {"COR3M": {D19: 25.34}, "COR10D": {D19: 15.31, D20: 19.38}, "COR90D": {D19: 52.36}}
    calls = []

    def fetch(name, day):
        calls.append((name, day))
        return {"COR3M": 29.71, "COR90D": 61.0}[name]

    filled = fill_latest(cor, D20, fetch)
    assert filled == ["COR3M", "COR90D"]
    assert cor["COR3M"][D20] == 29.71 and cor["COR90D"][D20] == 61.0
    assert cor["COR10D"][D20] == 19.38          # CSV value kept, not re-fetched
    assert ("COR10D", D20) not in calls
    assert all(d == D20 for _, d in calls)      # never fills an older gap


def test_fetch_failure_leaves_blank_and_does_not_raise():
    cor = {"COR3M": {}, "COR10D": {}, "COR90D": {}}

    def boom(name, day):
        raise RuntimeError("403")

    assert fill_latest(cor, D20, boom) == []
    assert cor["COR3M"] == {}


def test_no_spx_day_is_a_no_op():
    assert fill_latest({}, None, lambda n, d: 1.0) == []
