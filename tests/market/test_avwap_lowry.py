"""2026-12-21: one VWAP definition, the daily-line + 4-hour-turn read, the swing list, and the Lowry alert."""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from trading_intel.market import avwap as A
from trading_intel.market import exchange_breadth as xb
from trading_intel.market import lowry
from trading_intel.memory.models import BreadthSnapshot, Signal
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar, EquityProfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


def weekdays(n: int, end: date = date(2026, 12, 18)) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def uptrend_with_dip() -> tuple[list, list]:
    """A rising stock that dips to its lines, then turns up on the 4-hour chart in the last session."""
    ds = weekdays(260)
    px = [100 + 0.1 * i for i in range(250)] + [125, 123.5, 121.5, 119.5, 117.5, 115.5, 114, 113, 113, 116]
    daily = [[d.isoformat(), p, p + 1, p - 1, p, 1e6] for d, p in zip(ds, px, strict=True)]
    h4 = []
    for d, p in list(zip(ds, px, strict=True))[-20:]:
        h4 += [[f"{d} 09:30", p, p + .5, p - .9, p - .2, 5e5], [f"{d} 13:30", p, p + .6, p - .5, p, 5e5]]
    return daily, h4


def test_wavg_is_the_one_definition() -> None:
    from trading_intel.market import es_tape, tape
    from trading_intel.market.confluence_layers import anchored_vwap

    class B:
        def __init__(self, d, h, lo, c, v):  # noqa: ANN001
            self.d, self.high, self.low, self.close, self.volume = d, h, lo, c, v
    bars = [B(date(2026, 1, 5), 11, 9, 10, 100), B(date(2026, 1, 6), 21, 19, 20, 300), B(date(2026, 1, 7), 1, 1, 1, 0)]
    want = (10 * 100 + 20 * 300) / 400
    assert tape.anchored_vwap(bars) == pytest.approx(want) == pytest.approx(anchored_vwap(bars, date(2026, 1, 1)))
    assert es_tape.vwap([{"high": b.high, "low": b.low, "close": b.close, "volume": b.volume} for b in bars]) == want
    assert A.wavg([]) is None and tape.anchored_vwap([]) is None
    rows = [[str(b.d), b.close, b.high, b.low, b.close, b.volume] for b in bars]
    assert A.line(rows, 0)[-1] == pytest.approx(want) and A.line(rows, 1)[0] is None


def test_turn_needs_the_dip_and_the_higher_high() -> None:
    daily, h4 = uptrend_with_dip()
    r = A.read(daily, h4)
    assert r.state == "TURN" and r.touched and r.stop < r.dip < r.close and r.has_h4
    assert all(r.lines[q]["up"] for q in r.touched)
    flat = [*h4[:-2], [h4[-2][0], 113, 113.2, 112.6, 113, 1], [h4[-1][0], 113, 113.2, 112.6, 113, 1]]
    assert A.read(daily, flat).state != "TURN"
    assert A.read(daily, h4[:-2]).has_h4 is False          # yesterday's 4-hour bars never time today's entry
    assert A.read(daily[:20]).state == "NO DATA"


def test_a_stock_listed_this_year_has_no_jan_1_line() -> None:
    daily = [[d.isoformat(), 10, 11, 9, 10, 1e5] for d in weekdays(60)]
    assert "ytd" not in A.anchors(daily)


def test_pick_filters_and_caps() -> None:
    ok = dict(av_state="TURN", av_n=2, av_5up=True, above200=True, dv20=5e7, close=50.0, av_stop=48.0)
    rows = [{**ok, "symbol": f"S{i:02d}"} for i in range(15)] + [{**ok, "symbol": "BEST", "av_n": 3}]
    rows += [{**ok, "symbol": "THIN", "dv20": 1e6}, {**ok, "symbol": "ONE", "av_n": 1}, {**ok, "symbol": "WAIT", "av_state": "AT LINE"},
             {**ok, "symbol": "RAN", "av_stop": 40.0}, {**ok, "symbol": "FUND", "is_etf": True, "av_n": 4}]
    got = A.pick(rows)
    assert not {"RAN", "FUND"} & {x["symbol"] for x in A.pick(rows, 99)}
    assert len(got) == A.LIST_MAX and got[0]["symbol"] == "BEST" and got[0]["risk"] == pytest.approx(0.04)


def test_card_draws_every_state() -> None:
    from trading_intel.report_pages import vwap_card as V

    daily, h4 = uptrend_with_dip()
    r = A.read(daily, h4)
    html = V.page("ABC", daily, h4, r)
    assert "4-hour" in html.replace("&#8209;", "-") and "<script" not in html and "stop " in html
    assert "No 4" in V.page("ABC", daily, [], A.read(daily, []))
    for s in ("AT LINE", "ABOVE", "BELOW", "MIXED"):
        r.state = s
        assert all(V.words("ABC", r))


