"""Stage scan (2026-12-02): the 0-10 score, stage labels, stage-change price, group price lines, and the job end to
end on SQLite (profiles from a fake screener -> compass_daily sa_* + stages.json / stages_g.json / stages/<group>.json)."""

import json
from datetime import date, timedelta

import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.equity import sata as S
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EQUITY_TABLES, EquityBar, EquityProfile
from trading_intel.scheduler.jobs import stage_scan


def _days(n: int, end: date = date(2026, 12, 2)) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def _weekly(days, c):
    v = np.full(c.shape, 1e6)
    return S.to_weekly(days, c, c * 1.01, c * 0.99, c, v)


def test_uptrend_scores_high_downtrend_low_and_breakout_is_2a():
    days = _days(900)
    t = np.arange(len(days))
    rng = np.random.default_rng(3)
    up = 50 * np.exp(0.0015 * t + rng.normal(0, 0.003, len(t)).cumsum())
    dn = 80 * np.exp(-0.0015 * t + rng.normal(0, 0.003, len(t)).cumsum())
    base = np.where(t < 820, 40 + 0.3 * np.sin(t / 3), 40 * np.exp(0.004 * (t - 820)))
    c = np.vstack([up, dn, base]).T
    bench = 100 * np.exp(0.0003 * t)
    wd, w = _weekly(days, c)
    wb = _weekly(days, bench[:, None])[1]["c"][:, 0]
    sw = S.score(w["c"], w["h"], w["v"], wb, daily=False)
    st = S.stages(w["c"], sw)
    assert sw["score"][-1, 0] >= 8 and st["stage"][-1, 0] == 2
    assert sw["score"][-1, 1] <= 2 and st["stage"][-1, 1] == 4 and st["label"][-1, 1].startswith("4")
    k = next(i for i, d in enumerate(wd) if d >= days[825])
    assert st["label"][k, 2] == "2A"                                    # fresh breakout out of the base
    # Stage 2 change price = the lower of the prior 13-week closing low and the 40-week average
    want = min(np.nanmin(w["c"][-14:-1, 0]), np.mean(w["c"][-40:, 0]))
    assert st["next"][-1, 0] == pytest.approx(want, rel=1e-9)
    assert sw["score"][:30, 0].max() == -1                              # not enough history yet
    d = S.score(c, c * 1.01, np.full(c.shape, 1e6), bench, daily=True)
    assert d["score"][-1, 0] >= 8 and d["score"][-1, 1] <= 2


def test_group_line_weights_by_dollar_volume():
    n = 60
    c = np.ones((n, 4)) * 10.0
    c[30:, 0] = 11.0                                    # +10% on day 30, big dollar volume
    v = np.full((n, 4), 1e6)
    v[:, 0] = 9e6
    g = S.group_line(c, c, c, c, v, np.ones((n, 4), bool), min_n=4)
    assert g["c"][0] == 100.0 or np.isnan(g["c"][0])
    jump = g["c"][30] / g["c"][29] - 1
    assert jump == pytest.approx(0.10 * 9 / 12, rel=1e-6)                # 9M of 12M weight
    thin = S.group_line(c, c, c, c, v, np.ones((n, 4), bool), min_n=5)
    assert np.isnan(thin["c"]).all()


class _Screener:
    def __init__(self, rows):
        self.rows = rows

    def fmp(self, endpoint, params):
        assert endpoint == "company-screener"
        return [r for r in self.rows if r["exchangeShortName"] == params["exchange"]]


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    for m in EQUITY_TABLES:
        m.__table__.create(eng)
    with Session(eng) as s:
        yield s


