"""Weekly / monthly SPX calls (2026-12-20): windows, option odds, lines, scoring, locking, judgment views, cards."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from trading_intel.mcp import week_calls_tools as tools
from trading_intel.memory.models import OiChainEod, Signal, SqueezeMetricsDaily
from trading_intel.memory.models_desk import DeskBar
from trading_intel.report_pages import week_calls_card as card
from trading_intel.scheduler.jobs import week_calls as job
from trading_intel.strategies import week_calls as wc
from trading_intel.timeutils import is_trading_session

FIX = json.loads((Path(__file__).parents[1] / "fixtures" / "week_calls_20261218.json").read_text(encoding="utf-8"))
HIST = [{"date": d, "high": h, "low": lo, "close": c, "gex": g} for d, h, lo, c, g in FIX["daily"]]
BOOK = [tuple(r) for r in FIX["books"]["2026-12-18|2026-12-31"]]
SUN = date(2026, 12, 20)


def sheet(**st):
    p = wc.make("week", wc.window(SUN, "week", is_trading_session), HIST, [tuple(r) for r in FIX["books"]["2026-12-18|2026-12-24"]], date(2026, 12, 24))
    if st:
        for s in ("up", "down"):
            p["break"][s] |= wc.answer("break", s, p["break"][s]["market"], st, "week")
        p["bigger"] = wc.answer("bigger", None, p["bigger"]["market"], st, "week")
    return p


def test_windows():
    w = wc.window(date(2027, 1, 3), "week", is_trading_session)
    assert w["start"] == date(2026, 12, 31) and (w["days"][0], w["days"][-1]) == (date(2027, 1, 4), date(2027, 1, 8))
    m = wc.window(date(2027, 1, 3), "month", is_trading_session)
    assert m["name"] == "January" and m["days"][-1] == date(2027, 1, 29)
    assert wc.window(date(2027, 1, 10), "month", is_trading_session) is None
    # every 2027 month is called exactly once, on the last Sunday before it opens
    got = [wc.window(date(2027, 1, 3) + timedelta(days=7 * i), "month", is_trading_session) for i in range(50)]
    assert [g["name"][:3] for g in got if g] == "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    assert wc.window(date(2027, 3, 28), "month", is_trading_session)["start"] == date(2027, 3, 25)       # Good Friday


def test_option_odds_on_the_real_book():
    o = wc.option_odds(BOOK, 7301.33)
    assert 140 < o["straddle"] < 148                                   # quoted: 81.15 + 64.15
    assert 0.55 < o["up"] < 0.62 and 0.36 < o["bigger"] < 0.44         # Gamma Lab the same day: 60% over 7,296
    assert 7210 < o["lo50"] < 7240 and 7430 < o["hi50"] < 7455         # one quarter of the odds on each side
    ks, cs, _ = wc.price_curve(BOOK, 7301.33)                          # Gamma Lab, same close: 60% / 43% / 11% over these
    assert [round(wc.chance_above(ks, cs, k, 82), 2) for k in (7296, 7364, 7513)] == pytest.approx([0.60, 0.43, 0.11], abs=0.03)
    assert wc.option_odds(BOOK[:6], 7301.33) is None
    assert wc.option_odds([r for r in BOOK if r[0] > 7600], 7301.33) is None


def test_no_rule_means_the_market_odds_and_a_pass():
    p = sheet()                                                        # 12/18 close sits under the 200-day line
    assert p["state"]["below200"] and card.calls_of(p) == []
    assert all(a["ours"] == a["market"] for a in (p["up"], p["bigger"], p["break"]["up"], p["break"]["down"]))
    assert p["bigger"]["watch"]["id"] == "w3"
    assert p["close"] - p["break"]["down"]["line"] <= p["sigma"] + 0.1   # last week's low was 415 points away: capped
    assert p["break"]["down"]["target"] < p["break"]["down"]["line"] < p["close"] < p["break"]["up"]["line"] < p["break"]["up"]["target"]


def test_the_tested_rule_makes_a_call():
    p = sheet(above200=True)
    d, u = p["break"]["down"], p["break"]["up"]
    assert d["status"] == "call" and d["ours"] == pytest.approx(d["market"] - 0.08, abs=0.002) and d["rule"] == "W1"
    assert u["status"] == "pass" and u["watch"]["id"] == "w2"
    assert card.calls_of(p) == ["a break lower runs less often than priced"]


def bars(closes, wick=2.0):
    ds = [date(2026, 12, 21) + timedelta(days=i) for i in range(20)]
    ds = [d for d in ds if is_trading_session(d)]
    return [{"date": d.isoformat(), "close": c, "high": c + wick, "low": c - wick} for d, c in zip(ds, closes, strict=False)]


def test_outcomes_and_points():
    p = sheet(above200=True)
    ln, tg = p["break"]["down"]["line"], p["break"]["down"]["target"]
    assert wc.outcome(p, bars([7300, 7300])) is None                                      # window still open
    calm = wc.outcome(p, bars([7300, 7305, 7300, 7310]))
    assert calm["up"] is True and calm["bigger"] is False and calm["break"] is None
    late = wc.outcome(p, bars([7300, 7300, 7300, ln - 1]))
    assert late["side"] == "down" and late["break"] == "running"                          # three sessions not over
    stall = wc.outcome(p, bars([7300, ln - 1, ln + 5, ln + 9, ln + 9]))
    assert stall["break"] is False
    hit = wc.outcome(p, bars([7300, ln - 1, tg - 1, ln + 9]))
    assert hit["break"] is True and hit["at"] == "2026-12-22"
    row = wc.score(p, stall)[2]
    assert row["points"] > 0 and wc.score(p, hit)[2]["points"] < 0                        # we said it stalls
    assert wc.score(p, calm)[2]["result"] == "not tested" and wc.score(p, calm)[0]["points"] is None
    assert wc.points(0.6, 0.6, True) == 0


def test_view_and_board():
    p = sheet(above200=True)
    res = wc.outcome(p, bars([7300, 7305, 7300, 7310]))
    v = wc.score(p, res, {"who": "Claude", "up": 0.75, "bigger": None})
    assert v[0]["points"] > 0 and v[1]["points"] is None
    ms = [{"who": "Claude", "kind": "week", "start": f"w{i}", "rows": v} for i in range(3)]
    b = wc.board(ms)
    assert b == [{"who": "Claude", "kind": "week", "calls": 3, "windows": 3, "won": 3, "avg": v[0]["points"], "se": 0.0}]


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    for t in (OiChainEod, Signal, SqueezeMetricsDaily, DeskBar):
        t.__table__.create(e)
    f = sessionmaker(e)
    with f() as s:
        for r in HIST:
            d = date.fromisoformat(r["date"])
            s.add(DeskBar(symbol="SPX", date=d, open=r["close"], high=r["high"], low=r["low"], close=r["close"]))
        for k, rows in FIX["books"].items():
            day, exp = (date.fromisoformat(x) for x in k.split("|"))
            for st, cp, b, a in rows:
                s.add(OiChainEod(symbol="SPX", ts=datetime(day.year, day.month, day.day, 16), source="convex_eod", expiry=exp,
                                 strike=st, cp=cp, bid_price=b, ask_price=a))
        s.commit()
    return f


def go(db, now, tmp_path, **kw):
    return job.run(now.date(), now=now, out=tmp_path, session_factory=db, discord=False, **kw)


def test_lock_once_score_and_views(db, tmp_path, monkeypatch):
    monkeypatch.setattr(wc, "START", SUN)
    monkeypatch.setattr("trading_intel.report_pages.fear_kit.shoot", lambda pages, out: ([], []))
    now = datetime(2026, 12, 20, 17, 5)
    a = go(db, now, tmp_path)
    assert len(a["sheets"]) == 1 and not a["missing"] and a["sheets"][0]["expiry"] == "2026-12-24"
    assert go(db, now + timedelta(hours=1), tmp_path)["sheets"][0]["locked_at"] == a["sheets"][0]["locked_at"]
    odds = {"up": 70.0, "bigger": None, "up_then": None, "down_then": 50.0}
    with db() as s:
        assert tools.record(s, now, "Claude", "week", odds, "why")["ok"]
        assert not tools.record(s, now, "claude", "week", odds, "again")["ok"]
        assert not tools.record(s, now, "NAS", "week", odds, "x")["ok"]
        assert not tools.record(s, now, "Gamma Lab", "month", odds, "x")["ok"]
        assert not tools.record(s, datetime(2026, 12, 21, 9, 30), "Gamma Lab", "week", odds, "late")["ok"]
        for i, c in enumerate((7310, 7312, 7315, 7316)):
            s.add(DeskBar(symbol="SPX", date=date(2026, 12, 21 + i), open=c, high=c + 2, low=c - 2, close=c))
        s.commit()
    b = go(db, datetime(2026, 12, 27, 17, 5), tmp_path)
    assert b["fresh"][0]["mark"]["result"]["up"] is True and b["missing"]                  # no 12/24 book in the test data
    assert any(x["who"] == "Claude" and x["avg"] > 0 for x in b["board"])
    assert go(db, datetime(2026, 12, 27, 18, 5), tmp_path)["fresh"] == []                  # marked once


def test_never_locked_after_the_open_and_not_before_the_start(db, tmp_path, capsys):
    assert go(db, datetime(2026, 12, 20, 17, 5), tmp_path) is None
    with db() as s:
        sheets, why = job.lock(s, SUN, datetime(2026, 12, 21, 9, 30), HIST, False)
        assert sheets == [] and "too late" in why[0]
        assert job.rows_of(s, wc.SIGNAL_CALLS) == []


def test_practice_stores_nothing(db, tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr("trading_intel.report_pages.fear_kit.shoot", lambda pages, out: (seen.update(pages) or [], []))
    r = go(db, datetime(2026, 12, 20, 22, 0), tmp_path, practice=True)
    assert [p["kind"] for p in r["sheets"]] == ["week", "month"]
    assert all("PRACTICE" in h for h in seen.values()) and "PRACTICE" in card.text(r)
    with db() as s:
        assert job.rows_of(s, wc.SIGNAL_CALLS) == []


def test_hook_never_raises(monkeypatch):
    monkeypatch.setattr(job, "run", lambda: 1 / 0)
    job.hook()


def test_every_card_builds():
    p = sheet(above200=True)
    res = wc.outcome(p, bars([7300, p["break"]["down"]["line"] - 1, 7290, 7295, 7296]))
    m = {"kind": "week", "first": p["first"], "start": p["start"], "result": res, "sets": [{"who": "NAS", "rows": wc.score(p, res)}]}
    r = {"sunday": "2026-12-27", "practice": False, "sheets": [p], "missing": [], "fresh": [{"plan": p, "mark": m}],
         "board": wc.board([{"who": "NAS", "kind": "week", "start": "x", "rows": m["sets"][0]["rows"]}]), "version": wc.VERSION}
    got = card.pages(r)
    assert [n for n, _ in got] == ["week_calls_2026-12-27_results", "week_calls_2026-12-27_week", "week_calls_2026-12-27_record"]
    assert "runs less often" in card.text(r) and "beat the options market" in card.text(r)
