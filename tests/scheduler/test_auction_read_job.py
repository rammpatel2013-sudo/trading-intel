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
        return [{"date": (date(2026, 11, 1) + timedelta(days=i)).isoformat(), "price": 100 + i} for i in range(35)]


class App:
    _logged_in = True

    def economic_calendar(self, days=7):
        return {"data": [["h"], [["2026-12-07 08:30", "US", "Nonfarm payrolls", "", 165, 90, "", "", "High"]]]}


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
    got = ar.grade_day(None, date(2026, 12, 7), out=tmp_path / "g.json", reads_dir=tmp_path / "auction_reads")
    assert {g["market"] for g in got} == {"ES", "NQ"}
    assert got[0]["grade"]["played"] in ("continuation", "pullback", "counter", "excess", "inside")
    hist = json.loads((tmp_path / "g.json").read_text(encoding="utf-8"))
    assert len(hist) == 2
    again = ar.grade_day(None, date(2026, 12, 7), out=tmp_path / "g.json", reads_dir=tmp_path / "auction_reads")
    assert len(json.loads((tmp_path / "g.json").read_text(encoding="utf-8"))) == len(again) == 2   # replaced, not doubled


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
