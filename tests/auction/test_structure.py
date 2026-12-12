"""'Where the value went' (2026-12-11): six-week window, nodes, thinnest price, zone filled, POC move rank, swing
given back, facilitation, TTWD tells, options read, page section."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

from trading_intel.auction import profile as pf
from trading_intel.auction import structure as st
from trading_intel.auction import structure_opts as so
from trading_intel.auction import structure_page as sp

SPEC = pf.SPECS["ES"]


def _sessions(n: int, start: date = date(2026, 10, 26)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _day(d: date, centre: float, width: float, vol: float = 60_000.0) -> list[dict]:
    """26 cash bars oscillating around ``centre`` +- ``width``."""
    out = []
    for i in range(26):
        t = datetime.combine(d, time(9, 30)) + timedelta(minutes=15 * i)
        mid = centre + width * math.sin(i / 2.0)
        out.append({"ts": t, "open": mid, "high": mid + 2, "low": mid - 2, "close": mid, "volume": vol})
    return out


def _bars(last_centre: float = 101.0) -> list[dict]:
    """30 sessions trading two humps (around 95 and 110), then the day trading in the gap between them."""
    days = _sessions(31)
    out = []
    for i, d in enumerate(days[:-1]):
        out += _day(d, 95.0 if i % 2 else 110.0, 2.0)
    out += _day(days[-1], last_centre, 1.5, vol=90_000.0)
    return out


def _rows(bars: list[dict]) -> list[dict]:
    return pf.daily_rows(bars, pf.Spec("ES", "SPX", 0.25, 1.0, 2, 4, "S&P"))


def test_nodes_thinnest_and_zone_filled():
    bars = _bars()
    rows = _rows(bars)
    s = st.build(bars, rows, pf.Spec("ES", "SPX", 0.25, 1.0, 2, 4, "S&P"), last=100.0)
    assert s and s["comp"]["sessions"] == 30
    assert 93 <= s["node_lo"] <= 97 and 108 <= s["node_hi"] <= 112
    assert s["node_lo"] < s["thinnest"] < s["node_hi"]
    assert s["filled"] > 100           # one heavy day in a gap the window barely traded
    assert s["where"] == "inside the window's value area"
    assert [x["label"] for x in s["sets_up"] if x.get("last")] == ["Last (overnight)"]
    assert len(s["facilitation"]) == 13 and all(abs(f["x"] - 1.5) < 0.01 for f in s["facilitation"])


def test_poc_move_rank_and_width():
    rows = [{"day": f"2026-11-{i + 1:02d}", "poc": p, "val": p - 5, "vah": p + 5} for i, p in
            enumerate([100, 110, 105, 140, 141, 100])]
    mv = st.poc_moves(rows)
    assert [m["move"] for m in mv] == [10, -5, 35, 1, -41]
    assert st.rank_of(mv) == 1
    assert st.rank_of(mv[:-1]) == 4


def test_swing_measures_last_confirmed_leg():
    base = [(100, 98), (99, 96), (97, 90), (95, 91), (100, 94), (106, 99), (110, 104), (108, 103), (104, 101), (103, 99)]
    rows = [{"day": f"2026-11-{i + 1:02d}", "high": h, "low": lo} for i, (h, lo) in enumerate(base)]
    sw = st.swing(rows, pct=2.5)
    assert sw["dir"] == "rally" and sw["from"] == 90 and sw["to"] == 110
    assert sw["given_back"] == round(100 * (110 - 99) / 20)


def _row(day: str, **kw: float) -> dict:
    r = {"day": day, "open": 100, "high": 110, "low": 90, "close": 100, "poc": 100, "val": 97, "vah": 103,
         "range": 20, "close_pct": 50, "tail_low": 0.0, "tail_high": 0.0}
    r.update(kw)
    return r


def test_tells_tail_late_low_two_day_turn_and_waterfall():
    d = date(2026, 12, 10)
    rth = [{"ts": datetime.combine(d, time(9, 30)) + timedelta(minutes=15 * i), "high": 110 - i * 0.5,
            "low": 108 - i * 0.7, "volume": 1} for i in range(26)]
    rows = [_row("2026-12-07", poc=120), _row("2026-12-08", poc=115), _row("2026-12-09", poc=110, close=104, vah=103),
            _row("2026-12-10", poc=100, close=91, low=90, val=97, close_pct=5, tail_high=5.0)]
    names = [t["name"] for t in st.tells(rows, rth, 1.0)]
    assert "Selling tail" in names          # 5 points at the high, made 09:30
    assert "Low made last" in names         # the low printed in the last half hour, close on it
    assert "Two-day value turn down" in names
    assert any(n.startswith("Waterfall POCs") for n in names)


def _snap(atm: float, skew: float, iv0: float, expiry: date) -> list[dict]:
    out = []
    for k in range(6600, 7600, 25):
        m = math.log(k / atm)
        iv = iv0 - skew * m
        for cp in ("C", "P"):
            sd = iv * math.sqrt(10 / 365)
            d1 = -m / sd + 0.5 * sd
            n = 0.5 * (1 + math.erf(d1 / math.sqrt(2)))
            out.append({"expiry": expiry, "strike": float(k), "cp": cp, "iv": iv, "delta": n if cp == "C" else n - 1})
    return out


def test_options_read_fixed_strike_and_skew():
    day = date(2026, 12, 10)
    e1, e2 = so.monthly_expiries(day)
    assert (e1, e2) == (date(2026, 12, 18), date(2027, 1, 15))
    snaps = {}
    for d, kind, iv0, skew in ((date(2026, 12, 4), "eod", 0.20, 0.6), (date(2026, 12, 9), "eod", 0.20, 0.6),
                               (day, "am", 0.20, 0.6), (day, "eod", 0.24, 0.9)):
        snaps[(d, kind)] = _snap(7100, skew, iv0, e1) + _snap(7100, skew, iv0 - 0.01, e2)
    snaps[(day, "am")].append({"expiry": e1, "strike": 7110.0, "cp": "P", "iv": 0.05, "delta": -0.45})  # stale mark
    o = so.options_read(snaps, day, 7075.0)
    f = o["expiries"][0]
    assert f["expiry"] == "2026-12-18" and f["strike"] == 7075.0 and o["week_from"] == "2026-12-04"
    assert f["day_lo"] > 3 and f["iv_close"] > f["iv_am"]
    assert f["rr_close"] > 0 and o["rr_note"] == "two-week high"
    assert all(r["strike"] != 7110.0 for r in so.clean(snaps[(day, "am")]))


def test_section_renders_without_sideways_parts():
    bars = _bars()
    s = st.build(bars, _rows(bars), pf.Spec("ES", "SPX", 0.25, 1.0, 2, 4, "S&P"), last=100.0)
    html = sp.section(s, "ES")
    assert html.startswith('<section id="value-es">') and "Where the value went" in html
    assert html.count("<svg") == 5 and "Trade facilitation" in html
    assert sp.section(None, "ES") == ""
