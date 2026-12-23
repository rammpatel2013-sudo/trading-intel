"""surface_read job (2026-12-20) on real NAS books 12/10-12/18 (tests/fixtures/surface_read_20261218.json)."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from trading_intel.report_pages import surface_read_card as card
from trading_intel.scheduler.jobs import surface_read as job

FX = Path(__file__).resolve().parents[1] / "fixtures" / "surface_read_20261218.json"


def load():
    d = json.loads(FX.read_text())
    closes = {date.fromisoformat(k): v for k, v in d["closes"].items()}
    books: dict = defaultdict(lambda: defaultdict(list))
    for day, e, k, cp, iv, oi in d["rows"]:
        books[date.fromisoformat(day)][date.fromisoformat(e)].append({"strike": k, "cp": cp, "iv": iv, "oi": oi})
    days = sorted(books)
    return days, closes, {d: dict(v) for d, v in books.items()}


def test_1217_matches_the_tier1alpha_read():
    days, closes, books = load()
    p = job.build([d for d in days if d <= date(2026, 12, 17)], closes, books)
    t = p["t"]
    assert p["expiry"] == "2027-01-15" and p["prev_day"] == "2026-12-16"
    assert t["insurance"] > 1.0 and t["upside"] < -1.5 and -1.0 < t["at_price"] < -0.3    # chart: +1.2 / -2.6 / -0.6
    assert p["v"]["key"] == "rally_not_trusted" and p["v"]["wrong_way"]
    assert p["next"]["expiry"] == "2027-02-19"


def test_1218_payload_trend_and_bottom():
    days, closes, books = load()
    p = job.build(days, closes, books, {"state": "buy", "headline": "x", "event": None})
    assert p["day"] == "2026-12-18" and len(p["trend"]) == 5 and p["trend"][-1]["day"] == "2026-12-18"
    assert p["bottom"]["state"] == "buy"


def test_thin_data_returns_none():
    days, closes, books = load()
    assert job.build(days[-1:], closes, books) is None
    assert job.build(days, closes, {d: {} for d in days}) is None


def test_cards_and_text():
    days, closes, books = load()
    p = job.build([d for d in days if d <= date(2026, 12, 17)], closes, books, {"state": "wait"})
    pages = card.render_cards(p)
    assert len(pages) == 4 and all("<script" not in x for x in pages)
    assert "RALLY NOT TRUSTED" in pages[0] and "Jan-15" in pages[0] and "WAIT" in pages[2]
    assert "Last 5 sessions" in pages[3] or "Last 4 sessions" in pages[3]
    txt = card.discord_text(p)
    assert len(txt) < 1990 and "**Bottom watch:** wait" in txt and "−" not in txt
    assert json.dumps(p, default=str)


# ---------------------------------------------------------------- 2026-12-22: late SPX close + VIX cards, on a real DB
def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory import models, models_equity  # noqa: F401
    from trading_intel.memory.models import OiChainEod, VixData
    from trading_intel.memory.models_equity import EquityBar

    eng = create_engine("sqlite://")
    for t in (OiChainEod, VixData, EquityBar):
        t.__table__.create(eng)
    return Session(eng)


def test_late_spx_close_is_taken_from_the_house_order(monkeypatch):
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.positions import book_data
    from trading_intel.scheduler.jobs import bottom_watch

    s = _db()
    s.add(EquityBar(symbol="SPX", date=date(2026, 12, 21), close=7349.16))
    s.commit()
    monkeypatch.setattr(book_data, "close_on", lambda _s, d: 7316.91 if d == date(2026, 12, 22) else None)
    want = {date(2026, 12, 21): 7349.16, date(2026, 12, 22): 7316.91}
    assert job.load_closes(s, list(want)) == want
    assert bottom_watch.load_closes(s, date(2026, 12, 22)) == want
    assert date(2026, 12, 20) not in bottom_watch.load_closes(s, date(2026, 12, 20))      # Sunday: nothing made up


def test_vix_part_reads_the_owner_tables(monkeypatch):
    import gzip
    from datetime import datetime

    from trading_intel.greeks import defs
    from trading_intel.memory.models import OiChainEod, VixData
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.positions import book_data

    d = json.loads(gzip.open(FX.parent / "vix_points_20261222.json.gz").read())
    s = _db()
    s.add_all([OiChainEod(id=i, symbol="SPX", ts=datetime.fromisoformat(f"{a}T16:00"), source=f"od_full:{root}",
                          expiry=date.fromisoformat(e), strike=k, cp=cp, bid_price=b, ask_price=q)
               for i, (a, root, e, k, cp, b, q) in enumerate(d["rows"])])
    s.add_all([VixData(date=date.fromisoformat(k), vix=v) for k, v in d["vix"].items()])
    s.add_all([EquityBar(symbol="SPX", date=date.fromisoformat(k), close=v) for k, v in d["closes"].items() if v and k < "2026-12-22"])
    s.commit()
    monkeypatch.setattr(book_data, "close_on", lambda _s, x: 7316.91 if x == date(2026, 12, 22) else None)
    monkeypatch.setattr(defs, "load_rate_curve", lambda *_: defs.LAST_RESORT)
    p = job.vix_part(s, date(2026, 12, 22))
    assert p["base"] == "2026-12-15" and p["week"]["total"] < -8 and p["one"] is not None
    assert job.vix_part(s, date(2026, 12, 18)) is None                                       # no quotes that night: no cards


def test_load_levels_reads_each_owner_table():
    from datetime import datetime

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory.models import SdLevel, WallLevel
    from trading_intel.memory.models_positions import PosBookDaily

    eng = create_engine("sqlite://")
    for t in (SdLevel, WallLevel, PosBookDaily):
        t.__table__.create(eng)
    s, d = Session(eng), date(2026, 12, 22)
    s.add_all([PosBookDaily(date=date(2026, 12, 21), symbol="SPX", root="SPXW", expiry=date(2026, 12, 31), strike=k, cp="P", mm_gamma_usd_1pct=g)
               for k, g in ((7250.0, -2.9e9), (7300.0, -5e9), (7500.0, 7e8), (6000.0, -9e9))])                  # 7,300 = too close, 6,000 = too far
    s.add_all([WallLevel(symbol="SPX", ts=t, book="eod", dte_max=30, call_wall=c, put_wall=7000.0) for t, c in ((date(2026, 12, 21), 7400.0), (date(2026, 12, 2), 7900.0))])
    s.add_all([SdLevel(symbol="SPX", ts=datetime(2026, 12, 22, 16), book="week_n", gamma_flip=7272.8),
               SdLevel(symbol="SPX", ts=datetime(2026, 12, 22, 15, 59), book="week", vanna_zero=7398.9)])
    s.commit()
    assert job.load_levels(s, d, 7316.91) == [(7250.0, "dealers most short"), (7500.0, "dealers most long"), (7400.0, "call wall"),
                                             (7000.0, "put wall"), (7275.0, "flip"), (7400.0, "zero-vanna line")]
    assert job.load_levels(s, date(2027, 1, 20), 7316.91) == []                                                  # old books are not used
