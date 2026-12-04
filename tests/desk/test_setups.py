"""AI setup scan rule v1 (2026-12-03) on synthetic bars."""

import numpy as np
import pandas as pd

from trading_intel.desk import setups, setups_report


def _daily(path):
    idx = pd.bdate_range("2026-06-01", periods=len(path))
    c = pd.Series(path, index=idx, dtype=float)
    return pd.DataFrame({"o": c, "h": c * 1.005, "l": c * 0.995, "c": c, "v": 1e6})


def _h4(n=60, start=150.0, end=130.0):
    idx = pd.date_range("2026-10-01", periods=n, freq="4h")
    c = pd.Series(np.linspace(start, end, n), index=idx)
    return pd.DataFrame({"o": c, "h": c + 0.5, "l": c - 0.5, "c": c, "v": 1e5})


BASE = [100.0] * 80 + list(np.linspace(100, 150, 40))  # flat, then a 40-session rally to 150


def test_shortlist_misses():
    good = {"w1": 1.5, "w2": 1.3, "base": 1.4}
    assert setups.shortlist_misses(good, 55, 5000) == []
    assert setups.shortlist_misses({**good, "w1": 1.2}, 55, 5000) == ["dark streak broke"]
    assert setups.shortlist_misses({**good, "base": 1.1}, 55, 5000) == ["own base 1.10x"]
    assert setups.shortlist_misses(good, 55, 243) == ["243 contracts"]
    assert setups.shortlist_misses(good, 40, 5000) == ["options 40%"]
    assert setups.shortlist_misses({}, 55, 5000) == ["no dark data"]


def test_pullback_into_fib_is_a_setup():
    e = setups.evaluate(_daily(BASE + [140, 135, 132, 131]), _h4())
    assert e["pulled"] and "Fib 38-62" in e["support"] and not e["chase"]
    assert e["setup"]


def test_ripping_name_is_watch_not_setup():
    e = setups.evaluate(_daily(BASE + [152, 162]), _h4(start=130, end=162))
    assert not e["setup"] and not e["pulled"] and e["chase"]
    z = e["zone"]
    assert z and z["dist"] < -4 and z["hi"] <= 162 * 0.96 + 0.01


def test_put_wall_zone_and_page():
    e = setups.evaluate(_daily(BASE + [140, 135, 128, 126]), _h4(end=126), put_wall=124.0)
    assert "Put wall" in e["support"]
    row = {"symbol": "AAA", "segment": "Software", "w1": 1.5, "base": 1.4, "bull": 55.0, "eval": e}
    html = setups_report.build_html({"day": "2026-12-03", "setups": [row], "watch": [], "no_zone": [], "out": []})
    assert "1 setup today" in html and "AAA" in html and "viewport" in html
