"""12/24 fix: titled room posts, official trades and the "could not read" line. Invented text in his shapes."""

from __future__ import annotations

import base64
from datetime import date

from trading_intel.jaguar import brief, extract, parse, source
from trading_intel.jaguar.trade_parse import parse_mpt
from trading_intel.jaguar.trades import clean_trade
from trading_intel.scheduler.jobs.jaguar_brief import _summary

LIVE = """https://us10.campaign-archive.com/?e=1&id=2

JaguarAnalytics
JaguarLive, December 23 (https://www.jaguaranalytics.com/x/) https://www.jaguaranalytics.com/x/

Good Morning Jags!
10 hours ago

First Read - December 23 (https://www.jaguaranalytics.com/wp-content/uploads/2026/12/FR.pdf)

S&P futures are flat and the Nasdaq is lower. Google signed a deal with a newspaper.
Img
5 hours ago

Acme's Buyers Are Back for a Third Time

With Acme Storage (ACME) near $86, two prints stand out. Buyers took 10,000 of the February 92.5 calls, paying up to $9.60, about $9.6 million in a single bullish bet. Call it about $14 million of upside premium today. The company books $3 billion of revenue.

Official trade alert, adding to the MPT: buy the Acme April 90 / 120 / 140 call butterfly for a $5.25 debit or less.
Img Img
4 hours ago

Zebra Slips, But Dealers Shrug

Zebra (ZBRA) fell on Dec. 3 after the print. Support is $210.
Img
3 hours ago

Nasdaq Rests While Breadth Broadens

The Nasdaq gave back 85 points, breadth improved and the 10-year yield rose. Industrials (XLI) are up.
Img
2 hours ago

Another Look at Acme Storage

Acme Storage (ACME) again. I like buying the March 100 calls for $4.00.
Img

Have a Great Night Jags!
Read more (https://www.jaguaranalytics.com/x/)

** Fahad Khalid | someone@jaguaranalytics.com (mailto:someone@jaguaranalytics.com)
"""
MPT = (
    "MPT, Research and Flows – December 23\n\nThe following changes were made in portfolio today:\n"
    "* Bought to open ACME April 90-120-140 skip strike call butterfly spread for $5.25 debit\n"
    "* Bought to open DEFX April 240-270-290 skip strike call butterfly spread for $9.00 debit\n"
    "* Sold to close OLDC January 10 calls for $1.05 per contract\n"
    "\n** Fahad Khalid | x@y.com\n"
)
FIRST = (
    "JaguarAnalytics\nFirst Read - December 24th, 2026 (https://www.jaguaranalytics.com/y/)\n\n"
    "S&P futures are higher by 0.24%.\n\nHighlights from today's First Read:\n* A truce was extended.\n"
    "\n** Fahad Khalid | x@y.com (mailto:x@y.com)\n"
)
TS = 1_798_063_685_000  # Wed 2026-12-23, Eastern


class _DownLLM:
    def complete(self, prompt, *, model=None, max_tokens=2048):
        raise ConnectionError("reserved for the Doc read")


class _Settings:
    LLM_DAILY_MODEL = "x"


def _build(live=LIVE, **more):
    core = {"jaguarlive": {"subject": "JaguarLive, December 23", "body": live, "ts": TS}} if live else {}
    core.update({k: {"subject": k, "body": v, "ts": TS} for k, v in more.items()})
    return brief.build_jaguar_brief(object(), settings=_Settings(), llm=_DownLLM(), cvforge=None, core=core)


def test_titled_posts_give_the_stock_the_trade_and_the_size():
    cos = {c.ticker: c for c in parse.parse_callouts(LIVE)}
    assert list(cos) == ["ACME", "ZBRA"]  # XLI is only mentioned in passing
    acme = cos["ACME"]
    assert acme.name == "Acme Storage" and acme.premium == "$14 million"
    assert "10,000 of the February 92.5 calls" in acme.contracts[0]
    assert "April 90 / 120 / 140 call butterfly" in acme.idea and "March 100 calls" in acme.idea  # both posts kept
    assert cos["ZBRA"].premium is None and cos["ZBRA"].idea == ""


def test_brief_leads_with_the_official_trade_and_keeps_every_post():
    html, b = _build(mpt=MPT, first_read=FIRST)
    by = {t["ticker"]: t for t in b["trades"]}
    assert set(by) == {"ACME", "DEFX", "ZBRA"}  # DEFX is official but had no room post
    assert [t["tag"] for t in b["trades"]] == ["official trade", "official trade", ""]
    assert by["ACME"]["his_trade"].startswith("Bought to open ACME April 90-120-140")
    assert by["ACME"]["structure"] is None  # his own trade, not a second one from us
    assert b["unnamed"] == ["Nasdaq Rests While Breadth Broadens"]
    assert ("Official trade", "Sold to close OLDC January 10 calls for $1.05 per contract") in b["changed"]
    assert "JaguarLive Wed Dec 23" in html and "laptop AI was not available" in html
    assert "3 stocks in his posts" in html and "his trade: Bought to open ACME" in _summary(b)


