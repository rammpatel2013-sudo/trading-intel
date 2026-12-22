"""The first "swing NVDA" picture (2026-12-22): trend, zones, gaps, hedging size, drawing on many kinds of stocks."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import pytest

from trading_intel.greeks.stock_levels import Leg, Levels, levels
from trading_intel.market import avwap as A
from trading_intel.market import stock_map as M
from trading_intel.report_pages import stock_map_card as C

NOW = datetime(2026, 12, 21, 16, 0)


def bars(n=300, start=100.0, step=0.1, scale=1.0, vol=2e6):
    out, d, px = [], date(2025, 10, 1), start
    for i in range(n):
        while d.weekday() > 4:
            d += timedelta(days=1)
        o, px = px, px + step + 1.2 * math.sin(i / 4)
        out.append([d.isoformat(), o * scale, (max(o, px) + 0.8) * scale, (min(o, px) - 0.8) * scale, px * scale, vol + 1e5 * (i % 7)])
        d += timedelta(days=1)
    return out


def opts(px, gex=1e6, **kw):
    d = {"call_wall": px * 1.04, "put_wall": px * 0.95, "gamma_flip": px * 0.97, "vanna_flip": px * 1.02}
    return Levels(spot=px, asof=NOW, expiries=[date(2026, 12, 24)], gex=gex, by_strike={px * 1.04: 5e5, px * 0.95: -4e5, px: 1e5},
                  front=date(2026, 12, 24), front_move=px * 0.02, **(d | kw))


def test_trend_words():
    up, down = [100 + i * 0.2 for i in range(260)], [200 - i * 0.2 for i in range(260)]
    assert M.trend(up, up[-1]) == ("up", "Above rising 50 and 200-day")
    assert M.trend(down, down[-1]) == ("down", "Below falling 50 and 200-day")
    assert M.trend(up, 141.0)[0] == "mixed" and M.trend(up[:30], 105)[0] == "mixed"
    assert M.trend(up[:120], up[119]) == ("up", "Above a rising 50-day")


def test_open_gaps_stay_only_while_untraded():
    flat = [["d", 100, 101, 99, 100, 1]] * 3
    up = [*flat, ["d", 110, 111, 109, 110, 1], ["d", 110, 112, 108, 111, 1]]
    assert M.open_gaps(up, 111, 1)["below"] == (101, 108)
    assert "below" not in M.open_gaps([*up, ["d", 108, 109, 100, 109, 1]], 109, 1)
    down = [*flat, ["d", 90, 91, 89, 90, 1]]
    assert M.open_gaps(down, 90, 1) == {"above": (91, 99)}


def test_hedging_needs_ten_percent_of_a_day():
    b = bars(vol=1e6)
    day = 100 * sum(x[5] for x in b[-20:]) / 20
    assert M.hedging(0.05 * day, b, 100)["state"] == "small"
    assert M.hedging(0.2 * day, b, 100)["state"] == "calm" and M.hedging(-0.2 * day, b, 100)["state"] == "hot"
    assert M.hedging(1.0, [], 100)["state"] == "none"


def test_priced_in_move_is_the_front_straddle():
    legs = [Leg(date(2026, 12, 24), float(k), cp, 0.4, 100, 0) for k in range(80, 121) for cp in "CP"]
    lv = levels(legs, 100.0, NOW)
    assert lv.front == date(2026, 12, 24) and 1.5 < lv.front_move < 4.5


@pytest.mark.parametrize("scale", [0.02, 1.0, 40.0])
@pytest.mark.parametrize("step", [0.15, -0.15, 0.0])
@pytest.mark.parametrize("kind", ["full", "none", "no flip"])
def test_draws_every_kind_of_stock(scale, step, kind):
    b = bars(start=140, step=step, scale=scale)
    r = A.read(b)
    lv = None if kind == "none" else opts(r.close, gamma_flip=None, vanna_flip=None) if kind == "no flip" else opts(r.close)
    m = M.build("ABC", b, r, lv, date(2027, 2, 24))
    h = C.page(m, "Dec 21 close").split("</style>")[1]
    assert "<script" not in h and "None" not in h and ">nan" not in h
    assert m["lo"] < min(x[3] for x in m["bars"]) and m["hi"] > max(x[2] for x in m["bars"])
    assert all(m["lo"] <= x["lo"] and x["hi"] <= m["hi"] for x in (*m["options"], *m["chart"]))
    assert ("No listed" in h) == (kind == "none")


def test_new_listing_and_earnings_before_the_expiry():
    b = bars(n=40)
    r = A.read(b)
    h = C.page(M.build("IPO", b, r, opts(r.close), date(2026, 12, 23)), "x")
    assert "Too little price history" in h and "Next earnings: Dec 23" in h


def test_break_tile_points_lower():
    b = bars()
    r = A.read(b)
    m = M.build("ABC", b, r, opts(r.close))
    assert m["under"]["hi"] < m["price"] and (m["next"] is None or m["next"]["hi"] < m["under"]["lo"])
