"""Turn watch table (2026-12-24): rules, gates, missing data, big-day hold, value shift."""
from __future__ import annotations

import re
from datetime import date, timedelta
from html import unescape

import numpy as np
import pandas as pd

from trading_intel.market import turn_checks as tc
from trading_intel.market.turn_details import DETAILS
from trading_intel.market.value_shift import value_shift
from trading_intel.report_pages import turn_watch_card as card


def days(n: int, end: date = date(2026, 12, 23)) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def frame(close: list[float], **cols) -> pd.DataFrame:
    c = np.array(close, float)
    px = pd.DataFrame({"high": c, "low": c, "close": c}, index=days(len(c)))
    for k, v in cols.items():
        px[k] = v
    return px


def falling(n: int = 260) -> list[float]:
    return list(np.linspace(130, 100, n))


def row(p: dict, key: str) -> dict:
    return next(r for r in p["checks"] if r["key"] == key)


def test_table_is_complete():
    assert len({c.key for c in tc.CHECKS}) == len(tc.CHECKS)
    fam = {"Technical", "Norseman", "Divergence", "Fixed strike vol", "VIX / VVIX", "VIX curve", "Breadth", "Stockbee"}
    for side in (tc.BOTTOM, tc.TOP):
        assert {c.group for c in tc.CHECKS if c.side == side} == fam
    assert all(c.numbers for c in tc.CHECKS if c.grade != tc.UNTESTED)


def test_big_day_held_failed_watching():
    base = falling()
    up = base[-1] * 1.04
    for nxt, want in (([up + 1, up, up + 2], "held"), ([up + 1, up - 1, up + 2], "failed"), ([up + 1], "watching"), ([], "watching")):
        b = tc.big_day_now(tc.Data(frame([*base, up, *nxt])))
        assert b["state"] == want and b["low"] == 100 and not b["lost"]
    assert tc.big_day_now(tc.Data(frame(base))) is None
    old = tc.big_day_now(tc.Data(frame([*base, up, up + 1, up + 1, up + 1, *[up + 1] * 25])))
    assert old is None                                    # quiet again after 20 sessions


def test_big_day_needs_price_under_the_200_day():
    rising = list(np.linspace(100, 130, 260))
    assert tc.big_days(pd.Series([*rising, 136.0], days(261))) == []


def test_signs_only_count_in_their_zone():
    top = list(np.linspace(100, 130, 300))
    p = tc.evaluate(tc.Data(frame(top)))
    assert p["side"] == tc.TOP and row(p, "t_rsi")["on"] and not row(p, "b_rsi")["on"]
    p = tc.evaluate(tc.Data(frame(falling())))
    assert p["side"] == tc.BOTTOM and row(p, "b_rsi")["on"] and not row(p, "t_rsi")["on"]


def test_missing_today_says_no_data_and_never_on():
    n = 260
    vix, v9 = np.full(n, 25.0), np.full(n, 27.0)
    v9[-3:] = 24.0
    px = frame(falling(), vix=vix, vix9d=v9, vvix=100.0, vix3m=26.0)
    assert row(tc.evaluate(tc.Data(px)), "b_curve")["on"]
    px.loc[px.index[-1], "vix"] = np.nan
    r = row(tc.evaluate(tc.Data(px)), "b_curve")
    assert not r["data"] and not r["on"]


def test_stale_bottom_watch_is_no_data():
    px = frame(falling())
    d = px.index[-1].isoformat()
    ok = {"day": d, "state": "watch", "fires": [d], "log": []}
    assert row(tc.evaluate(tc.Data(px, bottom_watch=ok)), "b_fixed")["on"]
    r = row(tc.evaluate(tc.Data(px, bottom_watch={**ok, "day": px.index[-2].isoformat()})), "b_fixed")
    assert not r["data"] and "last run" in r["value"]


def test_grey_signs_never_make_news():
    top = list(np.linspace(100, 130, 300))
    p = tc.evaluate(tc.Data(frame(top)))
    for r in p["checks"]:
        r["new"] = True
    txt = " ".join(w for _, w in tc.news(p))
    assert "RSI over 70" not in txt and "average stock below" in txt


def test_one_event_per_cluster():
    f = pd.Series([False] * 40, days(40))
    f.iloc[[5, 6, 9, 30]] = True
    assert tc.event_days(f) == [5, 30]


def test_value_shift_words():
    def rows(mids, vol=1000.0):
        return [{"day": f"d{i}", "val": m - 5, "vah": m + 5, "volume": vol} for i, m in enumerate(mids)]
    s = value_shift(rows([6989.5, 7234, 7349.5, 7408.5]))
    assert [x["pts"] for x in s["moves"]] == [244.5, 115.5, 59.0] and "much smaller" in s["word"]
    assert value_shift(rows([6989.5, 7234, 7349.5, 7408.5, 7376.5]))["word"] == "turned down"
    r = rows([100, 110, 120, 130, 90])
    r[-1]["volume"] = 10.0                                # a holiday half session is left out
    assert value_shift(r)["moves"][-1]["pts"] == 10
    assert value_shift(rows([1, 2])) is None


def test_pages_render():
    p = tc.evaluate(tc.Data(frame([*falling(), 104.0, 105, 105, 106])))
    h = card.safety_html(p)
    assert "Big-day hold" in h and "Questions and answers" in h and "<script" not in h and "NO DATA" in h
    assert "Turn watch" in card.card(p) and "No read tonight" in card.safety_html(None)
    assert "None" not in tc.text(p, [w for _, w in tc.news(p)])


def test_every_alerting_sign_has_a_detail_card():
    n = 300
    px = frame(falling(n), rsp=falling(n), qqew=falling(n), vix=[25.0] * n, vvix=[100.0] * n, vix9d=[24.0] * n, vix3m=[26.0] * n)
    d = tc.Data(px, adv5=pd.Series(400.0, px.index), washouts=[px.index[-3]])
    p = tc.evaluate(d)
    assert set(DETAILS) == {c.key for c in tc.CHECKS if c.alerts}
    for key, x in DETAILS.items():
        html = card.detail(key, p, d)
        assert x.means.split(".")[0] in unescape(html).replace("\u2011", "-") and "What proves it wrong" in html
    for key in ("fade_fire", "fade_fear_returns", "fade_last_day", "fade_exit", "lowry_turn"):
        assert 'id="body"' in card.detail(key, p, d)
    assert card.detail("t_rsi", p, d) is None              # grey signs have no card


def test_detail_numbers_are_the_tested_ones():
    """One home for the test numbers (CHECKS): a number typed on a card must be there too."""
    for key, x in DETAILS.items():
        home = tc.BY_KEY[key].numbers
        for big, _, words in x.tiles:
            for n in re.findall(r"\d+(?:\.\d+)?", big + " " + words):
                assert n in home or n in ("90",), (key, n)


def test_every_number_is_saved_so_its_trend_can_be_drawn():
    p = tc.evaluate(tc.Data(frame(falling())))
    r = row(p, "b_rsi")
    assert isinstance(r["num"], float) and r["trend"] in ("closer", "further", "same")
