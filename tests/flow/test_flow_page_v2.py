"""EOD flow report in the standard look (2026-12-04): each side shows only its own names."""

from __future__ import annotations

from trading_intel.flow.page_v2 import render_v2


def _rep() -> dict:
    t = lambda r, s, lab: {"root": r, "recent_score": s, "net_dollar_delta": s * 1e5, "streak_days": 3,  # noqa: E731
                           "label": lab}
    return {
        "as_of": "2026-12-04", "lookback_days": 21, "recent_days": 5, "watchlist_size": 10,
        "trend": [t("AAPL", 80, "accumulation"), t("LTH", -70, "distribution"), t("SPX", 30, "accumulation")],
        "trend_equity": [t("AAPL", 80, "accumulation"), t("LTH", -70, "distribution")],
        "trend_index": [t("SPX", 30, "accumulation")],
        "trend_watchlist": [t("AAPL", 80, "accumulation"), t("SPX", 30, "accumulation")],
        "contracts_equity": [{"root": "MU", "expiry": "2026-11-20", "strike": 1300, "cp": "P", "days_seen": 4,
                              "total_notional": 961_640_000, "cum_net_dollar_delta": -2.9e8,
                              "build_side": "distribution", "leg_share": 1.0, "structure": "multi-leg"}],
        "contracts_index": [], "contracts_structures": [], "contracts_suppressed": {"financing": 3, "boxes": 2},
        "new": ["AAPL", "SPX"], "fading": ["LTH"],
    }


def test_equity_page() -> None:
    html = render_v2(_rep(), side="equity", findings=["one"], llm_note="note <x>")
    assert "<script" not in html and "note &lt;x&gt;" in html
    assert "Buyers lead: 1 names building, 1 unwinding" in html
    assert "MU Fri 11/20 1,300P · $962M" in html and "expired" in html
    assert "SPX" not in html.split("<body>")[1].split('class="foot"')[0]


def test_index_page_keeps_to_index() -> None:
    html = render_v2(_rep(), side="index")
    assert "AAPL" not in html and "LTH" not in html and "SPX" in html
    assert "3 deep-ITM / financing" in html