def _world(session, days):
    rng = np.random.default_rng(7)
    t = np.arange(len(days))
    groups = {"Biotechnology": 0.0015, "Banks - Regional": -0.0010, "Software - Application": 0.0003}
    rows, scr = [], []
    spy = 400 * np.exp(0.0003 * t)
    rows += [{"symbol": "SPY", "date": d, "open": x, "high": x, "low": x, "close": x, "volume": 5e7}
             for d, x in zip(days, spy)]
    k = 0
    for g, drift in groups.items():
        for i in range(8):
            k += 1
            sym = f"S{k:02d}"
            px = 30 * np.exp(drift * t + rng.normal(0, 0.01, len(t)).cumsum())
            rows += [{"symbol": sym, "date": d, "open": x, "high": x * 1.01, "low": x * 0.99, "close": x,
                      "volume": 2e6} for d, x in zip(days, px)]
            scr.append({"symbol": sym, "companyName": f"Co {sym}", "sector": "Healthcare" if "Bio" in g else "Fin",
                        "industry": g, "exchangeShortName": "NASDAQ" if i % 2 else "NYSE"})
    for j in range(0, len(rows), 2000):
        session.execute(EquityBar.__table__.insert(), rows[j:j + 2000])
    session.add(EquityProfile(symbol="S01", name="Old Name", sector=None, industry="Biotechnology"))
    session.commit()
    pad = [{"symbol": f"P{i}", "companyName": "pad", "sector": "X", "industry": "Pad",
            "exchangeShortName": "NYSE"} for i in range(1000)]          # screener must look full (>= 1000)
    return _Screener(scr + pad)


def test_job_end_to_end(session, tmp_path, monkeypatch):
    days = _days(800)
    client = _world(session, days)
    monkeypatch.setattr(stage_scan, "PAGE_SRC", tmp_path / "nope.html")
    out = stage_scan.run(session, day=days[-1], client=client, out_dir=tmp_path, etfs=False)
    assert out["groups"] == 3 and out["stocks"] == 24 and out["db_rows"] == 24
    p = session.get(EquityProfile, "S01")
    assert p.name == "Old Name" and p.sector == "Healthcare"               # blanks filled, nothing overwritten
    o = json.loads((tmp_path / "stages.json").read_text(encoding="utf-8"))
    assert o["groups"][0]["name"] == "Biotechnology" and o["groups"][0]["rank"] == 1
    assert o["groups"][-1]["name"] == "Banks - Regional"
    g = o["groups"][0]
    assert g["stage"].startswith("2") and g["sw"] >= 7 and g["pct6"] > 50 and len(g["hist"]) == 5
    assert len(o["market"]["p6"]) == len(o["market"]["weeks"]) > 50
    gs = json.loads((tmp_path / "stages_g.json").read_text(encoding="utf-8"))
    assert len(gs["series"]["biotechnology"]["w"]["c"]) == len(gs["wdates"]) == 156
    mem = json.loads((tmp_path / "stages" / "biotechnology.json").read_text(encoding="utf-8"))
    assert len(mem["stocks"]) == 8 and len(mem["stocks"]["S01"]["d"]["c"]) == 130
    rows = session.execute(select(CompassDaily).where(CompassDaily.date == days[-1])).scalars().all()
    assert {r.symbol for r in rows} == {f"S{i:02d}" for i in range(1, 25)}
    assert all(r.sa_w is not None and r.sa_stage for r in rows)
    b = o["breadth"]                                                      # 2026-12-03 breadth extras
    assert len(b["bpi"]["p5"]) == len(b["bpi"]["weeks"]) and b["bpi"]["p5"][-1] >= b["bpi"]["p6"][-1]
    assert set(b["ma"]) >= {"dates", "p20", "p50", "p150", "p200"} and len(b["ma"]["p200"]) == len(b["ma"]["dates"])
    assert 0 <= b["ma"]["p200"][-1] <= 100 and b["ma"]["n"] == 24
    assert {r["name"] for r in b["splits"]["rows"]} == {"Fin"}                # Healthcare has 8 < 10 names
    h = b["heat"]
    assert len(h["weeks"]) == 52 and [g["name"] for g in h["groups"]][0] == "Biotechnology"
    assert [r["name"] for r in h["sectors"]] == ["Fin"] and len(h["sectors"][0]["r"]) == 52
    again = stage_scan.run(session, day=days[-1], client=client, out_dir=tmp_path, history=True, etfs=False)
    assert again["db_rows"] > 24 * 50                                     # week-end rows too, idempotent upsert


