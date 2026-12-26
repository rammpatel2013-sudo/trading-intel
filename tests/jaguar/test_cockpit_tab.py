"""12/24: every trade type and the stocks he posted reach the cockpit's Jaguar tab, straight from Gmail."""

from __future__ import annotations

import json
import time
from datetime import date
from types import SimpleNamespace

from trading_intel.jaguar import grade as g
from trading_intel.jaguar import source, tab, trade_store
from trading_intel.jaguar.trade_parse import live_date
from trading_intel.scheduler.jobs import jaguar_tab

ASOF = date(2026, 12, 24)
CREDIT = [
    {"cp": "P", "strike": 190.0, "expiry": "2027-01-15", "qty": 1},
    {"cp": "P", "strike": 200.0, "expiry": "2027-01-15", "qty": -1},
]


def _row(**kw):
    base = {
        "trade_date": "2026-12-21", "symbol": "TTWX", "structure": "PUT CREDIT SPREAD 190/200 2027-01-15", "kind": "put_credit",
        "status": "open", "entry_price": 2.0, "entry_price_source": "stated", "option_now": 1.2, "option_pl_pct": 40.0, "grade": "ahead",
    }  # fmt: skip
    return {**base, **kw}


def test_credit_trades_are_graded_the_right_way_round():
    kw = {"status": "open", "entry": 2.0, "exit_": None, "expiry": date(2027, 1, 15), "asof": ASOF, "credit": True}
    assert g.grade(now=1.2, **kw) == ("ahead", 40.0)
    assert g.grade(now=3.0, **kw) == ("behind", -50.0)
    assert g.grade(now=0.0, **{**kw, "asof": date(2027, 1, 20)}) == ("right", 100.0)
    assert g.grade(now=None, **{**kw, "status": "closed", "exit_": 0.5}) == ("right", 75.0)


def test_price_now_for_credit_diagonal_and_stock(monkeypatch):
    px = {190.0: 0.5, 200.0: 1.7, 150.0: 35.0}
    monkeypatch.setattr(tab, "_leg_price", lambda s, sym, leg, d, spot: (px[leg["strike"]], "day_close"))
    monkeypatch.setattr(tab, "_bars", lambda s, sym, d, n=30: [(d, 186.0, 186.0)])
    now, src = tab._option_now(None, SimpleNamespace(symbol="T", kind="put_credit", legs=CREDIT), ASOF, 207.0)
    assert round(now, 2) == 1.2 and src == "day_close"  # what it costs to buy back
    diag = [
        {"cp": "C", "strike": 150.0, "expiry": "2027-06-18", "qty": 1},
        {"cp": "C", "strike": 180.0, "expiry": "2027-02-19", "qty": -1},
    ]
    late = tab._option_now(None, SimpleNamespace(symbol="L", kind="call_diag", legs=diag), date(2027, 3, 1), 190.0)
    assert late == (29.0, "day_close")  # the short leg ended 6 in the money on its own expiry day
    assert tab._option_now(None, SimpleNamespace(symbol="S", kind="stock", legs=[]), ASOF, 240.0) == (240.0, "day_close")


def test_plain_sentences():
    assert g.sentence(_row()).startswith("12-21: sold TTWX put credit spread 190/200 2027-01-15 for a $2.00 credit. Open and ahead")
    stock = _row(structure="COMMON STOCK", kind="stock", status="closed", entry_price=241.0, exit_price=236.5, option_pl_pct=-1.9, grade="wrong")
    assert "bought TTWX stock at $241.00. Finished wrong: sold at $236.50, -2%." in g.sentence(stock)
    unseen = _row(structure="COMMON STOCK", kind="stock", status="closed", entry_price=None, entry_price_source="na", exit_price=11.55, grade="no price")
    assert "closed TTWX common stock at $11.55" in g.sentence(unseen) and "not graded" in g.sentence(unseen)


def test_a_typo_in_a_stock_price_is_flagged_not_hidden(monkeypatch):
    monkeypatch.setattr(trade_store, "_stock_close", lambda *a: 239.0)
    px, src, note = trade_store._checked_stock_price(None, "SNX", ASOF, 136.5)
    assert (px, src) == (239.0, "day_close") and "$136.50" in note
    assert trade_store._checked_stock_price(None, "SNX", ASOF, 236.5) == (236.5, "stated", None)


