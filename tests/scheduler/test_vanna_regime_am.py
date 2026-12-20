"""vanna_regime_am + vanna_regime_view (2026-12-20): pull -> store (sd_levels 'am835') -> show (page data from the DB)."""
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from trading_intel.dashboard import vanna_regime_view as view
from trading_intel.greeks import vanna_regime as VR
from trading_intel.memory.models import Base
from trading_intel.scheduler.jobs import vanna_regime_am as job

DAY = date(2026, 12, 17)


def test_legs_from_book_drops_am_contracts_settling_that_morning():
    book = {("SPX", DAY, 7000.0, "C"): {"oi": 10, "iv": 20.0}, ("SPXW", DAY, 7000.0, "C"): {"oi": 5, "iv": 0.2},
            ("SPX", DAY + timedelta(days=30), 7000.0, "P"): {"oi": 7, "iv": 0.21}}
    legs = job.legs_from_book(book, DAY)
    assert {(g["fam"], g["e"]) for g in legs} == {("PM", DAY), ("AM", DAY + timedelta(days=30))}
    pm = [g for g in legs if g["fam"] == "PM"][0]
    assert pm["cOI"] == 5 and pm["cIV"] == 0.2
    assert [g for g in legs if g["fam"] == "AM"][0]["pIV"] == 0.21


def _db():
    eng = create_engine("sqlite://")
    names = ("sd_levels", "oi_chain_eod", "greeks_snapshots", "macro_series", "tas_crowd_minute")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[n] for n in names])
    with eng.begin() as c:
        c.execute(text("CREATE TABLE equity_bars (symbol TEXT, date DATE, close FLOAT)"))
    return eng


def test_write_am_then_page_reads_only_the_store(tmp_path, monkeypatch):
    eng = _db()
    with eng.begin() as c:
        for d, px in ((DAY - timedelta(days=1), 7000.0), (DAY, 7050.0)):
            c.execute(text("INSERT INTO equity_bars VALUES ('SPX', :d, :p)"), {"d": d, "p": px})
        c.execute(text("INSERT INTO greeks_snapshots (symbol, ts, spot, source) VALUES ('SPX', :t, 7000.0, 'convex')"),
                  {"t": datetime(2026, 12, 16, 16, 5)})
        for e_days in (1, 3, 10):
            for k in range(6800, 7201, 50):
                for cp in ("C", "P"):
                    c.execute(text("INSERT INTO oi_chain_eod (symbol, ts, expiry, strike, cp, oi, iv, source) VALUES "
                                   "('SPX', :ts, :e, :k, :cp, 1000, 0.2, 'convex_am')"),
                              {"ts": datetime(2026, 12, 17), "e": DAY + timedelta(days=e_days), "k": k, "cp": cp})
        c.execute(text("INSERT INTO tas_crowd_minute (trade_date, minute, root, expiry, strike, cp, bucket, n_prints, "
                       "buy_contracts, sell_contracts, other_contracts, buy_premium, sell_premium, signed_delta) VALUES "
                       "(:d, :m, 'SPXW', :d, 7000, 'C', 'crowd', 1, 1, 0, 0, 3000000, 1000000, 0)"),
                  {"d": DAY, "m": datetime(2026, 12, 17, 10, 1)})
    with Session(eng) as s:
        assert job.write_am(s, DAY)
        assert job.write_am(s, DAY)                                  # re-run replaces, never duplicates
        n = s.execute(text("SELECT count(*), max(vex_near_bn), max(spot) FROM sd_levels WHERE book = 'am835'")).one()
        assert n[0] == 1 and n[1] is not None and n[2] == 7000.0      # spot = the AM book's prior close
        monkeypatch.setattr(view, "PAGE_SRC", tmp_path / "missing.html")
        out = view.write_page(s, tmp_path)
    import json

    data = json.loads(out.read_text())
    row = data["daily"][0]
    assert row["t"] == DAY.isoformat() and row["price"] == 7050.0
    assert row["prem_signed"] == 2.0 and row["bottom"] is False
    assert set(VR.COLS) <= set(row)
    assert data["intraday"] == []
