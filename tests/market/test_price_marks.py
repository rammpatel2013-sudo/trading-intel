"""Pre-market / after-hours marks, all-time records, split repair (2026-12-23)."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from trading_intel.market import price_marks as M

ET = ZoneInfo("America/New_York")
TUE, EVE = date(2026, 12, 22), date(2026, 12, 24)        # 12/24 closes at 13:00


def bar(d, hh, mm, o, h, lo, c):
    return {"t": datetime(d.year, d.month, d.day, hh, mm, tzinfo=ET).timestamp() * 1000, "o": o, "h": h, "l": lo, "c": c}


def test_ext_marks_windows_and_half_day():
    bars = [bar(TUE, 3, 59, 1, 1, 1, 1), bar(TUE, 4, 0, 10, 11, 9.5, 10), bar(TUE, 9, 29, 10, 10.5, 9.9, 10),
            bar(TUE, 9, 30, 50, 50, 50, 50), bar(TUE, 16, 0, 12, 13, 12, 12.5), bar(TUE, 20, 0, 99, 99, 99, 99),
            bar(EVE, 13, 0, 20, 21, 19, 20), bar(EVE, 12, 59, 70, 70, 70, 70)]
    got = M.ext_marks(bars, [TUE, EVE])
    assert got[TUE] == {"px_pre_high": 11, "px_pre_low": 9.5, "px_post_high": 13, "px_post_low": 12}
    assert got[EVE] == {"px_pre_high": None, "px_pre_low": None, "px_post_high": 21, "px_post_low": 19}
    assert M.evening_end(TUE).hour == 20 and M.evening_end(EVE).hour == 17


def test_a_stray_print_inside_a_minute_is_not_a_high():
    got = M.ext_marks([bar(TUE, 17, 0, 10, 40, 1, 10.2)], [TUE])[TUE]
    assert got["px_post_high"] == 10.2 and got["px_post_low"] == 10


def test_records_and_their_days():
    r = M.records([(date(2020, 1, 6), 5, 6, 4, 5), (date(2026, 10, 6), 9, 12, 8, 10), (TUE, 9, 11, 9, 11)])
    assert (r["px_ath"], r["px_ath_on"]) == (12, date(2026, 10, 6)) and (r["px_ath_close"], r["px_ath_close_on"]) == (11, TUE)
    assert (r["px_atl"], r["px_atl_close"], r["px_hist_from"]) == (4, 5, date(2020, 1, 6))


def test_records_ignore_a_bad_tick_and_stay_blank_on_a_broken_scale():
    r = M.records([(date(2007, 10, 22), 11, 999.99, 10, 10.98), (TUE, 9, 12, 9, 11)])         # EXEL as stored
    assert r["px_ath"] == 12
    assert M.records([(date(2026, 11, 11), 928, 1011, 920, 977.69), (date(2026, 11, 12), 110.92, 119, 108, 117)]) is None   # SNDK
    assert M.records([]) is None


D = [date(2026, 11, d) for d in (9, 10, 11, 12)]
OLD = {D[0]: (D[0], 860, 900, 850, 880), D[1]: (D[1], 870, 915, 826, 860), D[2]: (D[2], 928, 1011, 920, 978),
       D[3]: (D[3], 111, 119, 108, 117)}


def test_restate_only_when_the_vendor_is_cleaner_and_agrees_today():
    adj = {d: (d, *(x / 9 for x in b[1:])) if d < D[3] else b for d, b in OLD.items()}
    assert M.restate(OLD, adj) == (D[:3], "split")
    assert M.restate(OLD, OLD) == ([], "same")                                  # a real move stays
    assert M.restate(OLD, {**adj, D[3]: (D[3], 50, 50, 50, 50)})[1] == "the newest day differs"
    assert M.restate(OLD, {d: b for d, b in adj.items() if d > D[0]})[1] == "vendor history is shorter"
    jump = {**OLD, D[0]: (D[0], 1, 1, 1, 1)}
    assert M.restate(OLD, jump)[1] == "the vendor's history is no cleaner"
    assert M.restate({}, adj)[0] == []


@pytest.mark.parametrize(("ratio", "hit"), [(0.5, True), (2 / 3, True), (0.9, False), (1.5, True), (1.2, False)])
def test_steps(ratio, hit):
    assert bool(M.steps([(D[0], 100, 100, 100, 100), (D[1], 100 * ratio, 100, 100, 100)])) is hit
