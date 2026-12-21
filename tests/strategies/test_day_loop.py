"""Day loop (2026-12-20): plan, 30-minute lines, reasons, frozen-rule review, knowledge board, cards."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from trading_intel.report_pages import day_loop_card as card
from trading_intel.scheduler.jobs import day_loop as job
from trading_intel.strategies import day_knowledge as dk
from trading_intel.strategies import day_loop as dl

CALL = {"close": 7300.0, "sigma_pts": 80, "size": "Large", "range_pts": 100, "range_median_pct": 0.8, "gex_neg": True,
        "trend_odds": 40, "made_for_close": "2026-12-18"}
LEVELS = {"up": [(7303.0, "too close"), (7313.0, "Friday's high"), (7343.0, "the 3-week busiest price"), (7400.0, "call wall")],
          "down": [(7290.0, "Friday's busiest price"), (7259.0, "calm / wild switch"), (7200.0, "Thursday's high")]}


def plan(**kw):
    return dl.make_plan({**CALL, **kw.pop("call", {})}, kw.pop("levels", LEVELS), kw.pop("ideas", []), "2026-12-21", **kw)


def bars(closes, wick=1.0):
    t0 = datetime(2026, 12, 21, 9, 30)
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append({"ts": t0 + timedelta(minutes=15 * i), "open": prev, "high": max(prev, c) + wick,
                    "low": min(prev, c) - wick, "close": c})
        prev = c
    return out


def test_plan_picks_edges_not_magnets_and_keeps_targets_apart():
    p = plan()
    assert p["go"]["price"] == 7313 and p["go_target"]["price"] == 7343          # a busiest price may be a target
    assert p["floor"]["price"] == 7259 and p["floor_target"]["price"] == 7200    # but never the floor (7,290 skipped)
    assert p["stance"] == "Ready, don't fade it" and p["lean"] == "none"


def test_plan_without_levels_uses_distances():
    p = plan(levels={})
    assert p["go"]["price"] == 7328 and not p["go"]["real"] and p["go_target"]["price"] == 7368
    assert p["floor"]["price"] == 7272 and p["floor_target"]["price"] == 7232


def test_bad_data_fed_day_and_direction_rules():
    assert plan(problems=["x is missing"])["stance"] == "No plan"
    assert plan(fed_day=True)["stance"] == "Stand aside"
    works = {"key": "panic_bounce", "status": "Works", "when": "w", "then": "t"}
    assert plan(ideas=[works])["lean"] == "up"
    assert plan(ideas=[works | {"status": "Watching"}])["lean"] == "none"        # rule 2
    assert plan(ideas=[works, works | {"key": "short_gamma_down"}])["lean"] == "none"


def line(m, k):
    return next(x for x in m["lines"] if x["id"] == k)


def test_thirty_minutes_needed_then_target_or_back():
    p = plan()
    m = dl.mark(p, bars([7305, 7316, 7308] + [7306] * 23))                        # one close over is not enough
    assert line(m, "up")["result"] == "not tested"
    m = dl.mark(p, bars([7305, 7316, 7320, 7330, 7345] + [7340] * 21))
    assert line(m, "up")["result"] == "passed" and line(m, "up")["at"] == "10:00"
    m = dl.mark(p, bars([7305, 7316, 7320, 7310, 7290] + [7300] * 21))
    u = line(m, "up")
    assert u["result"] == "failed" and u["back"] == 7297 and u["why"].startswith("False break")
    m = dl.mark(p, bars([7350, 7360] + [7360] * 24))                              # gapped past the target
    assert line(m, "up")["result"] == "not tested" and "already" in line(m, "up")["note"]


def test_same_bar_hit_and_back_counts_as_failed():
    p = plan()
    b = bars([7305, 7316, 7320] + [7320] * 23)
    b[3]["high"], b[3]["low"] = 7350, 7290
    assert line(dl.mark(p, b), "up")["result"] == "failed"


def test_mirror_down_line_and_size_and_dumb_plan():
    p = plan()
    m = dl.mark(p, bars([7280, 7255, 7250, 7220, 7195] + [7190] * 21))
    assert line(m, "down")["result"] == "passed" and line(m, "size")["result"] == "passed" and m["dumb"] is False
    m = dl.mark(p, bars([7300, 7302] * 13))
    assert line(m, "size")["result"] == "failed" and m["dumb"] is True and m["n_tested"] == 1
    assert line(dl.mark(plan(call={"size": "Normal"}), bars([7300, 7302] * 13)), "size")["result"] == "not tested"
    assert line(dl.mark(plan(half_day=True), bars([7300, 7302] * 7)), "size")["result"] == "not tested"
    assert dl.mark(p, bars([7300] * 5)) is None
    assert dl.mark(p, bars([7300, 7302] * 13), close=7420.0)["dumb"] is False      # the official close wins


def test_reasons_are_ordered():
    p, x = plan(), {"id": "up", "at": "11:00"}
    no = {"result": "not tested"}
    both = {"result": "failed", "at": "11:00"}
    assert dl.reason(x, p, None, both, both).startswith("Chop")
    assert dl.reason(x, p, 0.08, both, no).startswith("Fear came back")
    assert dl.reason({**x, "at": "14:45"}, p, None, both, no).startswith("Late")
    assert dl.reason({**x, "timeout": True}, p, None, both, no).startswith("Time")
    assert dl.reason(x, plan(events=["CPI 08:30"]), None, both, no) == "Maybe news: CPI 08:30"


def test_cycle_counts_sessions_and_first_window_is_trial():
    s = job.is_trading_session
    assert dl.cycle(date(2026, 12, 18), s)["cycle"] == 0
    assert dl.cycle(date(2026, 12, 21), s) == {"cycle": 1, "day_no": 1, "of": 10, "trial": 1}
    assert dl.cycle(date(2027, 1, 5), s)["day_no"] == 10                          # Dec 25 and Jan 1 are closed
    assert dl.cycle(date(2027, 1, 6), s) == {"cycle": 2, "day_no": 1, "of": 10, "trial": 0}


def days(n, f):
    out, d, c = [], date(2020, 1, 1), 100.0
    for i in range(n):
        d += timedelta(days=1)
        while d.weekday() > 4:
            d += timedelta(days=1)
        r = f(i)
        prev, c = c, c * (1 + r["ret"])
        rg = r.get("range", 0.01) * prev / 2
        mid = (prev + c) / 2
        out.append({"date": d.isoformat(), "high": max(mid + rg, c), "low": min(mid - rg, c), "close": c, "vix": r.get("vix", 15.0),
                    "vix9d": 14.0, "vix3m": 18.0, "gex": r.get("gex", 1.0)})
    return out


def test_board_finds_a_real_idea_and_rejects_noise():
    ds = days(900, lambda i: {"ret": 0.001 if i % 2 else -0.001, "gex": -1.0 if i % 10 == 0 else 1.0,
                              "range": 0.03 if i % 10 == 1 else 0.01})
    b = dk.board(ds)
    by = {x["key"]: x for x in b["ideas"]}
    assert by["gamma_short_big"]["status"] == "Works" and by["gamma_short_big"]["hit"] > 95
    assert by["panic_bounce"]["status"] == "Few cases"
    assert dk.board(ds) == b                                                      # same numbers, same board


def test_a_hole_in_the_data_is_never_bridged():
    ds = days(300, lambda i: {"ret": 0.001})
    cut = ds[:200] + ds[206:]
    rows = {r["date"]: r for r in dk.table(cut)}
    assert cut[200]["date"] not in rows and "n_ret" not in rows[cut[199]["date"]]


def test_learned_headline_prefers_a_change_and_nothing_new_is_normal():
    i = {"when": "A", "then": "b", "hit": 60.0, "n": 50, "usual": 50.0, "status": "Works", "was": "Watching"}
    assert dl.headline({"changed": [i], "tested": []}, None)[0] == "An idea got stronger"
    assert dl.headline({"changed": [i | {"status": "Fading", "was": "Works"}], "tested": []}, None)[0] == "An idea got weaker"
    assert dl.headline({"changed": [], "tested": [i | {"right": False}]}, None)[0] == "A good idea missed today"
    assert dl.headline({"changed": [], "tested": [i | {"right": True}]}, None)[0] == "Nothing new today"


def test_plain_level_words():
    assert job.plain("Fri 18 Dec value low") == "bottom of Friday's busy zone"
    assert job.plain("Three-week value high") == "top of the 3-week busy zone"
    assert job.plain("Thu 17 Dec cash high") == "Thursday's high"
    assert job.plain("Desk gamma flip, 0DTE") == "calm / wild switch"
    lv = job.spx_levels({"ladder": [{"cash": 7310.0, "label": "Last"}, {"cash": 7400.0, "label": "Call wall"},
                                    {"cash": 7200.0, "label": "Thu 17 Dec cash high"}]}, 7300.0)
    assert lv == {"up": [(7400.0, "call wall")], "down": [(7200.0, "Thursday's high")]}


@pytest.fixture
def res():
    p = plan(events=["CPI 08:30"])
    bs = bars([7305, 7316, 7320, 7310, 7290] + [7300] * 21)
    m = dl.mark(p, bs, 0.01)
    ds = days(400, lambda i: {"ret": 0.001 if i % 2 else -0.001, "gex": -1.0 if i % 10 == 0 else 1.0})
    b = dk.board(ds)
    return {"day": "2026-12-21", "for_day": "2026-12-22", "old_plan": p, "mark": m, "plan": p | {"for_day": "2026-12-22"},
            "bars": [{"t": x["ts"].strftime("%H:%M"), "h": x["high"], "l": x["low"], "c": x["close"]} for x in bs],
            "board": b, "learned": dl.headline(b, m), "cycle": dl.cycle(date(2026, 12, 21), job.is_trading_session),
            "rules": dl.rule_state(b["ideas"], [m]), "record": dl.record([m]), "cycle_record": dl.record([m]), "mood": "calm"}


def test_cards_and_text(res):
    pg = card.pages(res)
    assert len(pg) == 4 and all("<script" not in x for x in pg)
    assert "Failed" in pg[0] and "Up line" in pg[1] and "7,313" in pg[3]
    t = card.discord_text(res)
    assert len(t) < 1900 and "Plan for Tue Dec 22" in t
    assert len(card.pages(res | {"mark": None})) == 3
    assert len(card.pages(res | {"cycle": {"cycle": 1, "day_no": 10, "of": 10, "trial": 1}})) == 5
    bad = card.pages(res | {"plan": plan(problems=["this morning's option book is missing"])})[-1]
    assert "No plan for" in bad and "option book is missing" in bad
    assert "No plan for" in card.pages(res | {"plan": None})[-1]


def test_rules_never_change_themselves(res):
    before = dl.RULES
    st = {r["no"]: r for r in res["rules"]}
    assert dl.RULES is before and st[2]["verdict"] == "Keep" and st[4]["evidence"].startswith("lines right 13 of ")


class FakeSession:
    """Just enough of a session for store / rows_of."""

    def __init__(self):
        self.rows = []

    def add(self, r):
        self.rows.append(r)

    def commit(self):
        pass


def test_plan_is_locked_and_mark_written_once(monkeypatch, res):
    s = FakeSession()
    ds = days(400, lambda i: {"ret": 0.001 if i % 2 else -0.001})
    day = date(2026, 12, 21)
    ds[-1]["date"] = day.isoformat()
    ds[-2]["date"] = "2026-12-18"
    bs = bars([7305, 7316, 7320, 7330, 7345] + [7340] * 21)
    from trading_intel.scheduler.jobs import next_day_call as nj
    from trading_intel.strategies import next_day_call as nd

    monkeypatch.setattr(job, "daily_history", lambda *_: ds)
    monkeypatch.setattr(job, "data_problems", lambda *_: [])
    monkeypatch.setattr(job, "events_for", lambda *_: ([], True))
    monkeypatch.setattr(job, "swing_line", lambda s: None)
    monkeypatch.setattr(job, "rows_of", lambda _s, k: [r.payload for r in s.rows if r.signal_type == k])
    monkeypatch.setattr(nj, "cash_bars", lambda *_: bs)
    monkeypatch.setattr(nj, "history", lambda *_: [])
    monkeypatch.setattr(nd, "features", lambda *_a: {"date": day.isoformat(), "close": 7300.0})
    monkeypatch.setattr(nd, "make_call", lambda *_a: dict(CALL))
    job.store(s, dl.SIGNAL_PLAN, datetime(2026, 12, 18, 19), plan())
    a = job.build(s, day, {})
    assert a["mark"]["lines"][1]["result"] == "passed" and len(s.rows) == 3
    monkeypatch.setattr(nd, "make_call", lambda *_a: {**CALL, "close": 9999.0})
    b = job.build(s, day, {})
    assert len(s.rows) == 3 and b["plan"]["close"] == 7300.0                      # locked, nothing written twice


def test_a_plan_is_never_locked_after_the_open(monkeypatch, capsys):
    """Run late, the job must stop before it stores or posts anything (no hindsight plans)."""
    from datetime import datetime

    from trading_intel.scheduler.jobs import day_loop as job

    monkeypatch.setattr(job, "eastern_now", lambda: datetime(2026, 12, 21, 9, 31))
    monkeypatch.setattr(job, "get_settings", lambda: None, raising=False)
    monkeypatch.setattr("trading_intel.config.get_settings", lambda: None)
    monkeypatch.setattr(job, "build", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not build")))
    assert job.main(["--date", "2026-12-18"]) == 0
    assert "too late" in capsys.readouterr().out


def test_a_missing_calendar_is_never_called_a_quiet_day(monkeypatch):
    from trading_intel.auction import context as cx
    from trading_intel.scheduler.jobs import day_loop as job

    d = date(2026, 12, 21)
    monkeypatch.setattr(cx, "calendar", lambda *a, **k: [])
    assert job.events_for(None, d)[1] is False
    seen = {}
    row = {"when": "2026-12-21 08:30", "event": "Core PCE", "impact": "High", "src": "convex"}
    monkeypatch.setattr(cx, "calendar", lambda app, day, gaps, days: seen.update(days=days) or [row])
    ev, ok = job.events_for(object(), d)
    assert ok and "Core PCE 08:30" in ev and seen["days"] >= 4
