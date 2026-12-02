"""jobs/compass.py skew-board pieces (0088, 2026-12-02): history merge + 60-day / liquidity read."""

from datetime import date, timedelta

import pandas as pd
import pytest

from trading_intel.scheduler.jobs import compass as J


def test_merge_hist_bank_wins_and_adds_older_days():
    d0 = date(2026, 11, 20)
    bank = {"HOOD": pd.DataFrame({"date": [d0, d0 + timedelta(days=1)], "skew25_30": [0.10, 0.11],
                                  "iv30": [0.7, 0.7]})}
    hist = pd.DataFrame({"symbol": ["HOOD", "HOOD", "NEW"], "date": [d0 - timedelta(days=1), d0, d0],
                         "iv30": [0.6, 0.99, 0.4], "skew25_30": [0.05, 0.99, 0.1], "iv60": [0.5, 0.5, 0.4], "skew25_60": [0.04, 0.9, 0.1]})
    m = J.merge_hist(bank, hist)
    h = m["HOOD"]
    assert list(h["date"]) == [d0 - timedelta(days=1), d0, d0 + timedelta(days=1)]
    assert h.loc[h["date"] == d0, "skew25_30"].iloc[0] == 0.10          # bank value kept
    assert "NEW" in m and J.merge_hist(bank, pd.DataFrame()) is bank


def test_skew_read_60_day_rank_share_of_iv_and_liquidity():
    n = 30
    b = pd.DataFrame({"date": [date(2026, 10, 1) + timedelta(days=i) for i in range(n)],
                      "skew25_30": [0.05] * n, "skew25_60": [0.02 + i * 0.001 for i in range(n)],
                      "call_volume": [3000.0] * n, "put_volume": [4000.0] * n, "call_oi": [1e5] * n,
                      "put_oi": [2e5] * n, "iv60": [0.6] * n})
    r = J.skew_read(b, b.iloc[-1], 0.5)
    assert r["skew_rank60"] == 1.0 and r["iv60"] == 0.6
    assert r["skew_pct"] == pytest.approx(0.10)
    assert r["opt_vol20"] == 7000.0 and r["opt_oi"] == 3e5
