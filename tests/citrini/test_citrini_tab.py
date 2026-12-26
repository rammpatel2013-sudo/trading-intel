"""Letters > Citrini (2026-12-25): the list, the buy price, shorts, the job, and foreign names kept out of price scans."""

import json
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel import citrini as C
from trading_intel.citrini.tab import build, name_row
from trading_intel.memory.models_equity import EquityBar, EquityFundamental
from trading_intel.scheduler.jobs import citrini_tab as J

BUY, NEXT = date(2026, 12, 24), date(2026, 12, 28)


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    for t in (EquityBar, EquityFundamental):
        t.__table__.create(eng)
    with Session(eng) as s:
        yield s


def _add(s, sym, *bars):
    for d, c in bars:
        s.add(EquityBar(symbol=sym, date=d, close=c))


def test_the_list():
    assert len(C.IDEAS) == 27
    assert sum(1 for i in C.IDEAS if not i.names) == 2          # the rates hedge and the yuan are not stocks
    for i in C.IDEAS:
        assert len({s for s, _, _ in i.names}) == len(i.names), i.name
        assert all(side in (1, -1) for _, _, side in i.names)
    assert all(C.currency(s) for s in C.symbols())
    assert "BRK-B" not in C.FOREIGN and "WIZZ.L" in C.FOREIGN


def test_buy_price_is_the_dec_24_close_and_a_short_gains_when_it_falls():
    bars = [(date(2026, 12, 23), 90.0), (BUY, 100.0), (NEXT, 95.0)]
    r = name_row("AAOI", "x", -1, bars)
    assert (r["buy"], r["now"], r["gain"], r["d1"], r["d5"]) == (100.0, 95.0, 5.0, 5.0, None)
    assert name_row("TSN", "x", 1, bars)["gain"] == -5.0


def test_closed_foreign_market_uses_the_last_close_and_a_stale_one_has_no_price():
    assert name_row("G24.DE", "x", 1, [(date(2026, 12, 23), 91.1)])["buy"] == 91.1
    assert name_row("G24.DE", "x", 1, [(date(2026, 12, 1), 91.1)])["buy"] is None
    assert name_row("G24.DE", "x", 1, [(NEXT, 91.1)])["buy"] is None


def test_build_average_vs_spy_and_line(session):
    _add(session, "SPY", (BUY, 700.0), (NEXT, 707.0))
    _add(session, "CMCSA", (BUY, 30.0), (NEXT, 33.0))
    _add(session, "VSNT", (BUY, 40.0), (NEXT, 42.0))
    session.commit()
    o = build(session, NEXT)
    i = next(x for x in o["ideas"] if x["name"] == "Comcast vs Versant")
    assert i["gain"] == 2.5 and i["vs_spy"] == 1.5 and i["line"] == [0.0, 2.5]      # (+10 long, -5 short) / 2
    assert o["asof"] == "2026-12-28" and o["spy"] == 1.0 and "TSN" in o["missing"]


def test_job_pulls_only_names_without_the_bar_and_writes_the_page(session, tmp_path):
    _add(session, "SPY", (BUY, 700.0))
    _add(session, "TSN", (BUY, 60.0))
    session.commit()
    asked = []

    class Src:
        def bars(self, s, start):
            return [{"date": "2026-12-24", "close": 50.0}]

        def fetch_many(self, syms, fn, label=""):
            asked.extend(syms)
            return {s: fn(s) for s in syms}

    out = J.run(session, src=Src(), day=BUY, out_dir=tmp_path)
    assert "TSN" not in asked and "SPY" not in asked and "WIZZ.L" in asked
    o = json.loads((tmp_path / "citrini.json").read_text(encoding="utf-8"))
    assert out["missing"] == [] and o["summary"]["priced"] == 25 and (tmp_path / "citrini.html").exists()


def test_vendor_down_still_builds(session, tmp_path):
    class Src:
        def fetch_many(self, *a, **k):
            raise RuntimeError("down")

    out = J.run(session, src=Src(), day=BUY, out_dir=tmp_path)
    assert "down" in out["bars_error"] and (tmp_path / "citrini.json").exists()


def test_foreign_names_stay_out_of_the_divergence_scan():
    from types import SimpleNamespace as N

    from trading_intel.scheduler.jobs import divergence_scan as DS

    def row(sym):
        return N(symbol=sym, last=20.0, d=BUY, avgvol=5e6, dvol=1e8)

    class S:
        n = 0

        def execute(self, *a, **k):
            self.n += 1
            got = [row("PUIG.MC"), row("HPQ")] if self.n == 1 else []
            return N(all=lambda: got)

    assert [u["sym"] for u in DS.load_universe(S(), BUY)[1]] == ["HPQ"]
