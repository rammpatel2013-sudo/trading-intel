"""Market regime score + moving-average chips (2026-12-21) and the sector_corr repair."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.market import regime_strip as rs


def _days(n: int, end: date = date(2026, 12, 18)) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def test_pillars_match_the_12_18_readings():
    credit = rs.pillar_credit({"value": 0.8361, "above21": False, "above50": False})
    gamma = rs.pillar_gamma({"SPX": {"spot": 7304.71, "flip": 7299.0}, "SPY": {"spot": 727.33, "flip": 721.6},
                             "QQQ": {"spot": 677.48, "flip": 665.4}})
    breadth = rs.pillar_breadth(42.0)
    vol = rs.pillar_vol(17.39 / 20.29, 87.65)
    assert (credit["v"], gamma["v"], breadth["v"], vol["v"]) == (-1, 1, -1, 1)
    assert rs.score([credit, gamma, breadth, vol]) == (0, "Mixed", 4)


def test_pillar_edges_and_missing_data():
    assert rs.pillar_breadth(55)["v"] == 1 and rs.pillar_breadth(45)["v"] == -1 and rs.pillar_breadth(50)["v"] == 0
    assert rs.pillar_vol(1.0, 90)["v"] == -1 and rs.pillar_vol(0.85, 120)["v"] == -1 and rs.pillar_vol(0.95, 90)["v"] == 0
    assert rs.pillar_gamma({"SPX": {"spot": 1, "flip": 2}, "SPY": {"spot": 3, "flip": 2}})["v"] == 0
    assert rs.pillar_credit(None)["v"] is None
    s, label, n = rs.score([rs.pillar_credit(None), rs.pillar_breadth(60), rs.pillar_vol(0.8, 80), rs.pillar_gamma(None)])
    assert (s, label, n) == (2, "Early repair", 2)


def test_index_chips_weekly_downtrend_and_cross_date():
    days = _days(260)
    closes = [100 + i * 0.2 for i in range(200)] + [140 - i * 0.6 for i in range(60)]   # up for months, then down
    x = rs.index_chips("SPX", list(zip(days, closes)))
    assert x["chips"][0]["k"] == "8" and x["chips"][0]["above"] is False   # falling price under its 8-day EMA
    assert x["weekly"]["up"] is False and x["weekly"]["since"] is not None
    assert x["n_above"] == sum(1 for c in x["chips"] if c["above"])


def test_build_lines_and_change_rule():
    c = {"day": "2026-12-18", "hyg_ief": {"value": 0.84, "above21": False, "above50": False},
         "flips": {"SPX": {"spot": 7305, "flip": 7299}}, "pct50": 42, "vix_ratio": 0.86, "vvix": 88,
         "sectors": [{"sym": "XLY", "name": "Discretionary", "above50": True}, {"sym": "XLK", "name": "Tech", "above50": False}],
         "indexes": [], "sector_corr": {"c21": 0.53, "c63": 0.42, "day": "2026-12-18"},
         "implied_corr": {"cor1m": 12.7, "cor3m": 13.38}}
    r = rs.build(c)
    assert r["sector_line"] == "1 of 2 sectors above their 50-day: XLY"
    assert [x["c"] for x in r["context"]] == ["a", "g"]
    assert rs.changed(r, None)
    prev = {"score": r["score"], "pillars": [{"v": p["v"]} for p in r["pillars"]]}
    assert not rs.changed(r, prev)
    prev["pillars"][0]["v"] = 0
    assert rs.changed(r, prev)
    assert "Market regime" in rs.discord_text(r, {"score": 1, "label": "Early repair"})


def test_sector_corr_fills_missing_sessions_from_equity_bars():
    from trading_intel.market.sector_correlation import SECTOR_SPDRS
    from trading_intel.memory.models import SectorCorrSnapshot
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.scheduler.jobs import sector_corr

    eng = create_engine("sqlite://")
    EquityBar.__table__.create(eng)
    SectorCorrSnapshot.__table__.create(eng)
    days = _days(90)
    with Session(eng) as s:
        for k, sym in enumerate(SECTOR_SPDRS):
            for i, d in enumerate(days):
                s.add(EquityBar(symbol=sym, date=d, close=100 + ((i * (k + 3)) % 7) + i * 0.1))
        s.add(SectorCorrSnapshot(id=1, as_of=days[-3], avg_corr_21=0.1, source="fmp"))
        s.commit()
        n = sector_corr.run(s, days=5, today=days[-1])
        assert n == 4                                    # 5 recent sessions, one already stored
        assert sector_corr.run(s, days=5, today=days[-1]) == 0
        got = s.execute(select(SectorCorrSnapshot.as_of).order_by(SectorCorrSnapshot.as_of)).scalars().all()
        assert got[-1] == days[-1] and len(got) == 5
