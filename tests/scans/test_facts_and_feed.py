"""stock_facts (weekly collector) and charts_feed (nightly files) on a small in-memory market."""

from __future__ import annotations

import gzip
import importlib.util
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import trading_intel.memory.models_etf  # noqa: F401
from trading_intel.clients.finra import settlement_dates, short_interest_all
from trading_intel.clients.schwab_quotes import get_market, parse_market
from trading_intel.memory.models import Base, ShortInterestSnapshot
from trading_intel.memory.models_equity import EquityBar, EquityBarWeekOld, EquityProfile
from trading_intel.scheduler.jobs import stock_facts as SF
from trading_intel.timeutils import is_trading_session

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("equity_bars", "equity_profiles", "equity_bars_week_old", "etf_holdings", "earnings_events")
SHORT = ("create table short_interest_snapshots (id integer primary key autoincrement, symbol text, ts date, source text, "
         "short_volume real, total_volume real, short_volume_ratio real, short_volume_ratio_avg real, short_interest real, "
         "avg_daily_volume real, days_to_cover real, settlement_date date, unique (symbol, ts, source))")   # SQLite ids


def _script(name: str):  # noqa: ANN202
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def sf():  # noqa: ANN201
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[t] for t in TABLES])
    with eng.begin() as cx:
        cx.execute(text(SHORT))
    mk = sessionmaker(eng)
    d, days = date(2026, 12, 21), []
    while len(days) < 90:
        if is_trading_session(d):
            days.insert(0, d)
        d -= timedelta(days=1)
    with mk() as s:
        for sym in ("SPY", "RSP", "AAA", "BRK-B", "OLD"):
            px = np.linspace(10, 14, 90)
            for i, day in enumerate(days):
                if sym == "OLD" and i > 80:
                    continue
                c = float(px[i]) * (1.06 if sym == "AAA" and i == 89 else 1)
                s.add(EquityBar(symbol=sym, date=day, open=c, high=c * 1.01, low=c * 0.99, close=c,
                                volume=5_000_000 if sym == "AAA" and i == 89 else 1_000_000))
            s.add(EquityProfile(symbol=sym, name=sym, is_etf=sym in ("SPY", "RSP")))
        s.commit()
    return mk


class Src:
    calls = 0

    def fetch_many(self, syms, fn, label=""):  # noqa: ANN001, ANN201
        return {s: fn(s) for s in syms}

    def shares_float(self, s):  # noqa: ANN001, ANN201
        return {"floatShares": 40e6, "outstandingShares": 50e6}

    def income(self, s, limit=6):  # noqa: ANN001, ANN201
        return [{"date": "2026-09-30", "revenue": 130, "epsDiluted": 2}, {"date": "2025-09-30", "revenue": 100, "epsDiluted": 1}]

    def old_bars(self, s, a, b):  # noqa: ANN001, ANN201
        Src.calls += 1
        if a.startswith("1985"):
            return []
        return [{"date": f"2022-12-{d}", "open": 50, "high": 60 + d, "low": 40, "close": 50, "volume": 10} for d in (27, 28, 29)] \
            + [{"date": "2023-01-03", "open": 50, "high": 51, "low": 49, "close": 50, "volume": 10}]


def _short(settle: date) -> list[dict]:
    if settle > date(2026, 11, 30):
        return []                              # the newest date is not published yet
    return [{"symbolCode": c, "currentShortPositionQuantity": 8e6, "averageDailyVolumeQuantity": 1e6,
             "daysToCoverQuantity": 8} for c in ("AAA", "BRK.B", "OLD")]


def test_facts_fill_every_stock_once(sf) -> None:  # noqa: ANN001
    with sf() as s:
        got = SF.run(s, src=Src(), day=date(2026, 12, 22), short=_short)
        assert got["names"] == 3 and got["short"]["settle"] == "2026-11-30" and got["short"]["rows"] == 3
        p = s.get(EquityProfile, "BRK-B")
        assert (p.shares_float, p.shares_out, p.sales_yoy, p.eps_yoy) == (40e6, 50e6, 30.0, 100.0)
        w = s.execute(select(EquityBarWeekOld).where(EquityBarWeekOld.symbol == "AAA")).scalars().all()
        assert [(x.week, x.high, x.volume) for x in w] == [(date(2022, 12, 26), 89.0, 30)]      # no 2023 day inside
        assert s.get(EquityProfile, "SPY").shares_out is None
        n, Src.calls = Src.calls, 0
        again = SF.run(s, src=Src(), day=date(2026, 12, 22), short=_short)
        assert n and Src.calls == 0 and again["short"]["rows"] == 0                             # nothing pulled twice
        assert s.query(ShortInterestSnapshot).count() == 3


def test_history_is_pulled_again_after_a_split(sf) -> None:  # noqa: ANN001
    with sf() as s:
        SF.run(s, src=Src(), day=date(2026, 12, 22), only=["history"])
        s.add(EquityBar(symbol="AAA", date=date(2023, 1, 3), open=25, high=25, low=25, close=25, volume=1))
        s.add(EquityBar(symbol="OLD", date=date(2023, 1, 3), open=50, high=50, low=50, close=50, volume=1))
        s.commit()
        assert SF.need_history(s, ["AAA", "OLD"]) == ["AAA"]


