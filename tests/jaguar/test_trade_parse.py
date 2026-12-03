from datetime import date

from trading_intel.jaguar.trade_parse import parse_live, parse_mpt, third_friday, title_date

MPT = (
    "MPT, Research and Flows – December 1 https://www.jaguaranalytics.com/options/mpt-research-and-flows-december-1/\n\n"
    "Master Performance Tracker - Please download Excel file HERE . The following changes were made in portfolio today:\n"
    "* Bought to open TVTX March 55 calls for $7.30 debit\n"
    "* Sold to close AVGO Feb 360/380 call spread for $9.10 credit\n"
)
LIVE = (
    "For those just waking up: moments ago I bought Amazon (AMZN) December 4th expiration — this coming Friday — "
    "$270 strike call options for a $1.65 debit. Twenty contracts, which works out to roughly a $3,300 position."
)


def test_third_friday():
    assert third_friday(2027, 3) == date(2027, 3, 19)
    assert third_friday(2026, 12) == date(2026, 12, 18)


def test_title_date_uses_title_not_email_date():
    assert title_date(MPT, date(2026, 12, 2)) == date(2026, 12, 1)


def test_mpt_open_and_close():
    t = parse_mpt(MPT, date(2026, 12, 2))
    assert len(t) == 2
    a, b = t
    assert (a["symbol"], a["structure"], a["entry_price"], a["action"], a["source_kind"]) == (
        "TVTX", "CALL 55 2027-03-19", 7.30, "open", "mpt")  # fmt: skip
    assert a["trade_date"] == "2026-12-01"
    assert (b["structure"], b["kind"], b["action"]) == ("CALL SPREAD 360/380 2027-02-19", "call_spread", "close")


def test_live_trade():
    (t,) = parse_live(LIVE, date(2026, 12, 2))
    assert (t["symbol"], t["structure"], t["entry_price"], t["contracts"], t["source_kind"]) == (
        "AMZN", "CALL 270 2026-12-04", 1.65, 20, "live")  # fmt: skip


def test_no_trade_lines_no_rows():
    assert parse_mpt("MPT, Research and Flows – December 2 No changes were made in portfolio today.", date(2026, 12, 3)) == []
    assert parse_live("Amazon (AMZN) is on the move; Rosenblatt reiterated Buy with a $360 target.", date(2026, 12, 2)) == []
