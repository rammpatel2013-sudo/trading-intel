"""mcp/stage_scan_tools.py filters (stage scan, 2026-12-02)."""

from trading_intel.mcp import stage_scan_tools as T

O = {"asof": "2026-12-02", "checks": ["a", "b"],
     "groups": [{"id": "biotechnology", "name": "Biotechnology", "rank": 1, "stage": "2B", "sw": 9, "mrs": 35.7},
                {"id": "banks", "name": "Banks", "rank": 2, "stage": "4", "sw": 2, "mrs": -10.0}],
     "stocks": [{"sym": "ARGX", "group": "Biotechnology", "stage": "2A", "sw": 9, "mrs": 31.9, "checks": [True, False]},
                {"sym": "AMGN", "group": "Biotechnology", "stage": "2B", "sw": 10, "mrs": 28.2, "checks": [True, True]},
                {"sym": "JPM", "group": "Banks", "stage": "4", "sw": 1, "mrs": -5.0, "checks": [False, False]}],
     "market": {"weeks": ["2026-11-27"], "p6": [40.0], "p30": [55.0], "n": [3000]}}


def test_groups_default_rank_order_and_filters():
    r = T.scan(O)
    assert [x["name"] for x in r["rows"]] == ["Biotechnology", "Banks"] and r["market"]["pct_score6"] == 40.0
    assert [x["sym"] for x in T.scan(O, view="stocks", stage="2")["rows"]] == ["AMGN", "ARGX"]
    assert T.scan(O, view="stocks", min_score=5)["total"] == 2


def test_name_lookup_group_and_stock():
    g = T.scan(O, name="biotechnology")
    assert g["group"]["rank"] == 1 and [m["sym"] for m in g["members"]] == ["AMGN", "ARGX"]
    s = T.scan(O, name="argx")
    assert s["stock"]["checks_passed"] == ["a"] and s["group"]["name"] == "Biotechnology"
    assert "error" in T.scan(O, name="zzz")
