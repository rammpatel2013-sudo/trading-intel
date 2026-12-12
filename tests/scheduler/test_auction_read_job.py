"""auction_read end to end on fake data: page builds, JSON keeps, the grade scores (2026-12-05)."""

import json
import math
from datetime import date, datetime, timedelta

import pytest

from trading_intel.auction import context as cx
from trading_intel.auction import levels as lv
from trading_intel.scheduler.jobs import auction_read as ar
from tests.auction.fakes import bars, chain

NOW = datetime(2026, 12, 7, 8, 10)


@pytest.fixture()
def fake_world(monkeypatch):
    es = bars(date(2026, 11, 8), 30, 7400, 1, 0.2)
    nq = bars(date(2026, 11, 8), 30, 27000, 3, 0.5)
    db = {"ES": es, "NQ": nq,
          "SPX": [{**b, "open": b["open"] - 8, "high": b["high"] - 8, "low": b["low"] - 8, "close": b["close"] - 8} for b in es],
          "NDX": [{**b, "open": b["open"] - 30, "high": b["high"] - 30, "low": b["low"] - 30, "close": b["close"] - 30} for b in nq]}
    monkeypatch.setattr(cx, "load_bars", lambda s, sym, since: [b for b in db[sym] if b["ts"] >= since])

    def load_chain(s, sym, before):
        last = [b for b in db[sym] if b["ts"] < before and b["ts"].hour == 15][-1]
        return datetime.combine(last["ts"].date(), datetime.min.time()).replace(hour=16, minute=5), last["close"], \
            chain(last["ts"].date(), last["close"])

    monkeypatch.setattr(lv, "load_chain", load_chain)
    monkeypatch.setattr(cx, "rr_history", lambda s, sym: [-5 + i * 0.05 for i in range(60)])
    return db


class Cboe:
    def index_history(self, name):
        return [(date(2026, 11, 1) + timedelta(days=i), 20 * (1 + 0.05 * math.sin(i / 3))) for i in range(36)]


class CV:
    def fmp(self, ep, p):
        if ep == "quote":
            return [{"price": 100.4, "previousClose": 100, "timestamp": datetime(2026, 12, 7, 13).timestamp()}]
        if ep == "historical-chart/1hour":
            if p["symbol"].startswith("^G"):       # US cash index: last trade Friday -> "not open" on Monday 08:10
                return [{"date": "2026-12-04 15:00:00", "close": 7300.0}]
            return [{"date": "2026-12-07 07:00:00", "close": 101.0}, {"date": "2026-12-07 09:00:00", "close": 999.0}]
        return [{"date": (date(2026, 11, 1) + timedelta(days=i)).isoformat(), "price": 100 + i} for i in range(37)]


class App:
    _logged_in = True

    def economic_calendar(self, days=7):     # vendor times are UTC: 13:30 UTC = 08:30 ET
        return {"data": [["h"], [["2026-12-07T13:30", "US", "Nonfarm payrolls", "", 165, 90, "", "", "High"]]]}


def test_build_save_and_grade(fake_world, tmp_path, monkeypatch):
    data = ar.build(None, CV(), Cboe(), App(), now=NOW, bank=False)
    assert set(data["markets"]) == {"ES", "NQ"}
    es = data["markets"]["ES"]
    assert es["headline"].endswith("is the line.") and "Nonfarm payrolls" in es["headline"]
    assert len(es["scenarios"]["list"]) == 4 and es["lean"] in ("up", "down", "both")
    assert es["scenarios"]["line"]["lo"] < es["last"]
    html_path, js_path = ar.save(data, tmp_path)
    page = html_path.read_text(encoding="utf-8")
    assert "<script" not in page and "Four ways today resolves in ES" in page and "NQ level ladder" in page
    js = json.loads(js_path.read_text(encoding="utf-8"))
    assert "bars" not in js["markets"]["ES"] and js["markets"]["ES"]["spec"]["symbol"] == "ES"
    # 2026-12-11 "Where the value went": built from the bars, in the page and the JSON; no SPX snapshots here (fake db)
    assert es["structure"] and es["structure"]["comp"]["sessions"] >= 10 and es["structure"]["options"] is None
    assert 'id="value-es"' in page and 'id="value-nq"' in page
    assert js["markets"]["ES"]["structure"]["poc_rank"] >= 1 and "struct_bars" not in js["markets"]["ES"]
    got = ar.grade_day(None, date(2026, 12, 7), out=tmp_path / "g.json", reads_dir=tmp_path / "auction_reads")
    assert {g["market"] for g in got} == {"ES", "NQ"}
    assert got[0]["grade"]["played"] in ("continuation", "pullback", "counter", "excess", "inside")
    hist = json.loads((tmp_path / "g.json").read_text(encoding="utf-8"))
    assert len(hist) == 2
    again = ar.grade_day(None, date(2026, 12, 7), out=tmp_path / "g.json", reads_dir=tmp_path / "auction_reads")
    assert len(json.loads((tmp_path / "g.json").read_text(encoding="utf-8"))) == len(again) == 2   # replaced, not doubled


def test_world_tape_from_hourly_bars():
    w = cx.world(CV(), NOW, [])
    us = {r["label"]: r for r in w["United States"]}
    assert us["S&P 500"]["open"] is False                         # no trade yet today
    es = us["ES futures"]
    assert es["open"] and es["last"] == 101.0                       # the 09:00 bar is after 08:10 -> ignored
    assert es["move"] == pytest.approx(100 * (101.0 / 135 - 1))    # vs the last daily close before today (12/06 = 135)
    y = {r["label"]: r for r in w["Government yields"]}["US 10-year"]
    assert y["move"] == pytest.approx((101.0 - 135) * 100)          # yields move in basis points