@pytest.fixture
def sf():  # noqa: ANN201
    eng = create_engine("sqlite://")
    for m in (EquityBar, EquityProfile, CompassDaily, BreadthSnapshot, Signal):
        m.__table__.create(eng)
    return sessionmaker(eng, class_=Session)


def test_scan_fills_every_stock_and_the_list_reads_it_back(sf, tmp_path, monkeypatch) -> None:  # noqa: ANN001
    import stock_vwap as sv

    monkeypatch.setattr(sv, "DIR", tmp_path)
    daily, h4 = uptrend_with_dip()
    (tmp_path / "ABC.json").write_text(__import__("json").dumps({"h4": h4}))
    day = date(2026, 12, 18)
    with sf() as s:
        for sym in ("ABC", "NOOPT"):
            for d, o, h, lo, c, v in daily:
                s.add(EquityBar(symbol=sym, date=date.fromisoformat(d), open=o, high=h, low=lo, close=c, volume=int(v)))
        s.add(CompassDaily(symbol="ABC", date=day, close=116.0, tc_dv20=9e7, tc_above200=True, sa_stage="2"))
        s.commit()
    for _ in range(2):                                       # safe to run again
        assert sv.scan(sf)["rows"] == 2
    with sf() as s:
        got = {r.symbol: r for r in s.execute(select(CompassDaily)).scalars()}
        assert got["ABC"].av_state == "TURN" and got["ABC"].sa_stage == "2" and got["ABC"].tc_dv20 == 9e7
        assert got["NOOPT"].av_state != "TURN" and got["NOOPT"].av_ytd
        assert "None passed the filters" in sv.listing(s)                 # one line and a falling 5-day average
        got["ABC"].av_n, got["ABC"].av_5up = 2, True
        s.commit()
        assert "**ABC**" in sv.listing(s) and "not a buy signal" in sv.listing(s) and "NOOPT" not in sv.listing(s)


# ---------------------------------------------------------------- Lowry
def day_row(d: date, vol: float, pts: float) -> dict:
    return {"ts": d, "up_volume": vol * 1000, "down_volume": (1 - vol) * 1000, "points_gained": pts * 100, "points_lost": (1 - pts) * 100}


def test_lowry_events_are_rare_and_need_both_halves() -> None:
    ds = weekdays(12)
    mk = lambda *v: lowry.days([day_row(d, a, b) for d, (a, b) in zip(ds, v, strict=False)])  # noqa: E731
    assert lowry.events(mk((.08, .30), (.13, .05), (.95, .95), (.85, .8), (.85, .8))) == []       # no true panic first
    e = lowry.events(mk((.08, .05), (.09, .04), (.5, .5), (.85, .8), (.84, .8), (.9, .95), (.85, .8)))
    assert [(x["kind"], x["day"]) for x in e] == [("PANIC", ds[0]), ("TURN", ds[4])]            # one post each
    assert lowry.events(mk((.08, .05), (.92, .93)))[-1]["how"] == "a 90% up day"
    assert "90% down day" in lowry.text(e[0], mk((.08, .05))[0]) and "Not a sure thing" in lowry.text(e[1], mk((.85, .8))[0])


def test_points_and_the_alert_posts_once(sf, monkeypatch) -> None:  # noqa: ANN001
    from trading_intel.posts import deliver
    from trading_intel.scheduler.jobs import exchange_breadth as job

    d0, d1 = date(2026, 12, 17), date(2026, 12, 18)
    bars = lambda a, b: [{"date": d0, "high": a, "low": a, "close": a, "volume": 10}, {"date": d1, "high": b, "low": b, "close": b, "volume": 10}]  # noqa: E731
    rows = {"UP": xb.per_symbol(bars(10, 12), [d1]), "DN": xb.per_symbol(bars(50, 45), [d1]), "BRK": xb.per_symbol(bars(700000, 690000), [d1])}
    ny = xb.aggregate(rows, dict.fromkeys(rows, "nyse"))["nyse"][d1]
    assert ny["points_gained"] == 2 and ny["points_lost"] == 5 and ny["decliners"] == 2
    sent = []
    monkeypatch.setattr(deliver, "send", lambda post, text, files=(), settings=None: sent.append((post, text)) or True)
    with sf() as s:
        r = day_row(d1, .07, .04)
        s.add(BreadthSnapshot(id=1, source="nyse", **{**r, "up_volume": 70, "down_volume": 930}))
        s.commit()
        assert job.lowry_alert(s, None, d0) == "" and sent == []
        assert job.lowry_alert(s, None, d1) == "PANIC" and job.lowry_alert(s, None, d1) == "PANIC"
        assert [p for p, _ in sent] == ["lowry"]


