# ruff: noqa: E501, RUF001
"""Two-bar SPX map (2026-12-21): levels, agree zones, drawing - on the real 12/21 close numbers and edge cases."""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
from itertools import pairwise

import pytest

from trading_intel.market import price_map as pm
from trading_intel.report_pages import price_map_card as card

FLIPS = {"0dte": 7281.3, "week": 7255.0, "month": 7289.5, "all": 7313.7}


def bars(n=220, last=7348.56):
    """Daily bars shaped like the fall: 7,844.52 high, 6,882.66 low, closes set so the averages are known."""
    d0 = date(2026, 12, 21)
    out = [{"day": d0 - timedelta(days=n - 1 - i), "high": 7400.0, "low": 7360.0,
            "close": 7203.9 if i >= n - 20 else 7595.2 if i >= n - 50 else 7359.6} for i in range(n)]
    out[-54] |= {"high": 7844.52, "close": 7819.83}
    out[-22] |= {"low": 6882.66, "close": 6918.45}
    out[-2] |= {"high": 7317.13, "low": 7181.06, "close": 7301.33}
    out[-1] |= {"high": 7366.67, "low": 7316.62, "close": last}
    return out


def raw(**kw):
    vol = {"base": 7000.0, "row": 1.0, "vol": [float(i % 97) for i in range(600)], "since": date(2026, 11, 9)}
    d = {"spot": 7348.56, "straddle": 40.4, "rails": [7308, 7389], "regime": "pos", "flips": dict(FLIPS), "call_wall": 7400.0,
         "puts": [7000.0, 7300.0, 7250.0], "bars": bars(), "volume": vol, "expiring": 0.094, "live": False,
         "prior": {"day": date(2026, 12, 21), "high": 7366.67, "low": 7316.62, "close": 7348.56, "poc": 7339.0, "val": 7330.0, "vah": 7353.0}}
    return d | kw


def test_fib_of_the_big_drop():
    f = pm.fib_lines(bars())
    assert f["drop"] and [round(p) for p, _ in f["lines"]] == [7250, 7364, 7477]


def test_fib_turns_round_on_a_fresh_high():
    b = bars()
    b[-1]["high"] = 7900.0
    f = pm.fib_lines(b)
    assert not f["drop"] and f["lines"][0][1] == "Fib 38%" and f["lines"][0][0] > f["lines"][2][0]


def test_real_close_zones():
    m = pm.build(raw())
    f, c = m["floor"], m["ceiling"]
    assert (round(f["lo"]), round(f["hi"])) == (7300, 7317)
    assert (round(c["lo"]), round(c["hi"])) == (7379, 7400)
    assert any(round(z["lo"]) == 7250 and round(z["hi"]) == 7255 for z in m["zones"])
    assert m["state"] == "calm" and m["flips_above"] == 4 and m["switch"] == [7281.3, 7313.7]
    assert not any(x["lo"] == 7000 for x in m["options"])           # out of reach
    assert any(n.endswith("close (gap)") for x in m["chart"] for n in x["names"])  # Monday's low held above Friday's close


def test_zone_never_too_wide_and_needs_both_sides():
    o = [{"lo": 7300.0 + 8 * i, "hi": 7300.0 + 8 * i} for i in range(10)]
    assert pm.agree(o, [], 7350) == []
    zs = pm.agree(o, [{"lo": 7304.0, "hi": 7304.0}, {"lo": 7370.0, "hi": 7370.0}], 7350)
    assert zs and all(z["hi"] - z["lo"] <= pm.WIDE * 7350 for z in zs)


def test_state_follows_flips_and_regime():
    assert pm.build(raw(regime="neg"))["state"] == "mixed"
    assert pm.build(raw(spot=7240.0, regime="neg", rails=[7200, 7280]))["state"] == "hot"
    assert pm.build(raw(spot=7300.0, regime="pos", rails=[7260, 7340]))["state"] == "mixed"


def test_tiles_say_what_the_levels_say():
    h = card.card(pm.build(raw()), "SPX map · Tue Dec 22 · 9:05 AM")
    for t in ("Slows moves", "above all 4 flips", "±40 points", "7,308 to 7,389", "9%", "If 7,281 breaks", "7,250–55 next", "OPTIONS"):
        assert t in h, t
    h = card.card(pm.build(raw(spot=7240.0, regime="neg", rails=[7200, 7280])), "x")
    assert "Speeds moves" in h and "is won back" in h


