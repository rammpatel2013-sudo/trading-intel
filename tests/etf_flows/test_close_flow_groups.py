"""monday1 #21 (2026-11-25): McElligott gaps G1 (all LETF groups), G3 (vol-control same-day + net) and G4
(VIX ETN net / gross notional)."""
from __future__ import annotations

import math
from datetime import date, datetime

import pytest

from trading_intel.etf_flows import close_flow as cf
from trading_intel.etf_flows import close_flow_page as page

NOW = datetime(2026, 11, 23, 15, 50)


def test_every_registry_fund_sits_in_exactly_one_group() -> None:
    seen: dict[str, str] = {}
    for g in cf.GROUPS:
        for m in cf.funds_for(g):
            assert m.symbol not in seen, f"{m.symbol} in {seen.get(m.symbol)} and {g}"
            seen[m.symbol] = g
    assert set(seen) == set(cf.REGISTRY), set(cf.REGISTRY) - set(seen)
    assert {"SOXL", "SOXS", "USD"} <= {m.symbol for m in cf.funds_for("SEMI")}
    assert {"NVDL", "TSLL", "AAPU"} <= {m.symbol for m in cf.funds_for("MAG7")}
    assert {m.underlying for ms in map(cf.funds_for, cf.GROUPS) for m in ms} <= set(cf.UNDERLYINGS)


def test_config_letf_symbols_cover_the_registry() -> None:
    from trading_intel.config import Settings

    assert set(cf.REGISTRY) <= set(Settings().letf_symbols)


def test_single_stock_fund_falls_back_to_its_own_underlying() -> None:
    old = NOW.replace(hour=12)
    f = cf.FundIn("NVDL", 2.0, 1e7, 50.0, 60.0, old, und_ret=0.30)   # stale bar -> 2 x NVDA +30%
    r = cf.fund_flow(f, None, NOW)
    assert r["used"] == "index" and r["fund_ret"] == pytest.approx(0.60)
    assert r["rebalance_usd"] == pytest.approx(1.0 * 5e8 * 0.60) and r["notional_usd"] == pytest.approx(1e9)


def test_multi_underlying_group_has_no_index_or_futures() -> None:
    funds = [cf.FundIn("NVDL", 2.0, 1e7, 50.0, 65.0, NOW), cf.FundIn("TSLL", 2.0, 1e7, 20.0, 22.0, NOW)]
    g = cf.group_flow("MAG7", funds, None, None, NOW)
    assert g["futures"] is None and g["direction"] == "BUY" and g["future"] is None and g["equity"]
    res = {"day": NOW.date(), "ts": NOW, "close": NOW.time(), "groups": [g], "errors": [], "net": None}
    html = page.render(res, {})
    assert "Mag7 single stocks" in html and "of stock / ETF" in html and "no price yet" not in html


def test_vix_group_is_not_equity_and_reports_notional() -> None:
    funds = [cf.FundIn("UVXY", 1.5, 1e7, 30.0, 27.0, NOW), cf.FundIn("SVXY", -0.5, 1e7, 40.0, 41.0, NOW)]
    g = cf.group_flow("VIX", funds, None, None, NOW)
    assert not g["equity"]
    assert g["net_notional_usd"] == pytest.approx(1.5 * 3e8 - 0.5 * 4e8)
    assert g["gross_notional_usd"] == pytest.approx(1.5 * 3e8 + 0.5 * 4e8)
    net = cf.net_imbalance([g], None)
    assert net["n_groups"] == 0 and net["net_usd"] == 0


def _closes(n: int = 260, daily_vol: float = 0.01, start: float = 6500.0) -> list[float]:
    out, p = [], start
    for i in range(n):
        p *= math.exp(daily_vol * (1 if i % 2 else -1))
        out.append(p)
    return out


def test_vol_control_sells_after_a_big_up_day() -> None:
    cl = _closes()
    vc = cf.vol_control_today(cl, cl[-1] * 1.047, target_vol=0.10, w_max=1.5, aum_usd=350e9)
    assert vc["rv_now"] > vc["rv_prev"] and vc["w_now"] < vc["w_prev"] and vc["rebalance_usd"] < 0
    flat = cf.vol_control_today(cl, cl[-1], target_vol=0.10, w_max=1.5, aum_usd=350e9)
    assert abs(flat["rebalance_usd"]) < abs(vc["rebalance_usd"])
    assert cf.vol_control_today(cl[:30], cl[-1], target_vol=0.10, w_max=1.5, aum_usd=1e9) is None


def test_net_imbalance_nets_letf_against_vol_control() -> None:
    gs = [{"group": "SPX", "equity": True, "rebalance_usd": 3.4e9},
          {"group": "SEMI", "equity": True, "rebalance_usd": 12.8e9},
          {"group": "VIX", "equity": False, "rebalance_usd": -1e9}]
    n = cf.net_imbalance(gs, -13e9)
    assert n["letf_usd"] == pytest.approx(16.2e9) and n["net_usd"] == pytest.approx(3.2e9)
    assert n["direction"] == "BUY" and n["n_groups"] == 2 and n["strength"] == "HEAVY"
    html = page._net_card(n, None)
    assert "NET INTO THE CLOSE" in html and "BUY" in html


def test_tool_net_and_future_names(tmp_path) -> None:  # noqa: ANN001
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import trading_intel.memory.models_close_flow  # noqa: F401
    from trading_intel.mcp.close_flow_tools import close_flow
    from trading_intel.memory.models import Base
    from trading_intel.memory.models_close_flow import LetfCloseFlow

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables["letf_close_flow"]])
    s = sessionmaker(bind=eng)()
    for grp, usd, funds in (("SPX", 3.4e9, []), ("SEMI", 12.8e9, []), ("VOLCTL", -13e9, [{"rv_now": 0.3}]),
                            ("VIX", -5e8, [{"notional_usd": 4.5e8}, {"notional_usd": -2e8}])):
        s.add(LetfCloseFlow(grp=grp, ts=NOW, date=date(2026, 11, 23), rebalance_usd=usd, funds=funds,
                            direction="BUY", strength="HEAVY"))
    s.commit()
    out = close_flow(s, "2026-11-23", with_funds=False)
    assert out["groups"]["SPX"]["latest"]["future"] == "ES" and out["groups"]["SEMI"]["latest"]["future"] is None
    assert out["groups"]["VIX"]["latest"]["net_notional_usd_m"] == 250
    assert out["net"]["net_usd_m"] == pytest.approx(3200.0) and out["net"]["groups"] == 2
    assert out["groups"]["VOLCTL"]["latest"]["model"]["rv_now"] == 0.3