def test_points_back_fill_touches_empty_cells_only(sf) -> None:  # noqa: ANN001
    from trading_intel.scheduler.jobs import exchange_breadth as job

    d0, d1, d2 = date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)
    with sf() as s:
        for d, c in ((d0, 10), (d1, 12), (d2, 11)):
            s.add(EquityBar(symbol="UP", date=d, open=c, high=c, low=c, close=c, volume=10))
        s.add(BreadthSnapshot(id=1, ts=d1, source="nyse", up_volume=5))
        s.add(BreadthSnapshot(id=2, ts=d2, source="nyse", points_gained=9.0, points_lost=9.0))
        s.commit()
        assert job.fill_points(s, {"UP": "nyse"}, d1)["points_rows"] == 1
        a, b = s.execute(select(BreadthSnapshot).order_by(BreadthSnapshot.ts)).scalars()
        assert (a.points_gained, a.points_lost, a.up_volume, b.points_gained) == (2.0, 0.0, 5, 9.0)


def test_bot_words() -> None:
    import discord_bot as bot

    assert bot.wants_list("swing", "stocks") and bot.wants_list("$SWING", "general") and not bot.wants_list("swing", "general")
    for t in ("swing NOW", "swing now", "SWING $NOW", "NOW swing", "now swing", "$swing NOW"):
        assert bot.swing_ticker(t, "stocks") == "NOW", t
    assert bot.swing_ticker("swing BRK-B", "stocks") == "BRK.B"
    assert bot.swing_ticker("$swing MU", "general") == "MU" and bot.swing_ticker("swing MU", "general") is None
    for t in ("swing", "swing trade ideas", "NOW", "swing swing"):
        assert bot.swing_ticker(t, "stocks") is None, t


class FakeFmp:
    """FMP through CVForge: newest bar first, like the vendor."""

    daily: list = []
    h4: list = []

    def __init__(self, *a, **k) -> None:  # noqa: ANN002, ANN003
        pass

    def chain(self, symbol: str):  # noqa: ANN201
        import pandas as pd

        rows = [(e, k, kind, 0.45, 900 if (k, kind) in ((125, "call"), (105, "put")) else 100, 20)
                for e in ("2026-12-24", "2026-12-31", "2027-01-08", "2027-01-29") for k in range(95, 140) for kind in ("call", "put")]
        return pd.DataFrame(rows, columns=["expiration", "strike", "opt_kind", "iv", "oi", "volume"]) if symbol != "NOOPT" else pd.DataFrame()

    def fmp(self, endpoint: str, params: dict) -> list:
        rows = self.daily if "eod" in endpoint else self.h4
        return [dict(zip(("date", "open", "high", "low", "close", "volume"), b, strict=True)) for b in rows][::-1]


@pytest.fixture
def live(monkeypatch, tmp_path):  # noqa: ANN001, ANN201
    import stock_vwap as sv

    from trading_intel.clients import cvforge, schwab_quotes
    from trading_intel.report_pages import fear_kit

    FakeFmp.daily, FakeFmp.h4 = uptrend_with_dip()
    monkeypatch.setattr(cvforge, "CVForgeClient", FakeFmp)
    pages: list = []
    monkeypatch.setattr(fear_kit, "shoot", lambda p, out: (pages.extend(p) or [tmp_path / "x.png"], []))
    q: dict = {}
    monkeypatch.setattr(schwab_quotes, "get_quotes", lambda syms: {s: {"last": q["px"]} for s in syms if q})
    return sv, q, pages


def test_live_tile_before_the_open_uses_the_premarket_price(live) -> None:  # noqa: ANN001
    sv, q, pages = live
    q["px"] = 117.25
    res = sv.card(None, "ABC", datetime(2026, 12, 21, 6, 40))
    assert res["text"].startswith("**ABC** 117.25 · Pre-market 6:40 AM") and [n for n, _ in pages] == ["ABC_map", "ABC_vwap", "ABC_levels"]
    assert "ABC map · Pre&#8209;market 6:40 AM · $117.25" in pages[0][1] and "Priced" in pages[0][1]
    assert "now 117.25" in pages[1][1] and "still open" not in res["text"] and "vol POC" in pages[1][1]
    assert "3 expiries): call wall 125.00 · put wall 105.00" in res["text"] and "option levels" in pages[2][1]
    pages.clear()
    assert "No listed options" in sv.card(None, "NOOPT", datetime(2026, 12, 21, 6, 40))["text"] and [n for n, _ in pages] == ["NOOPT_map", "NOOPT_vwap"]
    q.clear()                                                          # Schwab login expired: say it is Friday's close
    assert "116.00 · Dec 18 close" in sv.card(None, "ABC", datetime(2026, 12, 21, 6, 40))["text"]
    q["px"] = 11.7                                                     # ten times off = split or wrong ticker, ignored
    assert "116.00 · Dec 18 close" in sv.card(None, "ABC", datetime(2026, 12, 21, 6, 40))["text"]


