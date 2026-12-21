"""scripts/discord_bot.py (2026-12-20): which messages the stock-card bot answers and what it says."""

from __future__ import annotations

from trading_intel.scheduler.jobs._script_report import load_script


def _m():
    return load_script("discord_bot")


def test_parse_request_home_channel_and_explicit_asks():
    m = _m()
    assert m.parse_request("NOW", "stocks") == ("NOW", False)
    assert m.parse_request("BRK.B", "Stocks") == ("BRK.B", False)
    assert m.parse_request("now", "stocks") == (
        None,
        False,
    )  # lower case plain word: not a ticker ask
    assert m.parse_request("NOW", "signal") == (
        None,
        False,
    )  # plain tickers only in the home channel
    assert m.parse_request("$now", "signal") == ("NOW", True)
    assert m.parse_request("!s mu", "general") == ("MU", True)
    assert m.parse_request("stock NVDA", "general") == ("NVDA", True)
    assert m.parse_request("what about NOW today", "stocks") == (None, False)
    assert m.ids("123, 456 x") == {123, 456}


def test_card_text_and_missing_parts():
    m = _m()
    d = {
        "s": "NOW",
        "close": 79.49,
        "next": "2026-12-21",
        "bars_src": "fmp",
        "heat": {"k": [1]},
        "levels": {"flip": 85.21},
        "prem": [["10:00", 1, -1]],
        "plan": {"say": "Under the gamma flip 85.21: dealers add to moves."},
        "totals": {"call_buy": 3.776, "call_sell": 1.377, "put_buy": 1.342, "put_sell": 6.445},
    }
    t = m.card_text(d)
    assert t.startswith("**NOW** 79.49 · plan for 12/21: Under the gamma flip 85.21")
    assert "calls bought $3.8M / sold $1.4M" in t and "Not in our data" not in t
    thin = {**d, "heat": None, "levels": {}, "prem": [], "bars_src": "tape", "totals": {}}
    miss = m.missing_parts(thin)
    assert (
        len(miss) == 4
        and "Not in our data:" in m.card_text(thin)
        and "Today:" not in m.card_text(thin)
    )


def test_fresh_needs_the_newest_session():
    m = _m()
    assert m.fresh({"day": "2026-12-18"}, "2026-12-18")
    assert not m.fresh({"day": "2026-12-17"}, "2026-12-18")
    assert not m.fresh(None, "2026-12-18") and not m.fresh({"day": "2026-12-18"}, None)


def test_unknown_ticker_reply_has_no_picture(monkeypatch, tmp_path):
    m = _m()
    monkeypatch.setattr(m, "DATA", tmp_path)
    assert m.make_card("ZZZZ") == {"text": "ZZZZ: no options data in our files.", "pngs": []}
