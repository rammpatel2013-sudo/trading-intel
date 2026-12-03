"""mcp/stage_scan_tools.py filters (stage scan, 2026-12-02)."""

from trading_intel.mcp import stage_scan_tools as T

O = {"asof": "2026-12-02", "checks": ["a", "b"],
     "groups": [{"id": "biotechnology", "name": "Biotechnology", "rank": 1, "stage": "2B", "sw": 9, "mrs": 35.7},
                {"id": "banks", "name": "Banks", "rank": 2, "stage": "4", "sw": 2, "mrs": -10.0}],
     "stocks": [{"sym": "ARGX", "group": "Biotechnology", "stage": "2A", "sw": 9, "mrs": 31.9, "checks": [True, False]},
                {"sym": "AMGN", "group": "Biotechnology", "stage": "2B", "sw": 10, "mrs": 28.2, "checks": [True, True]},
                {"sym": "JPM", "group": "Banks", "stage": "4", "sw": 1, "mrs": -5.0, "checks": [False, False]}],
     "etfs": [{"sym": "XBI", "cat": "Health", "rank": 1, "sw": 9, "under": "XBI", "checks": [True, True]},
              {"sym": "KRE", "cat": "Financials", "rank": 2, "sw": 2, "under": "KRE"},
              {"sym": "LABU", "cat": "Leveraged", "rank": None, "sw": 9, "lev": 3, "under": "XBI"}],
     "etf_cats": [{"name": "Health"}, {"name": "Financials"}, {"name": "Leveraged"}],
     "etf_hold": {"XBI": [["ARGX", 3.1], ["AMGN", 2.0]]},
     "market": {"weeks": ["2026-11-27"], "p6": [40.0], "p30": [55.0], "n": [3000]},
     "breadth": {"bpi": {"p5": [45.5]}, "ma": {"dates": ["2026-12-02"], "p20": [30.0], "p50": [40.0], "p150": [45.0],
                                               "p200": [47.0]}, "splits": {"rows": [{"name": "Tech", "w_up": 3}]}}}


def test_groups_default_rank_order_and_filters():
    r = T.scan(O)
    assert [x["name"] for x in r["rows"]] == ["Biotechnology", "Banks"] and r["market"]["pct_score6"] == 40.0
    assert r["market"]["pct_score5_bpi"] == 45.5 and r["market"]["pct_above_ma"]["200d"] == 47.0
    assert [x["sym"] for x in T.scan(O, view="stocks", stage="2")["rows"]] == ["AMGN", "ARGX"]
    assert T.scan(O, view="stocks", min_score=5)["total"] == 2


def test_name_lookup_group_and_stock():
    g = T.scan(O, name="biotechnology")
    assert g["group"]["rank"] == 1 and [m["sym"] for m in g["members"]] == ["AMGN", "ARGX"]
    s = T.scan(O, name="argx")
    assert s["stock"]["checks_passed"] == ["a"] and s["group"]["name"] == "Biotechnology"
    assert "error" in T.scan(O, name="zzz")


def test_etfs_view_category_and_lookup():
    r = T.scan(O, view="etfs")
    assert [x["sym"] for x in r["rows"]] == ["XBI", "KRE", "LABU"] and r["categories"][-1] == "Leveraged"
    assert [x["sym"] for x in T.scan(O, view="etfs", category="leveraged")["rows"]] == ["LABU"]
    e = T.scan(O, name="labu")
    assert e["etf"]["lev"] == 3 and [h["sym"] for h in e["holdings"]] == ["ARGX", "AMGN"]
    assert e["holdings"][0]["weight"] == 3.1 and e["holdings"][0]["sw"] == 9