class _EtfSrc:
    """Fake EquityDataSource: holdings for XBI / KRE, no new bars (they are pre-loaded), records bar requests."""

    def __init__(self, hold):
        self.hold, self.asked = hold, {}

    def bars(self, sym, start):
        self.asked[sym] = start
        return []

    def etf_holdings(self, etf):
        return self.hold.get(etf, [])


def test_etfs_tab_scores_funds_and_holdings_breadth(session, tmp_path, monkeypatch):
    from trading_intel.equity import stage_etfs
    from trading_intel.memory.models_etf import EtfHolding

    EtfHolding.__table__.create(session.get_bind())
    days = _days(800)
    client = _world(session, days)
    t = np.arange(len(days))
    rows = []
    for sym, drift in (("XBI", 0.0015), ("KRE", -0.0010), ("LABU", 0.0045)):
        px = 80 * np.exp(drift * t)
        rows += [{"symbol": sym, "date": d, "open": x, "high": x * 1.01, "low": x * 0.99, "close": x, "volume": 3e6}
                 for d, x in zip(days, px)]
    session.execute(EquityBar.__table__.insert(), rows)
    session.commit()
    hold = {"XBI": [{"asset": f"S{i:02d}", "weightPercentage": 12.0} for i in range(1, 9)]
                   + [{"asset": "ABC.TO", "weightPercentage": 4.0}],
            "KRE": [{"asset": f"S{i:02d}", "weightPercentage": 12.5} for i in range(9, 17)]}
    src = _EtfSrc(hold)
    monkeypatch.setattr(stage_scan, "PAGE_SRC", tmp_path / "nope.html")
    out = stage_scan.run(session, day=days[-1], client=client, out_dir=tmp_path, etf_src=src)
    assert out["etfs"] == 4 and out["etf_pull"]["holdings_rows"] == 17       # XBI, KRE, LABU + SPY (benchmark bars)
    assert src.asked["XBI"] == (days[-1] - timedelta(days=stage_etfs.OVERLAP_DAYS)).isoformat()
    assert src.asked["TQQQ"] == stage_etfs.HISTORY_START.isoformat()          # never stored -> 3-year pull
    o = json.loads((tmp_path / "stages.json").read_text(encoding="utf-8"))
    e = {r["sym"]: r for r in o["etfs"]}
    xbi, kre, labu = e["XBI"], e["KRE"], e["LABU"]
    assert xbi["cat"] == "Health" and xbi["rank"] == 1 and xbi["of"] == 3 and kre["rank"] == 3
    assert e["SPY"]["file"] is None and e["SPY"]["cover"] is None and e["SPY"]["pct6"] is None   # no holdings pulled
    assert xbi["sw"] >= 7 and xbi["stage"].startswith("2") and kre["sw"] <= 3
    assert xbi["nh"] == 8 and xbi["cover"] == pytest.approx(96.0)          # the foreign listing is not covered
    assert xbi["pct6"] > kre["pct6"] and xbi["pct6w"] is not None
    assert labu["lev"] == 3 and labu["under"] == "XBI" and labu["rank"] is None and labu["pct6"] == xbi["pct6"]
    assert labu["file"] == xbi["file"] == "etf-xbi" and [c["name"] for c in o["etf_cats"]][-1] == "Leveraged"
    assert [s for s, _ in o["etf_hold"]["XBI"]] == [f"S{i:02d}" for i in range(1, 9)]
    es = json.loads((tmp_path / "stages_e.json").read_text(encoding="utf-8"))
    assert len(es["series"]["XBI"]["w"]["c"]) == 156 and len(es["series"]["XBI"]["d"]["vpad"]) == 49
    assert len(es["series"]["XBI"]["b"]["p6"]) == len(es["bweeks"])
    mem = json.loads((tmp_path / "stages" / "etf-xbi.json").read_text(encoding="utf-8"))
    assert set(mem["stocks"]) == {f"S{i:02d}" for i in range(1, 9)} and mem["w"]["S01"] == 12.0
    sa = {r.symbol: r for r in session.execute(select(CompassDaily).where(CompassDaily.date == days[-1])).scalars()}
    assert sa["XBI"].sa_w == xbi["sw"] and sa["LABU"].sa_stage
    again = stage_scan.run(session, day=days[-1], client=client, out_dir=tmp_path, etf_src=src)
    assert again["etf_pull"]["holdings_rows"] == 0                          # weekly snapshot is fresh


