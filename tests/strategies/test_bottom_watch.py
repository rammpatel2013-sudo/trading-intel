"""SPX bottom watch steps (2026-12-19). Golden case = the real Dec 2026 run (fires 12/07, 12/11, 12/14; buy 12/17)."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from trading_intel.strategies import bottom_watch as bw

GOLD = json.loads((Path(__file__).parent / "fixtures" / "bottom_watch_20261218.json").read_text(encoding="utf-8"))


def seq(flags: str, start: float = 7000.0) -> list[dict]:
    """f = fire, t = buy trigger, . = nothing. Close drifts up 10/day."""
    d0 = date(2026, 1, 5)
    return [{"day": d0 + timedelta(days=i), "close": start + 10 * i, "fire": c == "f", "trigger": c == "t"}
            for i, c in enumerate(flags)]


def events(flags: str) -> list[str]:
    return [e["event"] for e in bw.walk(seq(flags))["log"]]


def test_watch_wait_buy_done():
    assert events("..f..f.t" + "." * 25) == ["watch", "wait", "buy", "done"]


def test_cut_on_repeat_fire_starts_new_watch():
    st = bw.walk(seq("f.t..f.."))
    assert [e["event"] for e in st["log"]] == ["watch", "buy", "cut"]
    assert st["state"] == "watch" and st["log"][-1]["result"] > 0


def test_expire_without_turn():
    assert events("f" + "." * 25) == ["watch", "expire"]


def test_fire_day_never_buys():
    st = bw.walk([dict(r, trigger=True) for r in seq("f")])
    assert st["state"] == "watch"


def test_features_fire_rule():
    days = [date(2026, 12, 1) + timedelta(days=i) for i in range(6)]
    close = dict(zip(days, [7300, 7290, 7250, 7200, 7150, 7100], strict=True))
    vix = dict(zip(days, [18, 19, 20, 21, 22, 23], strict=True))
    vvix = dict(zip(days, [110, 112, 115, 116, 112, 104], strict=True))
    cm = {d: {"atm": 0.20, "p25": 0.25, "c25": 0.17} for d in days}
    cm[days[-1]] = {"atm": 0.22, "p25": 0.26, "c25": 0.18}       # skew 4 pts < 5 pts -> not rising
    rows = bw.features(days, close, vix, vvix, cm, {days[-1]: -0.002})
    last = rows[-1]
    assert last["fire"] and last["vvix_ok"]
    rows = bw.features(days, close, vix, vvix, cm, {days[-1]: +0.01})   # same-strike vol up -> confirmed fear
    assert not rows[-1]["fire"]


def test_golden_payload_words():
    p = GOLD
    assert p["fires"] == ["2026-12-07", "2026-12-11", "2026-12-14"]
    assert p["entry"]["day"] == "2026-12-17" and round(p["entry"]["close"]) == 7197
    assert p["state"] == "trade" and p["below_200d"]
    h, s = bw.words(p)
    assert h.startswith("In trade, day 1: +1.5%")
    assert "Cut if it fires again" in s and "below its 200-day" in s
    fc = p["fire_checks"]
    assert fc["day"] == "2026-12-14" and fc["fs5"] <= 0 and fc["dskew5"] <= 0 and fc["vvix_ok"]


def test_event_words_and_text():
    base = dict(GOLD, below_200d=False)
    for ev, st, word in (("watch", "watch", "Watch:"), ("wait", "wait", "Wait:"), ("buy", "trade", "Buy signal"),
                         ("cut", "watch", "Cut:"), ("expire", "idle", "Watch over")):
        h, _ = bw.words(dict(base, event=ev, state=st, result=-0.02))
        assert h.startswith(word), (ev, h)
    h, s = bw.words(dict(base, event=None, state="idle", fires=[], entry=None))
    assert h == "No bottom watch."
    t = bw.discord_text(dict(GOLD, headline="H", status="S"))
    assert t.startswith("**SPX bottom watch · 12/18: H**") and "not a trade call" in t
    assert bw.story_line(None) is None


def test_payload_keeps_the_bounce_log():
    """2026-12-21: the payload carries every step with its day, close and result (Safety page bounce log)."""
    rows = seq("f.t..f..")
    p = bw.payload(rows, bw.walk(rows), None)
    assert [x["event"] for x in p["log"]] == ["watch", "buy", "cut"]
    assert p["log"][0]["day"] == "2026-01-05" and p["log"][2]["close"] == 7050.0
    assert p["log"][2]["result"] is not None and p["log"][0]["result"] is None