def test_live_date_from_the_title():
    assert live_date("JaguarLive, December 22", date(2026, 12, 23)) == date(2026, 12, 22)
    assert live_date("JaguarLive - December 31", date(2027, 1, 1)) == date(2026, 12, 31)
    assert live_date("JaguarLive", ASOF) == ASOF


def test_posts_reach_the_page_and_survive_a_gmail_outage(monkeypatch, tmp_path):
    body = "Good Morning Jags!\n3 hours ago\n\nAcme Buyers Return\n\nAcme (ACME) again. I like buying the March 100 calls for $4.00.\nImg\n"
    mail = {"subject": "JaguarLive", "body": body, "ts": int(time.time() * 1000), "kind": "jaguarlive"}
    monkeypatch.setattr(tab, "_bars", lambda s, sym, d, n=30: [(d, 110.0 if n > 1 else 100.0, 0.0)])
    monkeypatch.setattr(jaguar_tab, "log_mails", lambda s, m: {"mails": len(m)})
    monkeypatch.setattr(jaguar_tab, "build", lambda s, d, m: {
        "asof": "x", "trades": [], "summary": {"all": {}}, **({"posts": tab.posts(s, m, ASOF, {})} if m else {})})  # fmt: skip
    monkeypatch.setattr(source, "fetch_all", lambda s, days: [mail])
    jaguar_tab.run(None, tmp_path, settings=object())
    (post,) = json.loads((tmp_path / "jaguar.json").read_text(encoding="utf-8"))["posts"]
    assert (post["symbol"], post["stock_then"], post["stock_now"]) == ("ACME", 100.0, 110.0)
    assert post["since_pct"] > 9.9 and "March 100 calls" in post["trade"]

    def down(s, days):
        raise OSError("gmail")

    monkeypatch.setattr(source, "fetch_all", down)
    assert jaguar_tab.run(None, tmp_path, settings=object())["posts"] == 1


def test_closed_and_expired_trades_leave_the_open_list(monkeypatch):
    def trade(sym, kind, legs, status="open", exit_date=None):
        return SimpleNamespace(
            trade_date=date(2026, 12, 2), symbol=sym, structure="CALL 270 X", kind=kind, source_kind="mpt", legs=legs, contracts=None,
            status=status, entry_price=2.0, entry_price_source="stated", exit_date=exit_date, exit_price=3.0 if exit_date else None,
            entry_stock_price=None, entry_stock_source="na", stated_level=None, thesis=None,
        )  # fmt: skip

    def leg(day, qty=1):
        return {"cp": "C", "strike": 270.0, "expiry": day, "qty": qty}

    rows = [
        trade("OPEN", "call", [leg("2027-01-15")]),
        trade("LAST", "call", [leg("2026-12-24")]),  # expires today: still running
        trade("GONE", "call", [leg("2026-12-23")]),
        trade("DIAG", "call_diag", [leg("2027-06-18"), leg("2026-12-18", -1)]),  # only the short leg is gone
        trade("SOLD", "call", [leg("2027-01-15")], "closed", date(2026, 12, 22)),
        trade("STKX", "stock", []),
    ]

    class _S:
        def query(self, *_):
            return self

        order_by = query

        def all(self):
            return rows

    monkeypatch.setattr(tab, "_bars", lambda s, sym, d, n=30: [(d, 280.0, 280.0)])
    monkeypatch.setattr(tab, "_leg_price", lambda *a: (4.0, "day_close"))
    built = tab.build(_S(), ASOF)
    out = {t["symbol"]: t for t in built["trades"]}
    assert {k for k, t in out.items() if t["active"]} == {"OPEN", "LAST", "DIAG", "STKX"}
    assert (out["GONE"]["ended"], out["GONE"]["ended_how"], out["GONE"]["grade"]) == ("2026-12-23", "expired", "right")
    assert (out["SOLD"]["ended"], out["SOLD"]["ended_how"]) == ("2026-12-22", "closed")
    assert "at expiry" in out["GONE"]["sentence"] and built["summary"]["all"]["open"] == 4