def test_intraday_etf_bar_is_not_stored_and_lone_spy_bar_is_ignored(session, tmp_path, monkeypatch):
    """2026-12-03 11:05: the ETF pull stored SPY's half-day bar, the scan took that day as its last date, found no
    stock bars on it and stopped with no_bars."""
    from datetime import datetime

    from trading_intel.equity import stage_etfs

    d = date(2026, 12, 3)
    assert stage_etfs.last_closed(d, datetime(2026, 12, 3, 11, 5)) == date(2026, 12, 2)
    assert stage_etfs.last_closed(d, datetime(2026, 12, 3, 18, 40)) == d
    assert stage_etfs.last_closed(d, datetime(2026, 12, 4, 7, 0)) == d
    days = _days(800)
    client = _world(session, days)
    extra = days[-1] + timedelta(days=1)
    session.execute(EquityBar.__table__.insert(), [{"symbol": "SPY", "date": extra, "open": 1.0, "high": 1.0,
                                                    "low": 1.0, "close": 1.0, "volume": 1e7}])
    session.commit()
    monkeypatch.setattr(stage_scan, "PAGE_SRC", tmp_path / "nope.html")
    out = stage_scan.run(session, day=extra, client=client, out_dir=tmp_path, etfs=False, history=True)
    assert out["stocks"] == 24 and out["asof"] == days[-1].isoformat()
    got = stage_etfs.pull_bars(session, _EtfSrc({}), extra, now=datetime(2026, 12, 3, 11, 5))
    assert got["etf_partial_bars_removed"] == 1                         # the half-day SPY bar is gone
    session.execute(EquityBar.__table__.insert(), [{"symbol": "IBB", "date": days[-1], "open": 1.0, "high": 1.0,
                                                    "low": 1.0, "close": 1.0, "volume": 1e6}])
    session.commit()
    src = _EtfSrc({})
    got = stage_etfs.pull_bars(session, src, days[-1], now=datetime(2026, 12, 3, 7, 0))
    assert got["etf_history_filled"] == ["IBB"] and src.asked["IBB"] == stage_etfs.HISTORY_START.isoformat()
    assert src.asked["SPY"] == (days[-1] - timedelta(days=stage_etfs.OVERLAP_DAYS)).isoformat()
    assert session.execute(select(EquityBar).where(EquityBar.date == extra)).first() is None


def test_daily_score_is_fast_and_momentum_led():
    """2026-12-03: the daily score uses 10 EMA / 20 / 50-day, MACD histogram, 63-day RS, 20-day high - so a sharp
    bounce out of a long decline shows up within days (the old 21 EMA / 50 / 200 set stayed near 0)."""
    n = 400
    t = np.arange(n, dtype=float)
    down = 100 * np.exp(-0.002 * t[:380])
    up = down[-1] * np.exp(0.008 * np.arange(1, 21))
    c = np.r_[down, up][:, None]
    bench = np.full(n, 100.0)
    d = S.score(c, c * 1.005, np.full(c.shape, 1e6), bench, daily=True)
    ck = d["checks"][:, -1, 0]
    assert len(S.CHECKS_D) == 10
    assert ck[0] and ck[2] and ck[4]                     # above 20-day, 10 EMA > 20-day, MACD histogram > 0
    assert d["score"][-1, 0] >= 5
    w = S.score(c, c * 1.005, np.full(c.shape, 1e6), bench, daily=False)
    assert w["checks"].shape[0] == 10                     # weekly keeps its ten checks (close > 40-week as #5)
