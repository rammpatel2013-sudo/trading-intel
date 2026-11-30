"""monday1 #24 (2026-11-25): % of S&P 500 stocks below their highs (McElligott gap G6)."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from trading_intel.equity.stage_breadth import below_high_ladder


def test_ladder_counts_only_sp500_and_uses_the_running_high() -> None:
    dates = [date(2026, 1, 1) + timedelta(days=i) for i in range(100)]
    # A: peaks at 100 then falls to 72 (-28%); B: new highs (0%); C: 100 -> 45 (-55%); D not in the S&P 500
    a = np.r_[np.linspace(80, 100, 50), np.linspace(100, 72, 50)]
    b = np.linspace(50, 90, 100)
    c = np.r_[np.full(10, 100.0), np.linspace(100, 45, 90)]
    d = np.linspace(100, 10, 100)
    out = below_high_ladder(dates, ["A", "B", "C", "D"], np.c_[a, b, c, d], {"A", "B", "C"})
    s = {x["pct"]: x["share"] for x in out["steps"]}
    assert out["n"] == 3 and s[10] == 66.7 and s[20] == 66.7 and s[30] == 33.3 and s[50] == 33.3
    assert out["since"] == "2026-01-01" and out["asof"] == "2026-04-10"
    assert below_high_ladder(dates, ["D"], d[:, None], {"A"}) == {}


def test_risk_page_card_renders() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from risk_page_stage import below_high_body

    html = below_high_body({"steps": [{"pct": 20, "share": 59.0}], "n": 500, "median_dd": 22.1, "since": "2023-01-03",
                            "hist20": [["2026-01-%02d" % (i + 1), 30 + i] for i in range(20)]})
    assert "59%" in html and "<svg" in html and "500 S&amp;P 500" in html
    assert "Not enough" in below_high_body({})
