"""Daily brief in the standard look (2026-12-04)."""

from __future__ import annotations

import json
from pathlib import Path

from trading_intel.synthesis.brief_v2 import render_v2

_FIX = Path(__file__).resolve().parents[1] / "fixtures" / "report_pages" / "odte_card_20261204.json"


def _ctx() -> dict:
    card = json.loads(_FIX.read_text(encoding="utf-8"))
    return {
        "as_of": "2026-12-04", "odte_card": card,
        "pre_open_spot": {"spot": 7370.6},
        "indices": [{"symbol": "SPX", "spot_vs_flip_pct": -0.5, "flip": 7385.7, "flip_series": [7390, 7380, 7385.7]}],
        "mag7": [{"symbol": "MSFT", "vs_flip": -1.5}, {"symbol": "TSLA", "vs_flip": 9.2}],
        "flows": [{"root": "SVIX", "premium": 65_898_786.0, "label": "accumulation", "buy_tilt": 0.86}],
        "vix": {"vix": 18.46, "vix9d": 17.99, "vix3m": 20.3, "vvix": 88.15, "term": -2.31, "vrp": -13.7},
        "em_levels": {"current_spot": 7370.6, "rows": [{"tenor": "Daily", "lower": 7308, "upper": 7476,
                                                         "status": "lower third"}]},
        "expiry_clock": {"events": [{"label": "VIX expiration Wed Dec 16", "days_to": 12}]},
        "market_read": {"regime": {"state": "bull-intact"}, "triggers": []},
        "data_dates": {"spx_bar": "2026-12-03", "vix": "2026-12-03"},
    }


def test_brief_reads_in_order_without_scripts() -> None:
    html = render_v2(_ctx())
    assert "<script" not in html
    order = ["Dealers short gamma", "Today&#x27;s SPX map", "If / then", "Index vs its gamma flip", "Mag7 vs their flip",
             "Biggest option flow", "expected moves", "Volatility", "Coming up"]
    pos = [html.index(x) for x in order]
    assert pos == sorted(pos)


def test_one_spot_everywhere() -> None:
    html = render_v2(_ctx())
    assert "price 7,371" in html and "7,352" not in html.split("Today&#x27;s SPX map")[1].split("If / then")[0]


def test_survives_an_empty_context() -> None:
    html = render_v2({"as_of": "2026-12-04"})
    assert "Daily brief" in html and "<svg" not in html
