"""repeat_patterns job (2026-12-22): writes its own rows, posts once, and nobody else picks the rows up."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from trading_intel.memory.models_positions import FlowPlayer, FlowPlayerSighting, PosPackage
from trading_intel.positions import book_data, whale_board_load
from trading_intel.posts import deliver
from trading_intel.report_pages import repeat_card
from trading_intel.scheduler.jobs import pos_book
from trading_intel.scheduler.jobs import repeat_patterns as J
from trading_intel.timeutils import is_trading_session

LAST = date(2026, 12, 18)


def days_to(last: date, n: int) -> list[date]:
    out, d = [], last
    while len(out) < n:
        if is_trading_session(d):
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def add_day(s: Session, d: date, lots: int = 1200) -> None:
    exp = d + timedelta(days=1)
    while not is_trading_session(exp):
        exp += timedelta(days=1)
    for i in range(3):
        for k, p in ((6620, 0.4), (6720, 1.0)):
            s.execute(text("INSERT INTO tas_prints VALUES (:d,:t,'SPXW',:e,:k,'P',:p,:n,7000,-0.02,0.2)"),
                      {"d": d, "t": datetime(d.year, d.month, d.day, 9, 40, i), "e": exp, "k": k, "p": p, "n": lots // 3})
    s.commit()


@pytest.fixture
def db(monkeypatch, tmp_path):
    eng = create_engine("sqlite://")
    for t in (PosPackage, FlowPlayer, FlowPlayerSighting):
        t.__table__.create(eng)
    sent: list[str] = []
    monkeypatch.setattr(J, "eastern_now", lambda: datetime(2026, 12, 18, 17, 26))
    monkeypatch.setattr(deliver, "send", lambda post, msg, files=(), **k: sent.append(msg) or True)
    monkeypatch.setattr(repeat_card, "write_card", lambda res, out: [])
    monkeypatch.setattr(J, "OUT", tmp_path)
    with Session(eng) as s:
        s.execute(text("CREATE TABLE tas_prints (trade_date DATE, ts TIMESTAMP, root TEXT, expiry DATE, strike REAL, cp TEXT, "
                       "price REAL, size INTEGER, spot REAL, delta REAL, iv REAL)"))
        yield s, sent


def test_finds_posts_once_and_stays_out_of_the_book(db, monkeypatch):
    s, sent = db
    monkeypatch.setattr(J.RP, "bars", lambda ev, **k: {f: {"need": 0.0, "real": 1, "chance": 0.0} for f in ("spread", "single")})
    monkeypatch.setattr(J.RP, "lift", lambda *a: 9.0)
    days = days_to(LAST, 20)
    for d in days[:-1]:
        add_day(s, d)
    add_day(s, LAST, 6000)
    add_day(s, date(2026, 12, 21))                                  # overnight prints of a session not closed yet
    res = J.run(s)
    assert len(res["patterns"]) == 1 and res["sessions"][-1] == LAST and len(sent) == 1 and "New:" in sent[0]
    slug = res["new"][0]
    assert J.run(s)["alerts"] == [] and len(sent) == 1              # same evening again: nothing new, nothing sent
    assert book_data.load_packages(s, LAST) == []
    assert whale_board_load.load_sightings(s, date(2026, 11, 1)) == []
    pos_book.refresh_players(s)
    row = s.execute(text("SELECT status, n_sightings FROM flow_players WHERE slug = :s"), {"s": slug}).one()
    assert tuple(row) == ("repeat", 20)
    assert J.rename(s, slug, "The Daily Seller") and not J.rename(s, "habit-none", "x")
    J.run(s)
    assert s.execute(text("SELECT name, status FROM flow_players WHERE slug = :s"), {"s": slug}).one() == (
        "The Daily Seller", "named")
    from trading_intel.mcp.posbook_tool import repeat_traders

    got = repeat_traders(s, slug, 3)
    assert got["traders"][0]["name"] == "The Daily Seller" and got["trades"][0]["time"] == "09:40"


def test_big_day_and_stopped_alerts(db):
    from tests.positions.test_repeat_patterns import ev, sessions

    days = sessions(date(2026, 11, 16), 25)
    x = [ev(d, [6620, 6720], lots=1000) for d in days]
    res = {"sessions": days, "new": [], "rolls": [], "patterns": {"habit-a": [*x[:-1], ev(days[-1], [6620, 6720], lots=5000)],
                                                                  "habit-b": x[:-3]}}
    got = {(a["kind"], a["slug"]) for a in J.alerts(res)}
    assert got == {("size", "habit-a"), ("stopped", "habit-b")}
    assert J.alerts(res, first_time=False) == []