def test_no_links_signature_or_repeats():
    html, b = _build(mpt=MPT, first_read=FIRST)
    assert "Fahad Khalid" not in html and "campaign-archive" not in html and "wp-content" not in html
    assert b["macro_facts"] == "A truce was extended." and b["macro_read"] == "S&P futures are higher by 0.24%."
    th = b["thinking"]
    assert th["big_picture"].startswith("Nasdaq Rests While Breadth Broadens") and th["tactical"] == ""


def test_unreadable_posts_are_said_out_loud():
    live = "Good Morning Jags!\n3 hours ago\n\nBuyers Are Back Again\n\nSomebody took 5,000 calls today.\nImg\n2 hours ago\n"
    html, b = _build(live)
    assert b["trades"] == [] and b["status"].startswith("Could not read a stock name in his 1 posts")
    assert "Could not read a stock name" in html and "Buyers Are Back Again" in html
    assert "Could not read" in _summary(b) and "Nothing today" not in html
    assert _build("")[1]["status"].startswith("No JaguarLive email found")


def test_our_structure_only_from_a_plain_month_strike():
    def st(text):
        return brief._structure_for(parse.Callout("ACME", "Acme", text))

    assert "Feb 92.5/110 call spread" in st("Buyers took 10,000 of the February 92.5 calls.")["label"]
    assert st("They bought the January 2028 270-strike calls.") is None  # we price by month only: wrong year
    assert st("They bought the 250 calls.") is None


def test_sentences_do_not_break_on_dates_and_prices():
    text = "It rose on Dec. 3 at 6 a.m. Eastern. He paid $5.25 for U.S. exposure. Bottom line: watch $210."
    assert len(extract.split_sentences(text)) == 3
    assert extract.key_sentences(text, 2).endswith("Bottom line: watch $210.")


def test_mpt_butterfly_and_other_real_shapes():
    text = MPT + (
        "* Bought to open IBMX June (2027) leap 350 strike calls for $13.00 debit\n"
        "* Bought SGIX February 65/52.5 put spread for $5.00 debit (50% of normal size)\n"
        "* Sold to open TTWX January 190/200 bull put spread for $2.00 credit\n"
        "* Bought to open LSCX June 150 / February 180 diagonal call spread for $25 debit\n"
        "* Sold full position in SNX common stock for $236.50 per share\n"
    )
    got = {t["symbol"]: t for t in parse_mpt(text, date(2026, 12, 23))}
    assert set(got) == {"ACME", "DEFX", "OLDC", "IBMX", "SGIX", "TTWX", "LSCX", "SNX"}
    assert (got["OLDC"]["action"], got["OLDC"]["entry_price"]) == ("close", 1.05)
    ttw = got["TTWX"]
    assert (ttw["structure"], ttw["kind"]) == ("PUT CREDIT SPREAD 190/200 2027-01-15", "put_credit")
    assert {leg["strike"]: leg["qty"] for leg in ttw["legs"]} == {190.0: 1, 200.0: -1}
    lsc = got["LSCX"]
    assert [(leg["expiry"], leg["qty"]) for leg in lsc["legs"]] == [("2027-06-18", 1), ("2027-02-19", -1)]
    assert (got["SNX"]["structure"], got["SNX"]["action"]) == ("COMMON STOCK", "close")
    for t in got.values():
        clean_trade({k: v for k, v in t.items() if k != "action"})
    back = parse_mpt(MPT.split("*")[0] + "* Bought to close TTWX January 190/200 bull put spread for $0.40 debit\n", date(2026, 12, 23))
    assert (back[0]["structure"], back[0]["action"]) == (ttw["structure"], "close")  # finds the trade it closes
    fly = got["ACME"]
    assert (fly["structure"], fly["kind"]) == ("CALL BUTTERFLY 90/120/140 2027-04-16", "call_fly")
    assert [leg["qty"] for leg in fly["legs"]] == [1, -2, 1]
    clean_trade({k: v for k, v in fly.items() if k != "action"})
    assert got["IBMX"]["structure"] == "CALL 350 2027-06-18"
    assert got["SGIX"]["structure"] == "PUT SPREAD 65/52.5 2027-02-19"


def test_fetch_keeps_same_day_alerts_once(monkeypatch):
    hour = 3_600_000
    mails = {
        "a": ("Trade Alert - One", TS), "b": ("Trade Alert - One", TS + 1), "c": ("Trade Alert - Two", TS - hour),
        "d": ("Trade Alert - Old", TS - 30 * hour), "e": ("MPT, Research and Flows – December 23", TS),
    }  # fmt: skip

    class _Req:
        def __init__(self, out):
            self.out = out

        def execute(self):
            return self.out

    class _Svc:
        def users(self):
            return self

        messages = users

        def list(self, **_):
            return _Req({"messages": [{"id": i} for i in mails]})

        def get(self, *, id, **_):  # noqa: A002
            subject, ts = mails[id]
            data = base64.urlsafe_b64encode(subject.encode()).decode()
            head = [{"name": "Subject", "value": subject}]
            return _Req({"internalDate": str(ts), "payload": {"mimeType": "text/plain", "headers": head, "body": {"data": data}}})

    monkeypatch.setattr(source, "_service", lambda _s: _Svc())
    core = source.fetch_core(object())
    assert set(core) == {"trade_alert", "mpt"}
    assert core["trade_alert"]["subject"].endswith("One")
    assert [a["subject"] for a in core["trade_alert"]["also"]] == ["Trade Alert - Two"]
