"""etf_vol_tiles (2026-12-14): our IV30 rows for the VIX tab ETF tiles."""
from datetime import date, timedelta

import pandas as pd

from trading_intel.vol.etf_vol_tiles import rows_from


def test_rows_scale_and_changes() -> None:
    d0 = date(2026, 1, 1)
    h = pd.DataFrame({"date": [d0 + timedelta(days=i) for i in range(80)], "iv30": [0.20 + 0.001 * i for i in range(80)]})
    rows = rows_from({"IBIT": h})
    r = rows[0]
    assert r["s"] == "IBIT" and abs(r["v"] - 27.9) < 1e-6
    assert abs(r["d1"] - 0.1) < 1e-6 and abs(r["d21"] - 2.1) < 1e-6
    assert r["pct"] == 100.0 and len(r["spark"]) == 60


def test_missing_symbol_skipped() -> None:
    assert rows_from({}) == []
