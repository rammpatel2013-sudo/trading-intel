"""Weekly fear cards (2026-12-20): numbers, wording rules, pictures as HTML. Real Cboe closes 2023-09 to 2026-12-18."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from trading_intel.report_pages import fear_cards as cards
from trading_intel.report_pages import fear_kit as kit
from trading_intel.vol import fear_facts as ff
from trading_intel.vol import fear_words as fw

FX = Path(__file__).resolve().parents[1] / "fixtures" / "fear_cards_20261218.json"
D = [5.0, 7.5, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 45.0, 50.0]
NOW = {"put": dict(zip(D, (.25362, .22845, .21226, .19193, .17824, .16821, .1596, .15286, .14721, .14221, .13719), strict=True)),
       "call": dict(zip(D, (.11126, .11088, .11142, .11303, .11491, .11755, .11997, .123, .12591, .12968, .13307), strict=True))}
OLD = {"put": dict(zip(D, (.33458, .30262, .28295, .25815, .24208, .23002, .22019, .2117, .20404, .19708, .19062), strict=True)),
       "call": dict(zip(D, (.14049, .14355, .14647, .15221, .15775, .16306, .16838, .17367, .1791, .18478, .1907), strict=True))}


def history() -> dict:
    d = json.loads(FX.read_text())
    days = [date.fromisoformat(x) for x in d["days"]]
    return {k: [(a, v) for a, v in zip(days, d[k], strict=True) if v is not None] for k in (*ff.NEED, *ff.EXTRA)}


def futures() -> list:
    return [(date.fromisoformat(e), p) for e, p in json.loads(FX.read_text())["futures"]]


@pytest.fixture(scope="module")
def frame():  # noqa: ANN201
    return ff.panel(history())


@pytest.fixture(scope="module")
def p(frame) -> dict:  # noqa: ANN001
    return ff.build(frame, date(2026, 12, 18), futures(), (NOW, OLD))


def test_score_and_week(p):
    assert [s["score"] for s in p["scores"]] == [2, 2, 1, 5, 1, 2, 4, 1, 1, 0]
    assert p["prev"] == "2026-12-11" and p["sessions"] == 5 and p["score"] == 0 and not any(p["on"].values())
    assert round(p["spx"]["week"] * 100, 1) == 3.3 and round(p["spx"]["rv20"]) == 30
    assert p["vix_since"] == {"side": "lowest", "day": "2026-11-04"}


def test_vix_split_adds_up(p):
    for r in p["split"]:
        assert r["together"] + r["single"] == pytest.approx(r["vix"], abs=1e-9)
    assert round(sum(r["together"] for r in p["split"]), 1) == -3.4


def test_map_stops_streak_and_holiday(p):
    assert [s["day"] for s in p["map"]["stops"]] == ["2026-10-28", "2026-11-20", "2026-12-03", "2026-12-15", "2026-12-18"]
    last = p["streak"]["last"]
    assert (last["start"], last["end"], last["n"], last["open"]) == ("2026-12-07", "2026-12-17", 9, False)
    assert p["holiday"]["name"] == "Christmas"
    assert [a["note"] for a in p["ahead"]] == ["normal", "normal", "normal", "closes 1 pm", "closed"]


def test_priced_odds_and_futures(p):
    s = p["skew"]
    assert (s["now"]["p5"], s["now"]["p10"], s["old"]["p5"], s["old"]["p10"]) == (10.4, 3.0, 15.9, 5.7)
    assert [f["month"] for f in p["futures"]] == ["Jan", "Feb", "Mar", "Apr", "May"]


def test_an_old_date_does_not_see_its_future(frame):
    q = ff.build(frame, date(2026, 11, 5))
    cut = ff.build(frame[frame.index <= "2026-11-05"].assign(dip=None, after=None).astype({"dip": float, "after": float}), date(2026, 11, 5))
    assert q["odds"]["all"]["n"] == len(frame[frame.index <= "2026-11-05"]) - ff.MONTH and cut["odds"]["all"]["n"] == 0


def test_alert_only_after_a_quiet_stretch(frame):
    days = [d.date() for d in ff.alert_days(frame)]
    assert date(2026, 11, 5) in days and date(2026, 3, 3) in days
    assert date(2026, 11, 20) not in days and date(2026, 12, 10) in [d.date() for d in frame.index[frame.score >= 4]]
    assert ff.build(frame, date(2026, 11, 5))["alert"]["today"] and not ff.build(frame, date(2026, 11, 6))["alert"]["today"]


def test_words_follow_the_numbers(p, frame):
    assert fw.stand(p)[0] == "Stress score [0 of 5]. Every sign is off."
    assert fw.moved(p)[0] == "VIX fell [5.9 points], mostly on correlation."
    assert fw.protect(p)[1].startswith("fear is down, but people still pay up")
    assert fw.watch(p)[0] == "Five signs, [none on]. One is close."
    hot = ff.build(frame, date(2026, 11, 20))
    assert "{5 of 5}" in fw.stand(hot)[0] and "all five on" in fw.watch(hot)[0] and "We are in it" in fw.together(hot)[0]
    assert fw.curve(hot)[1].startswith("the curve is upside down")


@pytest.mark.parametrize("day", ["2026-01-02", "2026-03-03", "2026-05-22", "2026-07-02", "2026-09-18", "2026-11-05", "2026-11-20", "2026-11-25", "2026-12-18"])
def test_every_week_draws_clean_cards(frame, day):
    q = ff.build(frame, date.fromisoformat(day), futures(), (NOW, OLD))
    json.dumps(q)
    for kind, n in (("full", 11), ("short", 3), ("alert", 1)):
        pages = cards.pages(q, kind)
        assert len(pages) == n and len({name for name, _ in pages}) == n
        for _, html in pages:
            body = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
            seen = re.sub(r"<[^>]+>", " ", body)
            assert "<script" not in html and not re.search(r"\bnan\b|None|\{|\}|\[|\]", seen), re.findall(r".{30}(?:nan|None|\{|\[).{10}", seen)
            assert "nan" not in " ".join(re.findall(r'(?:x|y|cx|cy|width|height| d)="([^"]*)"', body))
        assert len(fw.text(q, kind)) < 1990 and "[" not in fw.text(q, kind)


def test_missing_option_prices_drop_one_card(frame):
    q = ff.build(frame, date(2026, 12, 18))
    pages = cards.pages(q, "full")
    assert q["skew"] is None and len(pages) == 10 and "10 / 10" in pages[-1][1]
    assert not any("price of protection" in html for _, html in pages)


def test_short_history_gives_none(frame):
    assert ff.build(frame.tail(100)) is None


def test_font_ships_with_the_card():
    assert "font/woff2;base64," in kit.font_css()


def test_labels_do_not_overlap():
    x = kit.spread([(100, "Nov 5: 40", 27), (110, "Now: 39", 30), (120, "Nov 19: 37", 27)], 0, 968)
    half = [kit.wide(t, s) / 2 for t, s in (("Nov 5: 40", 27), ("Now: 39", 30), ("Nov 19: 37", 27))]
    assert x[0] + half[0] <= x[1] - half[1] and x[1] + half[1] <= x[2] - half[2] and x[0] - half[0] >= 0
