"""Contract roll (2026-12-21): the 12/14 -> 12/15 step must not leak into profiles or index points."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from tests.auction.fakes import bars
from trading_intel.auction import context as cx
from trading_intel.auction import page as pg
from trading_intel.auction import profile as pf
from trading_intel.auction import roll
from trading_intel.scheduler.jobs.auction_read import basis_of

ROLL = datetime(2026, 12, 14, 18, 0)


def pair(at=ROLL, step=62.75, start=date(2026, 11, 22), days=30):
    """(true ES on one contract, what the vendor serves, SPX = true - 65)."""
    true = bars(start, days, 7250, 7)
    shift = lambda b, k: {**b, **{f: b[f] + k for f in ("open", "high", "low", "close")}}  # noqa: E731
    return true, [shift(b, -step) if b["ts"] < at else b for b in true], [shift(b, -65.0) for b in true]


@pytest.mark.parametrize("at", [ROLL, datetime(2026, 12, 15, 9, 30), datetime(2026, 12, 15, 11, 0), datetime(2026, 12, 14, 22, 15)])
def test_roll_is_found_and_undone(at):
    true, served, cash = pair(at)
    rs = roll.find_rolls(served, cash)
    assert len(rs) == 1 and rs[0]["step"] == pytest.approx(62.75, abs=0.3) and rs[0]["at"] == at
    for a, b in zip(roll.adjust(served, rs), true, strict=True):
        assert a["close"] == pytest.approx(b["close"], abs=0.3)


def test_no_roll_no_change():
    true, _, cash = pair()
    assert roll.find_rolls(true, cash) == [] and roll.adjust(true, []) == true
    assert roll.find_rolls(true, []) == [] and roll.find_rolls([], cash) == []


def test_slow_basis_drift_and_one_bad_day_are_not_rolls():
    true, _, cash = pair()
    d0 = true[0]["ts"].date()
    drift = [{**b, "close": b["close"] - (b["ts"].date() - d0).days} for b in cash]
    assert roll.find_rolls(true, drift) == []
    bad = [{**b, "close": b["close"] - 60} if b["ts"].date() == date(2026, 12, 8) else b for b in cash]
    assert roll.find_rolls(true, bad) == []


def test_two_rolls_add_up():
    true, served, cash = pair()
    first = datetime(2026, 12, 1, 18, 0)
    twice = [{**b, **{k: b[k] - 40 for k in ("open", "high", "low", "close")}} if b["ts"] < first else b for b in served]
    got = roll.adjust(twice, roll.find_rolls(twice, cash))
    assert got[0]["close"] == pytest.approx(true[0]["close"], abs=0.6)


def test_three_week_poc_lands_on_the_index_price(monkeypatch):
    true, served, cash = pair()
    monkeypatch.setattr(cx, "load_bars", lambda s, sym, since: served if sym == "ES" else cash)
    got, rs = cx.load_futures(None, "ES", served[0]["ts"])
    spec = pf.SPECS["ES"]
    poc = lambda b: pf.composite(b, spec)["poc"]  # noqa: E731
    basis = basis_of(got, cash, "2026-12-18")
    assert len(rs) == 1 and poc(got) - basis == pytest.approx(poc(true) - 65, abs=1.5)
    assert pf.unfilled_gaps(pf.daily_rows(got, spec), got) == pf.unfilled_gaps(pf.daily_rows(true, spec), true)


def test_page_says_it_in_one_line():
    assert pg.roll_note({}) == ""
    t = pg.roll_note({"rolls": [{"at": ROLL, "step": 62.75}]})
    assert "Dec 14" in t and "+62.75 points" in t


def test_the_real_december_roll():
    """Vendor bars of 12/14 afternoon -> 12/15 morning: the change is at the 18:00 re-open."""
    es14 = [7018.75, 7029.0, 7032.0, 7051.25, 7043.5, 7038.0, 7031.0, 7038.25, 7034.25, 7017.0, 7021.25, 7014.75, 6986.75]
    sp14 = [7014.86, 7025.59, 7028.53, 7047.57, 7039.69, 7034.80, 7027.43, 7034.47, 7030.16, 7013.55, 7016.37, 7010.38, 6984.49]
    es15 = [7081.25, 7052.5, 7020.5, 7028.5, 7027.0, 7009.5, 7024.75, 7030.0, 7018.5, 7020.25, 7008.25, 7002.75, 7001.25]
    sp15 = [7014.03, 6986.56, 6955.21, 6962.60, 6960.42, 6943.48, 6960.05, 6964.98, 6953.69, 6955.13, 6945.37, 6938.35, 6936.97]

    def run(closes, t0):
        return [{"ts": t0 + timedelta(minutes=15 * i), "open": c, "high": c, "low": c, "close": c} for i, c in enumerate(closes)]

    a, b = datetime(2026, 12, 14, 12, 45), datetime(2026, 12, 15, 9, 30)
    night = [(datetime(2026, 12, 14, 16, 45), 7015.0, 7014.0), (datetime(2026, 12, 14, 17, 0), 6991.75, 6991.75),
             (ROLL, 7069.75, 7076.25), (datetime(2026, 12, 14, 18, 15), 7075.5, 7080.0), (datetime(2026, 12, 15, 9, 15), 7092.0, 7086.25)]
    es = run(es14, a) + [{"ts": t, "open": o, "high": max(o, c), "low": min(o, c), "close": c} for t, o, c in night] + run(es15, b)
    got = roll.find_rolls(es, run(sp14, a) + run(sp15, b))
    assert len(got) == 1 and got[0]["at"] == ROLL and 60 <= got[0]["step"] <= 64