def test_feed_writes_charts_and_scans(sf, tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    C = _script("charts_feed")
    monkeypatch.setattr(C, "DATA", tmp_path)
    with sf() as s:
        SF.run(s, src=Src(), day=date(2026, 12, 22), short=_short)
    res = C.build(sf)
    ix = json.loads((tmp_path / "charts/index.json").read_text())
    assert ix["day"] == "2026-12-21" and res["names"] == len(ix["s"]) == 4                      # OLD has no price today
    hits = {z["id"]: [ix["s"][i] for i in z["hits"]] for z in ix["scans"]}
    assert hits["my4"] == ["AAA"] and hits["sb4"] == ["AAA"]                                    # funds never in a scan
    j = ix["s"].index("AAA")
    assert ix["t"]["short"][j] == 20.0 and ix["t"]["float"][j] == 40.0
    assert ix["t"]["cap"][j] == round(ix["t"]["px"][j] * 50)
    assert ix["t"]["ath"][j] == 89.0                                                            # from the 2022 weeks
    one = json.loads((tmp_path / "charts/s/AAA.json").read_text())
    assert len(one["d"]["t"]) == 90 and one["w"]["h"][0] == 89.0
    raw = np.frombuffer(gzip.decompress((tmp_path / "charts/pack.bin.gz").read_bytes()), dtype="<f4")
    assert raw.size == 5 * 4 * 90 and (tmp_path / "charts.html").exists()


def test_settlement_dates_and_paging() -> None:
    assert settlement_dates(date(2026, 12, 22), 3) == [date(2026, 12, 15), date(2026, 11, 30), date(2026, 11, 13)]
    pages = [[{"symbolCode": "A"}] * 3, [{"symbolCode": "B"}]]

    class R:
        status_code = 200

        def __init__(self, rows):  # noqa: ANN001
            self.rows = rows

        def raise_for_status(self) -> None: ...

        def json(self):  # noqa: ANN201
            return self.rows

    assert len(short_interest_all(date(2026, 11, 30), post=lambda *a, **k: R(pages.pop(0)), page=3)) == 4

    def dead(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise OSError("down")

    assert short_interest_all(date(2026, 11, 30), post=dead) == []


def test_market_pull_stops_at_slow_down() -> None:
    row = {"quote": {"lastPrice": 10, "openPrice": 9, "highPrice": 11, "lowPrice": 8, "closePrice": 9.5,
                     "totalVolume": 7, "tradeTime": 1}}
    assert parse_market({"BRK/B": row, "X": {"quote": {}}})["BRK-B"]["vol"] == 7
    asked = []

    class Http:
        def get(self, url, params, headers, timeout):  # noqa: ANN001, ANN201
            asked.append(params["symbols"])
            code = 200 if len(asked) < 3 else 429

            class R:
                status_code = code

                def json(self):  # noqa: ANN201
                    return {s: row for s in params["symbols"].split(",")}

            return R()

    class Auth:
        def access_token(self) -> str:
            return "t"

    q, seen = get_market([f"S{i}" for i in range(10)], auth=Auth(), http=Http(), batch=2)
    assert len(q) == 4 and seen == {"200": 2, "429": 1} and len(asked) == 3


def test_probe_waits_and_judges() -> None:
    P = _script("schwab_market_probe")
    slept = []
    assert P.wait_for_open(datetime(2026, 12, 22, 9, 0), slept.append) and slept == [2700]
    assert not P.wait_for_open(datetime(2026, 12, 25, 10, 0), slept.append)
    ok = {"s": 12, "answers": {"200": 27}, "priced": 5000, "traded": 4900, "feed_age": 4}
    assert P.verdict([ok], 5100, 3)["pass"]
    assert not P.verdict([ok, {**ok, "answers": {"200": 5, "429": 1}}], 5100, 3)["pass"]
    assert not P.verdict([{**ok, "feed_age": 90}], 5100, 3)["pass"]
    assert not P.verdict([], 5100, 3)["pass"]


def test_stages_in_the_feed(sf, tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    C = _script("charts_feed")
    monkeypatch.setattr(C, "DATA", tmp_path)
    (tmp_path / "stock").mkdir()
    days = [date(2026, 12, 21) - timedelta(days=k) for k in range(120) if (date(2026, 12, 21) - timedelta(days=k)).weekday() < 5]
    for sym, step in (("SPY", 0.0), ("AAA", 0.01)):
        bars = [[f"{d} {t}", 0, 0, 0, 0, 1000 + k] for k, (d, t) in enumerate((d, t) for d in reversed(days) for t in ("09:30", "13:30"))]
        for k, b in enumerate(bars):
            b[1:5] = [100 * (1 + step) ** k] * 4
        (tmp_path / "stock" / f"{sym}.json").write_text(json.dumps({"h4": bars}))
    C.build(sf)
    ix = json.loads((tmp_path / "charts/index.json").read_text())
    j = ix["s"].index("AAA")
    assert ix["t"]["sth"][j] == 2 and ix["lab"]["H"][j].startswith("2") and ix["nxt"]["H"][j] < 1e6
    assert ix["t"]["sth"][ix["s"].index("BRK-B")] is None                       # no 4-hour bars: no stage, no error
    st = json.loads((tmp_path / "charts/s/AAA.json").read_text())["st"]
    assert st["H"][-1][1] == 2 and st["H"][0][0] % 86400 == 9.5 * 3600 and st["D"][-1][1] == 2
