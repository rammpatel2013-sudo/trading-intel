# ruff: noqa: E501
"""Vol-control roll-off watch (2026-12-20): right day, right side, one line on dull days, never blocks the plan card."""
from __future__ import annotations

import math
from datetime import date
from types import SimpleNamespace

import pytest

from trading_intel.flows import rolloff_watch as w
from trading_intel.flows import vol_control_read as v
from trading_intel.report_pages import rolloff_watch_card as card
from trading_intel.scheduler.jobs import vol_rolloff as job
from trading_intel.timeutils import is_trading_session

AUM = 200e9
# SPX closes 11/17 - 12/18/2026 (the case it was built on), quiet days before
REAL = [7340.53, 7323.63, 7175.83, 6910.39, 7237.17, 7201.09, 7182.78, 7297.49, 7344.73, 7404.2, 7401.26, 7405.98,
        7297.07, 7222.54, 7257.08, 7258.07, 7046.57, 7066.17, 6984.58, 6893.46, 6974.08, 7196.6, 7301.33]


def series(closes: list[float], last: date, before: int = 80) -> tuple[list[date], list[float]]:
    full = [closes[0] * (1 + 0.004 * (i % 2)) for i in range(before)] + closes
    days, d = [], last
    while len(days) < len(full):
        if is_trading_session(d):
            days.append(d)
        d = date.fromordinal(d.toordinal() - 1)
    return days[::-1], full


@pytest.fixture
def dec():  # noqa: ANN201
    return series(REAL, date(2026, 12, 18))


def test_the_two_november_days_leave_on_tue_and_wed(dec):
    f = w.facts(*dec, date(2026, 12, 21), aum_usd=AUM)
    assert not f["stale"] and f["picture"]
    assert [(x["date"], x["out_day"]) for x in f["soon"]] == [
        (date(2026, 12, 22), date(2026, 11, 20)), (date(2026, 12, 23), date(2026, 11, 23))]
    assert [round(x["out_move"] * 100, 1) for x in f["soon"]] == [-3.7, 4.7]
    assert all(x["flow"] > 4e9 for x in f["soon"])


def test_quiet_path_is_the_one_the_vol_control_read_uses(dec):
    f = w.facts(*dec, date(2026, 12, 21), aum_usd=AUM)
    cum = 0.0
    for mine, theirs in zip(f["rows"], v.calm_path(*dec, 21, aum_usd=AUM), strict=True):
        cum += mine["flow"]
        assert mine["date"].isoformat() == theirs["date"] and cum == pytest.approx(theirs["flow_usd"], abs=AUM * 2e-3)


def test_turn_is_the_first_move_that_sells_and_direction_does_not_matter(dec):
    r = v._rets(dec[1])
    m = w.turn_move(r)
    assert m and w._flow(r, m) < 0 <= w._flow(r, m - 0.001)
    up, down = (v.exposure([*r, math.log(1 + s * 0.05)]) for s in (1, -1))
    assert up < v.exposure(r) and down < v.exposure(r)


def test_dull_day_is_one_line_and_no_picture():
    d, c = series([7000 * (1 + 0.004 * (i % 2)) for i in range(40)], date(2026, 9, 10))
    f = w.facts(d, c, date(2026, 9, 11), aum_usd=AUM)
    assert not f["picture"] and "\n" not in w.text(f) and "nothing major" in w.text(f)


def test_a_big_new_day_reads_as_selling():
    c = [7000 * (1 + 0.004 * (i % 2)) for i in range(40)]
    d, c = series([*c, c[-1] * 1.04], date(2026, 9, 10))       # UP 4% still means selling
    f = w.facts(d, c, date(2026, 9, 11), aum_usd=AUM)
    assert f["sold"] and f["picture"] and "selling" in w.text(f) and "sold" in w.headline(f)
    assert "Vol-control roll-off" in card.page(f)


def test_old_prices_say_so_instead_of_wrong_dates(dec):
    f = w.facts(*dec, date(2026, 12, 22), aum_usd=AUM)
    assert f["stale"] and "no read today" in w.text(f)
    assert w.facts(dec[0][:50], dec[1][:50], date(2026, 12, 21), aum_usd=AUM) is None


def test_card_and_text_agree(dec):
    f = w.facts(*dec, date(2026, 12, 21), aum_usd=AUM)
    t, h = w.text(f), card.page(f)
    for x in f["soon"]:
        assert f"{x['turn'] * 100:.1f}%" in t and f"{x['turn'] * 100:.1f}%" in h
    assert "<script" not in h and len(t) < 1900


def test_job_never_raises_and_ignores_todays_own_close(dec, monkeypatch):
    from trading_intel.flows import flow_lean
    from trading_intel.posts import deliver

    sent = []
    monkeypatch.setattr(deliver, "send", lambda post, text, files=(), **k: sent.append((post, text)) or True)
    monkeypatch.setattr("trading_intel.config.get_settings", lambda: SimpleNamespace(VOL_CONTROL_AUM=AUM))
    monkeypatch.setattr("trading_intel.report_pages.fear_kit.shoot", lambda pages, out: ([], ["no browser"]))
    d, c = [*dec[0], date(2026, 12, 21)], [*dec[1], 7000.0]
    monkeypatch.setattr(flow_lean, "index_closes", lambda s: ("SPX", 1.0, d, c))
    assert job.post(None, date(2026, 12, 21)) and sent[0][0] == "vol_rolloff" and "Tue 12/22" in sent[0][1]
    monkeypatch.setattr(flow_lean, "index_closes", lambda s: 1 / 0)
    assert job.post(None, date(2026, 12, 21)) is False


def test_only_the_morning_plan_run_posts_it(monkeypatch):
    from contextlib import nullcontext
    from datetime import datetime

    from trading_intel.scheduler.jobs import day_plan

    ran = []
    monkeypatch.setattr("trading_intel.memory.db.make_session_factory", lambda st: lambda: nullcontext(None))
    monkeypatch.setattr("trading_intel.config.get_settings", lambda: None)
    monkeypatch.setattr(day_plan, "update", lambda *a, **k: "")
    monkeypatch.setattr(job, "post", lambda s, day: ran.append(day) or True)
    for hh, mm in ((9, 5), (12, 0), (14, 0)):
        monkeypatch.setattr(day_plan, "eastern_now", lambda hh=hh, mm=mm: datetime(2026, 12, 21, hh, mm))
        assert day_plan.main(["--update"]) == 0
    assert ran == [date(2026, 12, 21)]
    monkeypatch.setattr(day_plan, "eastern_now", lambda: datetime(2026, 12, 21, 9, 5))
    day_plan.main(["--show"])
    day_plan.main(["--update", "--no-discord"])
    assert len(ran) == 1
