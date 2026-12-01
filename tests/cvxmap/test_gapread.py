"""gapread (2026-11-04): ATM straddle by parity, straddle IV inversion, gap summary."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import gapread  # noqa: E402


def _px(F, K, T, s):
    return gapread._straddle_px(F, K, T, s)


def test_straddle_iv_round_trip():
    T = gapread.years_to_settle("2026-11-04T09:30:03", "2026-11-04")
    px = _px(7600.0, 7600.0, T, 0.15)
    assert abs(gapread.straddle_iv(px, 7600.0, 7600.0, T) - 0.15) < 1e-4


def test_atm_by_parity_not_by_stale_spot():
    # 09:30 pull: index spot still says the prior close (7568), the options say ~7600
    T = gapread.years_to_settle("2026-11-04T09:30:03", "2026-11-04")
    book = {}
    for k in range(7500, 7705, 5):
        c = gapread._straddle_px(7600.0, k, T, 0.14) - max(k - 7600.0, 0) - max(7600.0 - k, 0)
        cm = max(7600.0 - k, 0) + c / 2
        pm = max(k - 7600.0, 0) + c / 2
        book[float(k)] = ({"bid_price": cm - 0.1, "ask_price": cm + 0.1}, {"bid_price": pm - 0.1, "ask_price": pm + 0.1})
    r = gapread.atm_straddle(book, "2026-11-04T09:30:03", "2026-11-04", near=7568.0)
    assert r["k"] == 7600.0
    assert abs(r["F"] - 7600.0) < 0.5


def test_one_sided_quotes_skipped():
    book = {7600.0: ({"bid_price": 0, "ask_price": 10}, {"bid_price": 9, "ask_price": 11})}
    assert gapread.atm_straddle(book, "2026-11-04T09:30:03", "2026-11-04") is None


def test_summary_and_bucket():
    g = {"prev_close": 7568.47, "on": {"straddle": 40.0, "iv": 0.12}, "am": {"straddle": 36.0, "iv": 0.13}}
    s = gapread.summarize(g, 7588.47, close_px=7608.47, high=7620.0, low=7580.0)
    assert s["gap"] == 20.0 and s["gap_pct_on"] == 50.0
    assert s["am_on_ratio"] == 0.9 and s["iv_chg"] == 1.0
    assert math.isclose(s["used_pct"], 55.6, abs_tol=0.05)
    assert gapread.gap_bucket(s["gap_pct_on"]).startswith("medium")
    assert gapread.gap_bucket(None) == "no data"


def _book(F, T, ks, stale=None):
    book = {}
    for k in ks:
        c = gapread._straddle_px(F, k, T, 0.14) - abs(k - F)
        cm, pm = max(F - k, 0) + c / 2, max(k - F, 0) + c / 2
        book[float(k)] = ({"bid_price": cm - 0.1, "ask_price": cm + 0.1}, {"bid_price": pm - 0.1, "ask_price": pm + 0.1})
    if stale is not None:   # one far strike with stale mids that happen to be equal (looks "closest" by mids)
        book[float(stale)] = ({"bid_price": 99.0, "ask_price": 101.0}, {"bid_price": 99.0, "ask_price": 101.0})
    return book


def test_am_by_forward_ignores_one_stale_strike_20261201():
    # 0u #2: the mids-closest rule picked a stale far strike (11/23 200.75 vs ~79); the forward rule does not
    T = gapread.years_to_settle("2026-11-23T09:31:03", "2026-11-23")
    book = _book(7602.0, T, range(7550, 7655, 5), stale=7680)
    old = gapread.atm_straddle(book, "2026-11-23T09:31:03", "2026-11-23", near=7600.0)
    new = gapread.atm_straddle(book, "2026-11-23T09:31:03", "2026-11-23", near=7600.0, by_forward=True)
    assert old["k"] == 7680.0 and old["straddle"] == 200.0
    assert new["k"] == 7600.0 and new["straddle"] < 100


def test_am_read_starts_0931():
    assert gapread.AM_FROM == "09:31"
    assert gapread.am_read({}, "2026-11-23", "2026-11-23T09:30:40", lambda h: h) is None


def test_backfill_patches_only_am_columns(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import am_straddle_backfill as bf

    row = {"date": "2026-11-23", "open": "7600", "close": "7620", "high": "7640", "low": "7590", "prev_close": "7580",
           "on_straddle": "80", "on_iv": "0.15", "am_straddle": "200.75", "am_iv": "0.5", "cone0_med": "7610"}
    new = bf.patch_row(row, {"straddle": 79.0, "iv": 0.16, "k": 7600.0, "t": "09:31"})
    assert new["am_straddle"] == 79.0 and new["cone0_med"] == "7610" and new["am_on_ratio"] == round(79 / 80, 3)
