"""pos_ledger_full job on a scratch SQLite DB (2026-12-05): catch-up, idempotent re-run, rebuild, partial-day stop."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

import trading_intel.memory.models_ledger_full  # noqa: F401
from trading_intel.memory.models import Base, OiChainEod
from trading_intel.memory.models_ledger_full import PosFullHealth, PosFullLedger
from trading_intel.scheduler.jobs import pos_ledger_full as job

DAYS = [date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25)]
DEC18, NOV24 = date(2026, 12, 18), date(2026, 11, 24)


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(job, "MIN_PM", 2)
    monkeypatch.setattr(job, "MIN_AM", 1)
    eng = create_engine("sqlite://")
    Base.metadata.create_all(
        eng,
        tables=[
            Base.metadata.tables[n] for n in ("oi_chain_eod", "pos_full_ledger", "pos_full_health")
        ],
    )
    with Session(eng) as ses:
        yield ses


def _row(d, src, exp, k, cp, oi, vb, vs):
    return OiChainEod(
        symbol="SPX",
        ts=datetime(d.year, d.month, d.day),
        source=src,
        expiry=exp,
        strike=k,
        cp=cp,
        dte=(exp - d).days,
        oi=oi,
        vol_buy=vb,
        vol_sell=vs,
    )


def _fill(s, days=DAYS):
    # day 1: PM put bought 4,000 vs OI 2,500 next morning; 0DTE-next-day call; AM put sold 40
    plan = {
        DAYS[0]: [
            ("cvx_full", DEC18, 6800.0, "P", 1000, 4000, 0),
            ("cvx_full", NOV24, 7000.0, "C", 50, 10, 0),
            ("cvx_full_set", DEC18, 6800.0, "P", 5000, 0, 40),
        ],
        DAYS[1]: [
            ("cvx_full", DEC18, 6800.0, "P", 2500, 300, 0),
            ("cvx_full", NOV24, 7000.0, "C", 60, 5, 0),
            ("cvx_full_set", DEC18, 6800.0, "P", 5040, 0, 0),
        ],
        DAYS[2]: [
            ("cvx_full", DEC18, 6800.0, "P", 2800, 0, 100),
            ("cvx_full", DEC18, 6900.0, "P", 0, 1, 0),
            ("cvx_full_set", DEC18, 6800.0, "P", 5040, 0, 0),
        ],
    }
    for d in days:
        for src, exp, k, cp, oi, vb, vs in plan[d]:
            s.add(_row(d, src, exp, k, cp, oi, vb, vs))
    s.add(_row(DAYS[0], "convex_am", DEC18, 6800.0, "P", 999, None, None))  # another book: ignored
    s.commit()


def _book(s, d):
    q = select(PosFullLedger).where(PosFullLedger.trade_date == d)
    return {(r.settle, r.strike, r.cp): (r.pos, r.pos_cap) for r in s.execute(q).scalars()}


def test_catch_up_builds_every_day(s):
    _fill(s)
    out = job.run(s)
    assert [o["day"] for o in out] == [str(d) for d in DAYS]
    b1 = _book(s, DAYS[1])
    assert b1[("PM", 6800.0, "P")] == (4300.0, 2800.0)  # raw 4,000+300; capped at 2,500 then +300
    assert b1[("AM", 6800.0, "P")] == (-40.0, -40.0)  # AM book kept apart from PM
    assert ("PM", 7000.0, "C") not in b1  # Nov 24 call expired on 11/24
    b2 = _book(s, DAYS[2])
    assert b2[("PM", 6800.0, "P")] == (4200.0, 2700.0)
    assert b2[("PM", 6900.0, "P")] == (1.0, 1.0)  # new listing
    hl = {(h.as_of_date, h.grp, h.book): h for h in s.execute(select(PosFullHealth)).scalars()}
    assert (DAYS[0], "all", "pos") not in hl  # no book before the first day -> nothing to score
    h = hl[(DAYS[1], "pm_0_30", "pos")]
    assert h.impossible_n == 1 and h.excess_pct == pytest.approx(100 * 1500 / 4010, abs=0.01)
    assert hl[(DAYS[2], "pm_0_30", "pos_cap")].impossible_n == 0


def test_rerun_is_idempotent_and_rebuild_matches(s):
    _fill(s)
    job.run(s)
    n = s.execute(select(func.count()).select_from(PosFullLedger)).scalar()
    first = _book(s, DAYS[2])
    assert job.run(s) == []  # nothing new
    assert s.execute(select(func.count()).select_from(PosFullLedger)).scalar() == n
    out = job.run(s, rebuild_from=DAYS[1])
    assert [o["day"] for o in out] == [str(DAYS[1]), str(DAYS[2])]
    assert _book(s, DAYS[2]) == first


def test_partial_day_stops_the_run(s, monkeypatch):
    _fill(s)
    monkeypatch.setattr(job, "MIN_AM", 5)  # every day now looks partial on the AM side
    assert job.run(s) == []
    assert s.execute(select(func.count()).select_from(PosFullLedger)).scalar() == 0


def test_new_day_continues_from_stored_book(s):
    _fill(s, DAYS[:2])
    job.run(s)
    more = [
        _row(DAYS[2], "cvx_full", DEC18, 6800.0, "P", 2800, 0, 100),
        _row(DAYS[2], "cvx_full", DEC18, 6900.0, "P", 0, 1, 0),
        _row(DAYS[2], "cvx_full_set", DEC18, 6800.0, "P", 5040, 0, 0),
    ]
    s.add_all(more)
    s.commit()
    out = job.run(s)
    assert [o["day"] for o in out] == [str(DAYS[2])]
    assert _book(s, DAYS[2])[("PM", 6800.0, "P")] == (4200.0, 2700.0)
    assert any("pm_0_30" in line for line in job.show(s))


def test_far_builds_card_only_after_new_days(s, monkeypatch):
    """2026-12-15: the far-dated builds card goes out once per run that added a day, never on a no-op re-run."""
    sent = []
    monkeypatch.setattr(job, "send_far_builds", lambda ses: sent.append(1) or True)
    _fill(s)
    job.run(s, telegram=True)
    job.run(s, telegram=True)
    assert sent == [1]