def test_live_tile_in_the_session_moves_todays_bars(live) -> None:  # noqa: ANN001
    sv, q, _ = live
    day = "2026-12-21"
    FakeFmp.h4 = [*FakeFmp.h4, [f"{day} 09:30:00", 116, 116.4, 115.5, 116.2, 4e5]]      # no daily row for today yet
    q["px"] = 118.0
    now = datetime(2026, 12, 21, 14, 0)
    d, h = sv.live_bars(None, "ABC", now)
    assert d[-1][0] == day and d[-1][4] == 116.2
    assert sv.put_live(d, h, 118.0, now) == "Live 2:00 PM"
    assert h[-1][0] == f"{day} 13:30" and h[-1][4] == d[-1][4] == d[-1][2] == 118.0 and h[-2][4] == 116.2
    assert "118.00 · Live 2:00 PM" in sv.card(None, "ABC", now)["text"]
    q.clear()                                                          # no Schwab: FMP's newest bar is the price
    assert "116.20 · Live 2:00 PM" in sv.card(None, "ABC", now)["text"]
    assert sv.put_live([["2026-12-24", 1, 1, 1, 1, 1]], [], 1.0, datetime(2026, 12, 24, 13, 30)) == "After hours 1:30 PM"


def test_live_tile_says_when_fmp_has_nothing(live, monkeypatch) -> None:  # noqa: ANN001
    import discord_bot as bot

    sv, _, _ = live
    FakeFmp.daily, FakeFmp.h4 = [], []
    assert "no price bars" in sv.card(None, "ZZZZ", datetime(2026, 12, 21, 11, 0))["text"]

    def boom(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("502")
    monkeypatch.setattr(sv, "card", boom)
    assert "did not answer" in bot.swing_card("NOW")["text"]


def test_an_open_4_hour_bar_is_called_open() -> None:
    from trading_intel.report_pages import vwap_card as V

    daily, h4 = uptrend_with_dip()
    assert "still open" in V.words("ABC", A.read(daily, h4), True)[1] and "still open" not in V.words("ABC", A.read(daily, h4))[1]


def test_stock_levels_follow_the_house_rules() -> None:
    from trading_intel.greeks.stock_levels import Leg, levels

    now = datetime(2026, 12, 21, 19, 22)
    legs = [Leg(e, float(k), cp, 0.45, 900.0 if (k, cp) in ((85, "C"), (90, "C"), (75, "P"), (70, "P")) else 200.0, 50.0)
            for e in (date(2026, 12, 24), date(2026, 12, 31), date(2027, 1, 8), date(2027, 1, 15)) for k in range(60, 101) for cp in "CP"]
    L = levels(legs, 78.86, now)
    assert L.expiries == [date(2026, 12, 24), date(2026, 12, 31), date(2027, 1, 8)] and not L.fallback   # 21 days, Jan 15 is 25
    assert (L.call_wall, L.put_wall) == (85.0, 75.0) and L.gamma_flip and L.vanna_flip and L.em > 0
    assert abs(sum(L.by_strike.values()) - L.gex) < 1e-6 * max(1.0, abs(L.gex))
    only_far = levels([x for x in legs if x.expiry == date(2027, 1, 15)], 78.86, now)
    assert only_far.fallback and only_far.expiries == [date(2027, 1, 15)]
    assert levels([], 78.86, now) is None
    from trading_intel.report_pages import levels_card as C

    html = C.page("NOW", L, "Live 2:00 PM")
    assert "call wall 85.00" in html and "gamma flip" in html and "<script" not in html and "3 expiries" in html


def test_lines_up_needs_1_percent_and_keeps_the_closest() -> None:
    m = A.lines_up({"Call wall": 85.0, "Put wall": 75.0, "Gamma flip": None, "Vanna flip": 60.0},
                   {"ytd": 84.4, "high": 85.5, "val": 74.24, "poc": 75.2, "low": None})
    assert [(x["option"], x["line"]) for x in m] == [("Put wall", "3-month most-traded price"), ("Call wall", "52-week-high line")]
    assert A.lines_up_text(m, n=1) == "Put wall 75.00 sits on the 3-month most-traded price 75.20."
    assert A.lines_up({"Put wall": 75.0}, {"val": 74.24}) == [] and A.lines_up_text([]) == ""