def test_world_tape_falls_back_to_15min_bars():
    """FMP hourly comes back empty for futures / commodities / FX (2026-12-10): the 15-minute bars fill the row, and
    with no daily closes the previous close is the last bar of the day before."""
    asked = []

    class CV15:
        def fmp(self, ep, p):
            asked.append((ep, p["symbol"]))
            if ep == "historical-chart/1hour":
                if p["symbol"] == "^N225":        # Tokyo clock: 12/07 15:00 JST = 12/07 01:00 ET, before 08:10 ET
                    return [{"date": "2026-12-04 15:00:00", "close": 58000.0},
                            {"date": "2026-12-07 15:00:00", "close": 59000.0}]
                if p["symbol"] == "CLUSD":
                    raise RuntimeError("CVForge GET /fmp/stable/historical-chart/1hour -> 502")   # as on the NAS
                return [{"date": "2026-12-07 07:00:00", "close": 101.0}]
            if ep == "historical-chart/15min":
                return [{"date": "2026-12-04 16:45:00", "close": 80.0}, {"date": "2026-12-07 08:00:00", "close": 82.0},
                        {"date": "2026-12-07 08:15:00", "close": 99.0}]      # 08:15 is after 08:10 -> ignored
            if p["symbol"] == "CLUSD":
                raise RuntimeError("no daily closes")
            return [{"date": (date(2026, 11, 1) + timedelta(days=i)).isoformat(), "price": 100 + i} for i in range(37)]

    gaps: list[str] = []
    w = cx.world(CV15(), NOW, gaps)
    wti = {r["label"]: r for r in w["Energy"]}["WTI crude"]
    assert wti["last"] == 82.0 and wti["open"] and wti["move"] == pytest.approx(2.5)   # vs 80 (Fri 16:45 bar)
    assert wti["spark"] == []                                   # no daily closes -> no sparkline, row still shows
    assert ("historical-chart/15min", "CLUSD") in asked and ("historical-chart/15min", "^GSPC") not in asked
    assert not any("Energy" in g for g in gaps)
    nk = {r["label"]: r for r in w["Asia-Pacific"]}["Nikkei 225"]
    assert nk["last"] == 59000.0 and nk["open"] is True             # today's Tokyo session, not yesterday's close
    assert nk["move"] == pytest.approx(100 * (59000 / 135 - 1))       # vs the daily close before the Tokyo session day


def test_foreign_bar_clock():
    assert cx._to_et(datetime(2026, 12, 10, 9, 0), "^N225") == datetime(2026, 12, 9, 19, 0)     # JST -> ET
    assert cx._to_et(datetime(2026, 12, 10, 9, 0), "^GDAXI") == datetime(2026, 12, 10, 3, 0)    # CET -> ET
    assert cx._to_et(datetime(2026, 12, 10, 9, 0), "CLUSD") == datetime(2026, 12, 10, 9, 0)     # already ET


def test_calendar_times_to_eastern_and_noise_dropped():
    class A:
        _logged_in = True

        def economic_calendar(self, days=7):
            return {"data": [["h"], [["2026-12-08T13:30", "US", "Balance of Trade", "", -105, None, "", "", "Medium"],
                                     ["2026-12-07T20:30", "US", "CFTC S&P 500 speculative net positions", "", 1, None, "",
                                      "", "Medium"]]]}
    cal = cx.calendar(A(), date(2026, 12, 7), [])
    conv = [c for c in cal if c["src"] == "convex"]
    assert [c["when"] for c in conv] == ["2026-12-08 08:30"] and "CFTC" not in str(cal)


def test_spot_at_uses_bar_before_the_book():
    cash = [{"ts": datetime(2026, 12, 4, 15, 45), "close": 7301.0}, {"ts": datetime(2026, 12, 4, 16, 0), "close": 7299.0}]
    assert ar.spot_at(cash, datetime(2026, 12, 4, 16, 5)) == 7299.0
    assert ar.spot_at(cash, datetime(2026, 12, 4, 16, 0)) == 7301.0
    assert ar.spot_at(cash, None) is None


def test_basis_and_event():
    t = datetime(2026, 12, 4, 15, 45)
    assert ar.basis_of([{"ts": t, "close": 7308.0}], [{"ts": t, "close": 7300.0}], "2026-12-04") == 8.0
    assert ar.event_today([{"when": "2026-12-07 08:30", "event": "Payrolls", "impact": "High"}], date(2026, 12, 7)) \
        == "Payrolls at 08:30 ET"


def test_replay_cuts_to_the_past(fake_world, tmp_path):
    t = datetime(2026, 12, 4, 8, 3)
    data = ar.build(None, CV(), Cboe(), App(), now=t, bank=False, replay=True)
    es = data["markets"]["ES"]
    assert es["rows"][-1]["day"] == "2026-12-03"                     # Friday's session is not seen
    assert data["world"] == {} and any("replay" in g for g in data["gaps"])
    assert all(v["date"] < "2026-12-04" for v in data["vol"].values())
    html_path, _ = ar.save(data, tmp_path, page_name="auction_replay_20261204.html", latest=False)
    assert html_path.exists() and not (tmp_path / "auction_read.json").exists()
    assert (tmp_path / "auction_reads" / "20261204.json").exists()