@pytest.mark.parametrize("drop", ["flips", "call_wall", "puts", "bars", "prior", "volume", "expiring", "rails", "all"])
def test_missing_pieces_still_draw(drop):
    d = copy.deepcopy(raw())
    for q in ("flips", "call_wall", "puts", "bars", "prior", "volume", "expiring", "rails") if drop == "all" else (drop,):
        d[q] = None
    h = card.card(pm.build(d), "x").split("</style>")[1]
    assert "<script" not in h and "None" not in h and "nan" not in h


def test_labels_never_overlap():
    y = card.tidy([10, 12, 14, 300, 305], 41, 0, 400)
    assert all(b - a >= 40.9 for a, b in pairwise(y)) and y[0] >= 0 and y[-1] <= 400.1


def test_daily_adds_the_session_quotes_do_not_have_yet():
    class S:
        def execute(self, q):
            return self

        def all(self):
            return [(date(2026, 12, 18), 7317.0, 7181.0, 7301.33)]

    m15 = {date(2026, 12, 21): [{"ts": datetime(2026, 12, 21, 15, 45), "open": 7340.0, "high": 7366.67, "low": 7316.62, "close": 7348.56}],
           date(2026, 12, 22): [{"ts": datetime(2026, 12, 22, 9, 30), "high": 1.0, "low": 1.0, "close": 1.0}]}
    got = pm._daily(S(), date(2026, 12, 22), m15)
    assert [b["close"] for b in got] == [7301.33, 7348.56]


def test_plan_pages_use_the_map_when_it_is_there():
    from trading_intel.report_pages import day_plan_pages as g

    p = {"spot": 7338.1, "straddle": 9.5, "regime": "pos", "rails": [7308, 7384], "roles": {}, "when": "14:00", "basis": "OI"}
    assert "OPTIONS" not in g.pages(p, None, None, date(2026, 12, 21))[0][1]
    assert "OPTIONS" in g.pages(p | {"map": pm.build(raw())}, None, None, date(2026, 12, 21))[0][1]


def test_load_from_the_database(monkeypatch):
    """The whole loader on a small SQLite copy: today's half-day bars never leak in, walls and flips are read."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory.models import GexTerm, QuoteDaily
    from trading_intel.memory.models_flow import Bars15m

    eng = create_engine("sqlite://")
    for t in (GexTerm, QuoteDaily, Bars15m):
        t.__table__.create(eng)
    day = date(2026, 12, 22)
    monkeypatch.setattr("trading_intel.timeutils.eastern_now", lambda: datetime(2026, 12, 22, 9, 5))
    monkeypatch.setattr("trading_intel.greeks.session_levels.read", lambda *a, **k: {
        "found": True, "for_session": "2026-12-22", "books": {b: {"flip": v} for b, v in FLIPS.items()}})
    monkeypatch.setattr("trading_intel.mcp.extra_tools.get_walls", lambda *a, **k: {
        "call_wall": 7400.0, "put_top_strikes": [{"strike": 7000.0}, {"strike": 7300.0}, {"strike": 7250.0}]})
    with Session(eng) as s:
        for b in bars()[:-1]:                                     # quotes_daily stops at the session before
            s.add(QuoteDaily(symbol="SPX", date=b["day"], open=b["close"], high=b["high"], low=b["low"], close=b["close"], volume=1))
        t = datetime(2026, 12, 21, 9, 30)
        for i in range(26):
            s.add(Bars15m(symbol="SPX", source="fmp", ts=t + timedelta(minutes=15 * i), open=7340, high=7366.67 if i == 0 else 7345,
                          low=7316.62 if i == 10 else 7335, close=7348.56 if i == 25 else 7340, volume=100.0))
        s.add(Bars15m(symbol="SPX", source="fmp", ts=datetime(2026, 12, 22, 9, 30), open=1, high=1, low=1, close=1, volume=1.0))
        for e, g in ((day, 10.0), (date(2026, 12, 23), -30.0), (date(2026, 12, 21), 500.0)):
            s.add(GexTerm(symbol="SPX", ts=datetime(2026, 12, 21, 16, 5), expiration=e, dte=1, gex=g, source="convex"))
        s.commit()
        m = pm.load(s, day, datetime(2026, 12, 22, 9, 5), {"spot": 7348.56, "straddle": 40.4, "rails": [7308, 7389], "regime": "pos"})
    assert m["gaps"] == [] and m["expiring"] == pytest.approx(0.25) and m["flips_n"] == 4
    names = [n for x in m["chart"] for n in x["names"]]
    assert "Mon low" in names and "Mon busiest price" in names and m["volume"]["since"] == date(2026, 12, 21)
    assert "Slows moves" in card.card(m, "x")
