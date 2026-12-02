"""mcp/skew_board_tools.py labels (0088 skew board, 2026-12-02)."""

from datetime import date, timedelta

from trading_intel.mcp import skew_board_tools as T


def _hist(n=40, **last):
    d0 = date(2026, 10, 1)
    h = [{"date": d0 + timedelta(days=i), "skew25": 0.05, "skew_rank": 0.5, "ret5": 0.0, "tc_c512_d": 1,
          "close": 100.0, "tc_hi20": 101.0} for i in range(n)]
    h[-1].update(last)
    return h


def test_panic_and_turn():
    h = _hist()
    h[-3].update(skew_rank=0.995, ret5=-0.2, tc_c512_d=-1)       # HOOD 11/20 shape
    h[-2].update(tc_c512_d=-1)
    r = T.reads(h)
    assert r["panic_on"] == h[-3]["date"] and not r["panic"] and r["panic_turn"]
    h[-1]["tc_c512_d"] = -1
    assert not T.reads(h)["panic_turn"]
    assert T.reads(_hist(skew_rank=1.0, ret5=-0.16))["panic"]


def test_divergence_needs_drop_and_skew_toward_calls():
    h = _hist(close=85.0, tc_hi20=100.0)
    for i, x in enumerate(h):
        x["skew25"] = 0.05 + 0.0005 * (i % 3)
    h[-1]["skew25"] = 0.0                                          # big move toward calls
    assert T.reads(h)["divergence"]
    h[-1]["close"] = 99.0                                          # not 10% off the high
    assert not T.reads(h)["divergence"]
    assert T.reads([]) == {"panic": False, "panic_turn": False, "divergence": False, "panic_on": None}


def test_cloud_word():
    assert T.cloud_word(1) == "up" and T.cloud_word(-1) == "down" and T.cloud_word(0) == "inside"
    assert T.cloud_word(None) is None
