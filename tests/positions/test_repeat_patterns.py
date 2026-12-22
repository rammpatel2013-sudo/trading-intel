"""Repeat traders by pattern (2026-12-22): shapes, matching without side, chance check, rolls, pairs, slow habits."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from trading_intel.positions import repeat_events as RE
from trading_intel.positions import repeat_patterns as RP
from trading_intel.report_pages import repeat_card as C
from trading_intel.timeutils import is_trading_session

A, B = date(2026, 12, 17), date(2026, 12, 18)


def sessions(first: date, n: int) -> list[date]:
    out = []
    while len(out) < n:
        if is_trading_session(first):
            out.append(first)
        first += timedelta(days=1)
    return out


def ev(d: date, strikes: list[float], cp: str = "P", td: int = 1, lots: int = 1500, at: str = "10:00", spot: float = 7000,
       kind: str | None = None) -> dict:
    exp = d
    while RE.trading_days(d, exp) < td:
        exp += timedelta(days=1)
    legs = [("SPXW", exp, float(k), cp, lots, 1.0 + i, None) for i, k in enumerate(sorted(strikes))]
    h, m = map(int, at.split(":"))
    t = datetime(d.year, d.month, d.day, h, m)
    e = {"kind": kind or RE.kind(legs), "legs": legs, "lots": lots, "clips": 2, "big": lots // 2, "t0": t, "t1": t, "at": t,
         "spot": spot, "date": d, "td": td, "gap": 0, "vol": 0.2, **RE.features(RE.kind(legs), legs, spot)}
    e["key"] = RE.event_key(e)
    return e


def noise(days: list[date], per_day: int = 12, seed: int = 1) -> list[dict]:
    r, out = random.Random(seed), []
    for d in days:
        for _ in range(per_day):
            k = 7000 - r.choice(range(50, 1500, 5))
            out.append(ev(d, [k - r.choice([25, 50, 100, 200, 300]), k], td=r.randint(1, 60), lots=r.randint(500, 9000),
                          at=f"{r.randint(9, 15)}:{r.randint(30, 59)}"))
    return out


def test_shapes():
    def k(*legs):
        return RE.kind([("SPXW", e, s, cp, n, 1.0, None) for e, s, cp, n in legs])

    assert k((A, 7000, "P", 10)) == "single"
    assert k((A, 6900, "P", 10), (A, 7000, "P", 10)) == "vertical"
    assert k((A, 6900, "P", 10), (A, 7000, "P", 20)) == "ratio"
    assert k((A, 6600, "P", 9), (A, 6700, "P", 9), (A, 7200, "C", 9), (A, 7300, "C", 9)) == "iron"
    assert k((A, 7000, "C", 9), (A, 7000, "P", 9), (A, 8000, "C", 9), (A, 8000, "P", 9)) == "box"
    assert k((A, 7200, "C", 10), (A, 7250, "C", 20), (A, 7300, "C", 10)) == "fly"
    assert k((A, 7000, "P", 10), (B, 7000, "P", 10)) == "calendar"
    assert RE.trading_days(date(2026, 12, 24), date(2026, 12, 28)) == 1        # Christmas + weekend


def test_financing_is_left_out():
    legs = [("SPX", A, 7000.0, "P", 9, 1.0, None), ("SPX", A, 8000.0, "C", 9, 1.0, None)]
    assert RE.is_financing("call_put", legs)
    assert not RE.is_financing("call_put", [legs[0], ("SPX", A, 7150.0, "C", 9, 1.0, None)])


def test_day_events_adds_clips_and_ignores_the_side():
    t = datetime(2026, 12, 17, 9, 31)
    rows = []
    for i, n in enumerate((400, 300)):
        for k, p in ((7325, 0.35), (7425, 0.15)):
            rows.append((t + timedelta(seconds=i), "SPXW", B, k, "C", p, n, 7100.0, 0.02, 0.2))
    rows.append((t, "SPXW", B, 7000, "P", 9.0, 3, 7100.0, -0.2, 0.2))          # small print = crowd
    out = RE.day_events(pd.DataFrame(rows, columns=list(RE.COLS)), A)
    assert len(out) == 1
    e = out[0]
    assert (e["kind"], e["lots"], e["clips"], e["big"], e["width"], e["td"]) == ("vertical", 700, 2, 400, 100, 1)
    back = RE.from_row(RE.to_row(e, t))
    assert back["key"] == RE.event_key(e) and back["otm"] == e["otm"] and back["legs"][0][2] == 7325
    assert len(RE.to_row(e, t)["pkg_key"]) <= 96


def test_a_daily_seller_is_found_and_noise_is_not():
    days = sessions(date(2026, 11, 16), 25)
    r = random.Random(3)
    seller = [ev(d, [6610 + r.choice([0, 5, 10, 20]), 6710 + 0], lots=r.randint(900, 2200)) for d in days]
    seller = [ev(e["date"], [e["legs"][0][2], e["legs"][0][2] + 100], lots=e["lots"]) for e in seller]
    crowd = noise(days)
    check = RP.bars(crowd + seller)
    pat = RP.assign(crowd + seller, {}, {f: x["need"] for f, x in check.items()})
    best = max(pat.values(), key=lambda x: len({e["date"] for e in x}))
    assert len({e["date"] for e in best} & set(days)) == 25 and best[0]["width"] == 100
    alone = RP.bars(crowd)
    assert alone["spread"]["real"] <= 1 or alone["spread"]["chance"] <= RP.MAX_FALSE * alone["spread"]["real"]


def test_the_slug_stays_and_new_days_join():
    days = sessions(date(2026, 11, 16), 25)
    seller, crowd = [ev(d, [6620, 6720]) for d in days], noise(days)
    old = [e for e in crowd + seller if e["date"] < days[-1]]
    pat = RP.assign(old, {}, {"spread": 1.5, "single": None})
    slug = max(pat, key=lambda s: len(pat[s]))
    known = {s: {(e["date"], e["key"]) for e in x} for s, x in pat.items()}
    again = RP.assign(crowd + seller, known, {"spread": None, "single": None})
    assert set(again) == set(pat) and days[-1] in {e["date"] for e in again[slug]}


def test_a_very_big_day_still_belongs_to_the_spread_trader():
    days = sessions(date(2026, 11, 16), 25)
    x = [ev(d, [6620, 6720], lots=1000) for d in days[:-1]] + [ev(days[-1], [6620, 6720], lots=6146)]
    pat = RP.assign(x + noise(days), {}, {"spread": 1.5, "single": None})
    assert any(e["lots"] == 6146 for v in pat.values() for e in v)


def test_roll_chain_like_12_18():
    first = ev(A, [7325, 7425], "C", lots=6146, at="9:31", spot=7100)
    r1 = {**ev(B, [7325, 7340], "C", td=0, lots=5387, at="11:03", spot=7290)}
    r2 = {**ev(B, [7340, 7360], "C", td=0, lots=6208, at="11:32", spot=7300)}
    other = ev(B, [7305, 7310], "C", td=0, lots=6000, at="11:10", spot=7290)
    got = RP.rolls({"habit-x": [first]}, [first, r2, other, r1])
    assert [(g["from"], g["to"]) for g in got] == [(7325.0, 7340.0), (7340.0, 7360.0)]


def test_pairs_need_the_same_minutes_not_the_same_hour():
    days = sessions(date(2026, 11, 16), 12)
    r = random.Random(5)
    a, b, c = [], [], []
    for d in days:
        m = r.randint(0, 59)
        a.append(ev(d, [6300], td=5, at=f"14:{m:02d}"))
        b.append(ev(d, [4800], td=20, at=f"14:{min(m + 1, 59):02d}"))
        c.append(ev(d, [6500], td=9, at=f"14:{r.randint(0, 59):02d}"))
    got = {(p["a"], p["b"]) for p in RP.pairs({"a": a, "b": b, "c": c})}
    assert ("a", "b") in got and ("a", "c") not in got


def test_cadence_and_slow_habits():
    days = sessions(date(2026, 1, 5), 130)
    assert RP.cadence(days, days) == "daily"
    assert RP.cadence(days[::5], days) == "weekly"
    assert RP.cadence(days[::21], days) == "monthly"
    assert RP.cadence(days[::62], days) == "quarterly"
    assert RP.cadence([days[0], days[3], days[40], days[42]], days) == "on and off"
    collar = [ev(d, [5600, 6650], td=60, lots=20000) for d in days[::21]]
    found = RP.slow(collar + noise(days, 3), days)
    assert any(len(x) == len(collar) and x[0]["width"] == 1050 for x in found)


def fake_result(kinds: list[dict]) -> dict:
    days = sessions(date(2026, 11, 16), 25)
    pat = {"habit-a": [ev(d, [6620, 6720]) for d in days], "habit-b": [ev(d, [7200, 7300], "C") for d in days[::2]]}
    return {"sessions": days, "patterns": pat, "new": [], "pairs": [], "rolls": [], "alerts": kinds, "names": {},
            "check": {"spread": {"chance": 1.2}, "single": {"chance": 0.3}}}


def test_card_and_message_are_plain():
    res = fake_result([{"kind": "size", "slug": "habit-b", "lots": 9000, "usual": 1500}])
    page, msg = C.card_html(res).replace("&#8209;", "-"), C.message(res)
    assert "Next-day put spread 100 wide, 4% below" in page and "much bigger" in page.lower()
    assert "Next-day call spread, 100 wide, about 3% above, 9,000 lots against 1,500" in msg
    res["names"] = {"habit-b": "Mr <Roll>"}
    assert "Mr &lt;Roll&gt;" in C.card_html(res)
    assert len(C.describe("habit-a", res)) <= 400


@pytest.mark.parametrize("cp,want", [("C", "buy futures"), ("P", "sell futures")])
def test_roll_takeaway_side(cp: str, want: str):
    a = {"kind": "roll", "slug": "habit-b", "cp": cp, "from": 7325.0, "to": 7340.0, "lots": 5387, "expiry": B,
         "opened": A, "opened_lots": 6146, "at": datetime(2026, 12, 18, 11, 3)}
    assert want in C.card_html(fake_result([a]))
