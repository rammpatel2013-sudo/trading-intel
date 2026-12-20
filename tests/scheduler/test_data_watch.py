"""data_watch (2026-11-25): a table with no row for the last session is reported stale."""

from datetime import date, datetime

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from trading_intel.scheduler.jobs import data_watch as dw


def test_last_session_skips_weekend_and_holiday():
    assert dw.last_session(datetime(2026, 11, 25, 23, 0)) == date(2026, 11, 25)
    assert dw.last_session(datetime(2026, 11, 25, 12, 0)) == date(2026, 11, 24)
    assert dw.last_session(datetime(2026, 11, 26, 23, 0)) == date(2026, 11, 25)  # Thanksgiving
    assert dw.last_session(datetime(2026, 11, 30, 9, 0)) == date(2026, 11, 27)  # Monday morning -> Friday


def test_run_flags_stale_and_missing(monkeypatch):
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE fresh_t (trade_date DATE)"))
        c.execute(text("CREATE TABLE old_t (trade_date DATE)"))
        c.execute(text("INSERT INTO fresh_t VALUES ('2026-11-25')"))
        c.execute(text("INSERT INTO old_t VALUES ('2026-11-20')"))
    monkeypatch.setattr(dw, "tape_size", lambda s, d: {"table": "tape", "status": "ok"})
    monkeypatch.setattr(dw, "WATCH", (
        ("fresh_t", "trade_date", "", 0, "a"),
        ("old_t", "trade_date", "", 0, "b"),
        ("gone_t", "trade_date", "", 0, "c"),
    ))
    with Session(eng) as s:
        res = dw.run(s, day=date(2026, 11, 25))
    st = {t["table"]: t["status"] for t in res["tables"] if t["table"] != "tape"}
    assert st == {"fresh_t": "ok", "old_t": "stale", "gone_t": "error"}
    assert res["stale"] == ["old_t", "gone_t"] and not res["ok"]
    assert "old_t" in dw.render_html(res)


def test_thin_day_is_flagged(monkeypatch):
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE t (trade_date DATE)"))
        for d in ("2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24"):
            for _ in range(10):
                c.execute(text("INSERT INTO t VALUES (:d)"), {"d": d})
        c.execute(text("INSERT INTO t VALUES ('2026-11-25')"))
    monkeypatch.setattr(dw, "WATCH", (("t", "trade_date", "", 0, "a"),))
    monkeypatch.setattr(dw, "tape_size", lambda s, d: {"table": "tape", "status": "ok"})
    with Session(eng) as s:
        res = dw.run(s, day=date(2026, 11, 25))
    assert res["tables"][0]["status"] == "thin" and res["tables"][0]["rows"] == 1
    assert res["tables"][0]["rows_normal"] == 10 and res["stale"] == ["t"]


def test_tape_size_flags_a_thin_spx_tape():
    """2026-12-20: 10/27 had 655 SPX prints vs ~640k normal - the presence check passed; the size check must not."""
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE tas_daily_flow (trade_date DATE, root TEXT, prints INTEGER)"))
        for d, n in (("2026-10-20", 600000), ("2026-10-21", 640000), ("2026-10-22", 620000), ("2026-10-23", 650000)):
            c.execute(text("INSERT INTO tas_daily_flow VALUES (:d, 'SPXW', :n)"), {"d": d, "n": n})
        c.execute(text("INSERT INTO tas_daily_flow VALUES ('2026-10-27', 'SPXW', 655)"))
    with Session(eng) as s:
        thin = dw.tape_size(s, date(2026, 10, 27))
        ok = dw.tape_size(s, date(2026, 10, 23))
    assert thin["status"] == "thin" and thin["rows"] == 655 and thin["rows_normal"] == 630000
    assert ok["status"] == "ok"
