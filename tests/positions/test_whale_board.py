"""2026-12-10 Whales tab: side votes, confidence, cadence, financing filter, position value (whale_board.py)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from trading_intel.positions import whale_board as W


def test_dear_leg_and_package_vote():
    assert W.dear_cheap("P", 6900, 7300) == (7300, 6900)
    assert W.dear_cheap("C", 8000, 7000) == (7000, 8000)
    assert W.package_vote(+1200, -1200, False) == 1        # dear bought, cheap sold = spread bought
    assert W.package_vote(-800, +662, False) == -1
    assert W.package_vote(-1200, -1200, False) == 0        # both legs "sell" (12/01 blocks): no reading
    assert W.package_vote(-5, None, True) == -1


def test_leg_nets_quote_vs_tape():
    q, t = W.leg_nets([{"quote_loc": "in_hi", "side": "sell", "size": 300},
                       {"quote_loc": "outside", "side": "sell", "size": 1200}])
    assert q == 300 and t == -1500


def test_confidence_labels():
    assert W.confidence({"quote": 1, "convex": 1, "tape": 1})["label"] == "High"
    assert W.confidence({"quote": -1, "tape": -1, "book": -1})["label"] == "Medium"
    assert W.confidence({"quote": 1, "convex": -1})["label"] == "Disputed"
    assert W.confidence({"quote": 0, "tape": 0})["label"] == "Unknown"
    c = W.confidence({"quote": -1, "manual": 1})
    assert (c["label"], c["side"]) == ("Manual", 1)


def _sessions(n: int, start=date(2026, 8, 3)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_cadence_labels():
    s = _sessions(120)
    assert W.cadence(s[-30:], s)["label"] == "daily"
    assert W.cadence(s[::5], s)["label"] == "weekly"
    assert W.cadence(s[::21], s)["label"] == "monthly"
    assert W.cadence(s[::50], s)["label"] == "quarterly"
    assert W.cadence([s[3]], s)["label"] == "one-off"
    b = W.cadence(s[40:45], s)
    assert b["label"] == "one-off" and b["burst"] and not b["active"]
    wk = W.cadence([d for d in s if d.weekday() == 0], s)
    assert wk["label"] == "weekly" and wk["weekday"] == "Mon"


def test_financing_and_boxes():
    assert W.financing("P", 8.0, 8000, None)                 # deep ITM put line
    assert not W.financing("P", -1.4, 7300, 6900)             # the IB Whale spread
    assert W.financing("C", -5.4, 7000, 8000)                 # 12/03 1,000-wide box half
    d, e = date(2026, 12, 3), date(2027, 3, 19)
    rows = [{"date": d, "expiry": e, "cp": "P", "dear": 8000.0, "cheap": 7000.0, "lots": 4500},
            {"date": d, "expiry": e, "cp": "C", "dear": 7000.0, "cheap": 8000.0, "lots": 4500},
            {"date": d, "expiry": e, "cp": "P", "dear": 7300.0, "cheap": 6900.0, "lots": 3145}]
    assert W.box_keys(rows) == {(d, e, "P", 8000.0, 7000.0), (d, e, "C", 7000.0, 8000.0)}


def test_whale_card_value_and_pnl():
    lines = [{"date": "2026-12-01", "cp": "P", "expiry": date(2027, 2, 19), "dear": 7300.0, "cheap": 6900.0,
              "lots": 7000.0, "side": 1, "cost_pts": 80.0}]
    c = W.whale_card(lines, 7046.6, date(2026, 12, 10), {7300.0: 0.19, 6900.0: 0.22}, {7300.0: 14512})
    assert c["position"] == 7000 and c["avg_cost"] == 80.0
    assert 130 < c["value_now"] < 190
    assert c["pnl_usd"] == round((c["value_now"] - 80.0) * 7000 * 100, -2) or abs(c["pnl_usd"] - (c["value_now"] - 80) * 700000) < 1e4
    assert c["max_usd"] == 400 * 7000 * 100


def test_when_profile_after_bell():
    d = datetime(2026, 12, 1)
    p = W.when_profile([{"ts": d.replace(hour=16, minute=7), "size": 900}, {"ts": d.replace(hour=11), "size": 100}])
    assert p["label"] == "after bell" and p["share"]["after bell"] == 0.9
