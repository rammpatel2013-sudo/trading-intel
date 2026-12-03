from datetime import date

from trading_intel.jaguar.grade import expiry_value, grade, level_status, pct, sentence, summary

ASOF = date(2026, 12, 3)


def test_pct():
    assert abs(pct(110, 100) - 10.0) < 1e-9 and pct(None, 1) is None and pct(1, 0) is None


def test_open_ahead_behind_and_no_price():
    assert grade(status="open", entry=1.65, now=2.0, exit_=None, expiry=date(2026, 12, 18), asof=ASOF)[0] == "ahead"
    g, p = grade(status="open", entry=1.65, now=0.9, exit_=None, expiry=date(2026, 12, 18), asof=ASOF)
    assert g == "behind" and abs(p - (0.9 / 1.65 - 1) * 100) < 1e-9
    assert grade(status="open", entry=None, now=1, exit_=None, expiry=None, asof=ASOF)[0] == "no price"
    assert grade(status="open", entry=1, now=None, exit_=None, expiry=date(2026, 12, 18), asof=ASOF)[0] == "no price"


def test_closed_and_expired():
    assert grade(status="closed", entry=7.3, now=None, exit_=9.1, expiry=None, asof=ASOF)[0] == "right"
    assert grade(status="open", entry=1.65, now=0.0, exit_=None, expiry=date(2026, 12, 2), asof=ASOF)[0] == "wrong"


def test_expiry_value():
    call = [{"cp": "C", "strike": 270, "qty": 1}]
    assert expiry_value(call, 275) == 5 and expiry_value(call, 260) == 0
    spread = [{"cp": "C", "strike": 270, "qty": 1}, {"cp": "C", "strike": 280, "qty": -1}]
    assert expiry_value(spread, 300) == 10 and expiry_value([{"cp": "S", "strike": None, "qty": 100}], 5) is None


def test_level_status():
    assert level_status(275, 276, 270) == "reached" and level_status(275, 270, 262) == "not yet" and level_status(None, 1, 1) is None


def test_sentence_and_summary():
    t = {"trade_date": "2026-12-02", "symbol": "AMZN", "structure": "CALL 270 2026-12-04", "kind": "call", "entry_price": 1.65,
         "entry_price_source": "stated", "grade": "behind", "option_pl_pct": -45.0, "option_now": 0.9, "stock_since_entry_pct": 0.0,
         "level_status": "not yet", "stated_level": 275, "status": "open", "source_kind": "live"}  # fmt: skip
    s = sentence(t)
    assert "bought AMZN 270 2026-12-04 call at $1.65" in s and "Open and behind: now $0.90, -45%" in s and "not reached his 275" in s
    sm = summary([t, {**t, "grade": "right", "source_kind": "mpt"}])
    assert sm["all"]["trades"] == 2 and sm["mpt"]["right"] == 1 and sm["mpt"]["hit_rate"] == 1.0 and sm["live"]["hit_rate"] is None
