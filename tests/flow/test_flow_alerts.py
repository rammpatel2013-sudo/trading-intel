"""Option-flow alerts (2026-12-20): sort -> alert -> confirm -> compile. trading_intel/flow/flow_alerts.py +
scripts/flow_alerts.py. Mithil 12/19-12/20, doc claude/flow-alert-build-plan-20261219.md."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from trading_intel.flow import flow_alerts as F
from trading_intel.flow import unusual_contracts as U
from trading_intel.memory.models import FlowAlert, TasPrint, TasUnusualContract

ROOT = Path(__file__).resolve().parents[2]
D = date(2026, 12, 21)               # a Monday after the 11/20 switch to Eastern tape times
PREV = date(2026, 12, 18)
EXP = date(2027, 1, 15)


@pytest.fixture
def engine():
    U.reset_state()
    U.set_od_client(None)
    eng = create_engine("sqlite://", future=True)
    for t in (TasPrint, FlowAlert, TasUnusualContract):
        t.__table__.create(eng)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE equity_bars (symbol TEXT, date DATE, close FLOAT, market_cap FLOAT)"))
        c.execute(text("CREATE TABLE earnings_events (symbol TEXT, date DATE, time TEXT)"))
        c.execute(text("CREATE TABLE greeks_chain (symbol TEXT, ts TIMESTAMP, source TEXT, root TEXT, expiry DATE, "
                       "strike FLOAT, cp TEXT, oi INTEGER)"))
        for sym, mc in (("NVDA", 4.0e12), ("MU", 1.5e11), ("SMOL", 1.0e9), ("IGV", None)):
            for d in (date(2026, 12, 11), PREV):
                c.execute(text("INSERT INTO equity_bars VALUES (:s, :d, 100.0, :m)"), {"s": sym, "d": d, "m": mc})
        c.execute(text("INSERT INTO earnings_events VALUES ('MU', '2026-12-30', 'AMC')"))
    yield eng
    U.reset_state()


_ID = [0]


def _p(t: str, root: str, k: float, cp: str, size: int, price: float, side: str = "buy", loc: str = "at_ask",
       exp: date = EXP, day: date = D, delta: float = 0.4, sl: bool = False, sess: str | None = "rth") -> dict:
    _ID[0] += 1
    ts = datetime.combine(day, datetime.strptime(t, "%H:%M:%S").time())
    return {"id": _ID[0], "captured_at": ts, "ts": ts, "trade_date": day, "symbol": f".{root}{_ID[0]}", "root": root,
            "expiry": exp, "strike": k, "cp": cp, "side": side, "price": price, "size": size,
            "notional": price * size * 100, "spot": 180.0, "delta": delta if cp == "C" else -delta,
            "quote_loc": loc, "spread_leg": sl, "session": sess, "source": "convex", "is_financing": False}


def _load(engine, prints):
    with engine.begin() as c:
        c.execute(TasPrint.__table__.insert(), prints)


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- pure sort
def test_tier_floors_follow_market_cap():
    assert F.tier(2e8) == ("micro", 1e5) and F.tier(1e9) == ("small", 2.5e5) and F.tier(5e9) == ("mid", 5e5)
    assert F.tier(1e11) == ("large", 1e6) and F.tier(4e12) == ("mega", 2e6) and F.tier(None) == ("mid", 5e5)


def test_print_kind_reads_the_other_legs():
    p = {"expiry": EXP, "strike": 200.0, "cp": "C"}
    assert F.print_kind(p, []) == "single"
    assert F.print_kind({**p, "spread_leg": True}, []) == "leg"
    assert F.print_kind(p, [(EXP, 210.0, "C", "sell", 500)]) == "vert"
    assert F.print_kind(p, [(EXP, 180.0, "P", "sell", 500)]) == "rr"
    assert F.print_kind(p, [(EXP, 180.0, "P", "sell", 500), (date(2027, 2, 19), 200.0, "C", "sell", 500)]) == "roll"


def test_big_prints_sort_on_the_tape(engine):
    _load(engine, [
        _p("10:00:00", "NVDA", 200, "C", 2500, 10.0),                         # $2.5M mega single, bought at ask
        _p("10:05:00", "NVDA", 210, "C", 1500, 10.0),                         # $1.5M mega: under the $2M floor
        _p("10:10:00", "MU", 300, "P", 2000, 6.0, side="sell", loc="at_bid"),  # $1.2M large, roll out below
        _p("10:10:00", "MU", 300, "P", 2000, 7.0, exp=date(2027, 2, 19)),
        _p("10:20:00", "SMOL", 20, "C", 1200, 2.5),                           # $300K small cap: over its $250K floor
        _p("10:30:00", "SPY", 600, "C", 9000, 5.0),                           # index fund: never
        _p("10:31:00", "XYZ", 50, "C", 9000, 5.0),                            # no bar: left out (as in the test)
        _p("10:32:00", "NVDA", 300, "C", 9000, 5.0, delta=0.02),              # lottery strike: left out
        _p("10:33:00", "NVDA", 200, "C", 9000, 5.0, sess="pre"),              # pre-market: left out
    ])
    with sessionmaker(engine)() as s:
        big = F.big_prints(s, D)
    got = sorted((b["root"], b["strike"], b["kind"]) for b in big)
    assert got == [("MU", 300.0, "roll"), ("MU", 300.0, "roll"), ("NVDA", 200.0, "single"), ("SMOL", 20.0, "single")]


def test_group_direction_sure_side_and_kind():
    ps = [dict(root="NVDA", expiry=EXP, strike=200.0, cp="C", ts=datetime(2026, 12, 21, 10, 0), size=1000,
               notional=1e6, side="buy", quote_loc="at_ask", kind="single", market_cap=4e12),
          dict(root="NVDA", expiry=EXP, strike=200.0, cp="C", ts=datetime(2026, 12, 21, 11, 0), size=400,
               notional=4e5, side="sell", quote_loc="mid", kind="vert", market_cap=4e12)]
    (a,) = F.group(ps).values()
    assert (a["kind"], a["direction"], a["sure_pct"], a["lots"], a["tier"]) == ("single", 1, 0.714, 1400, "mega")
    assert F.is_alert(a) and a["avg_price"] == pytest.approx(10.0)
    puts_sold = dict(ps[0], cp="P", side="sell", quote_loc="at_bid")
    (b,) = F.group([puts_sold]).values()
    assert b["direction"] == 1                          # selling puts leans bullish


def test_builds_need_three_clean_days():
    days = [date(2026, 12, d) for d in (14, 15, 16, 17, 18, 21)]

    def nd(sign: int, net: float = 1e6) -> dict:
        return {"sign": sign, "net": net * sign, "lots": 100, "oi_built": 50, "n": 1, "calls": 1, "puts": 0}
    by = {days[1]: {"MU": nd(1), "MIX": nd(1)}, days[2]: {"MU": nd(1), "MIX": nd(-1)}, days[3]: {"MIX": nd(1)},
          days[4]: {"MU": nd(1), "MIX": nd(1)}, days[5]: {"MU": nd(1)}}
    bl = {b["symbol"]: b for b in F.builds(days, by)}
    assert set(bl) == {"MU"} and bl["MU"]["status"] == "still" and bl["MU"]["strip"] == [1, 1, 0, 1, 1]
    assert bl["MU"]["days_on"] == 2 and bl["MU"]["net"] == 4_000_000 and bl["MU"]["oi_built"] == 200
    by[days[5]] = {"MU": nd(-1)}                         # the other side trades: broken
    assert {b["symbol"]: b["status"] for b in F.builds(days, by)} == {"MU": "broken"}
    by[days[5]] = {}
    assert {b["symbol"]: b["status"] for b in F.builds(days[:5], by)} == {"MU": "new"}
    assert F.strip_txt([1, 0, -1]) == "🟢⚪🔴"


def test_score_is_side_adjusted_vs_spy():
    days = [date(2026, 12, 1) + timedelta(days=i) for i in range(12)]
    px = {"SPY": {d: 100.0 for d in days}, "UP": {d: 100.0 + i for i, d in enumerate(days)}}
    rows = [dict(trade_date=days[0], symbol="UP", kind="single", sure_pct=1.0, direction=1, cp="C", premium_usd=1e6,
                 lots=10, oi_read="opened"),
            dict(trade_date=days[0], symbol="UP", kind="single", sure_pct=1.0, direction=-1, cp="P", premium_usd=1e6,
                 lots=10),
            dict(trade_date=days[0], symbol="UP", kind="roll", sure_pct=1.0, direction=1, cp="C", premium_usd=1e6,
                 lots=10)]
    L = F.score(rows, px, 5)["labels"]
    assert L["bullish alerts"]["mean"] == 5.0 and L["bearish alerts"]["mean"] == -5.0
    assert L["alerts + OI opened"]["n"] == 1 and L["rolls / spreads / legs"]["n"] == 1


# ---------------------------------------------------------------- open interest
class FakeOD:
    def __init__(self, oi: int, d: date):
        self.oi, self.d, self.calls = oi, d, 0

    def chain(self, symbol, expiration, strike_min=None, strike_max=None):
        self.calls += 1
        return [{"record": "contract", "iid": "1", "strike": f"{strike_min:.3f}", "right": "call", "root": symbol},
                {"record": "oi", "iid": "1", "open_interest": str(self.oi), "oi_date": self.d.isoformat()}]


def _row(s, **kw):
    v = dict(trade_date=D, root="NVDA", expiry=EXP, strike=200.0, cp="C", symbol="NVDA", kind="single", direction=1,
             sure_pct=1.0, tier="mega", lots=2500, premium_usd=2.5e6, buy_lots=2500, sell_lots=0, n_prints=1,
             avg_price=10.0, first_ts=datetime(2026, 12, 21, 10, 0), last_ts=datetime(2026, 12, 21, 10, 0))
    v.update(kw)
    s.add(FlowAlert(**v))
    s.commit()


def test_oi_date_is_the_session_the_oi_follows(engine):
    """optionsdata.ai oi_date D = OI after D's trades (12/20 check vs the chain bank): prev needs < D, next >= D."""
    with sessionmaker(engine)() as s:
        _row(s)
        assert F.fill_oi(s, D, which="prev", client=FakeOD(900, D)) == 0          # same-day row is AFTER: not prev
        assert F.fill_oi(s, D, which="prev", client=FakeOD(900, PREV)) == 1
        assert F.fill_oi(s, D, which="next", client=FakeOD(3200, PREV)) == 0      # still the old OI: wait
        assert F.fill_oi(s, D, which="next", client=FakeOD(3200, D)) == 1
        r = s.execute(select(FlowAlert)).scalar_one()
    assert (r.oi_prev, r.oi_next, r.oi_read, r.oi_source) == (900, 3200, "opened", "optionsdata")


def test_unusual_next_day_oi_takes_the_same_day_row(engine):
    """The same off-by-one fixed in unusual_contracts.fill_next_oi (was oi_date > day)."""
    with sessionmaker(engine)() as s:
        s.add(TasUnusualContract(trade_date=D, root="NVDA", expiry=EXP, strike=200.0, cp="C", symbol="NVDA",
                                 lots=1000, oi_prev=100))
        s.commit()
        assert U.fill_next_oi(s, D, client=FakeOD(1500, D)) == 1
        r = s.execute(select(TasUnusualContract)).scalar_one()
    assert (r.oi_next, r.oi_read) == (1500, "opened")


# ---------------------------------------------------------------- the three posts
@pytest.fixture
def runner(engine, tmp_path, monkeypatch):
    mod = _script("flow_alerts")
    monkeypatch.setattr(mod, "DIR", tmp_path / "unusual")
    monkeypatch.setattr(mod, "STATE", tmp_path / "unusual" / "flow_posts.json")
    sent: list[str] = []
    monkeypatch.setattr(mod, "_post", lambda t, dry, post="": sent.append(t) or True)
    monkeypatch.setattr(mod, "_now", lambda: datetime(2026, 12, 21, 10, 3))
    mod._MEM.clear()
    return mod, sessionmaker(engine), sent


def test_live_posts_single_sure_alerts_once(engine, runner):
    mod, sf, sent = runner
    _load(engine, [_p("10:00:00", "NVDA", 200, "C", 2500, 10.0),
                   _p("10:00:30", "MU", 300, "P", 2000, 6.0, side="sell", loc="at_bid"),
                   _p("10:00:30", "MU", 300, "P", 2000, 7.0, exp=date(2027, 2, 19)),            # a roll: not posted
                   _p("10:00:40", "MU", 310, "C", 2000, 6.0, loc="mid")])                       # unsure side: not
    assert mod.live_pass(sf, D, datetime(2026, 12, 21, 10, 3)) == 1
    assert len(sent) == 1 and "**NVDA Jan15'27 200C** 2,500 @ 10.00 · $2.5M · calls bought · mega" in sent[0]
    assert mod.live_pass(sf, D, datetime(2026, 12, 21, 10, 4)) == 0 and len(sent) == 1         # never twice
    with sf() as s:
        kinds = {(r.root, r.strike): (r.kind, r.posted_ts is not None) for r in s.execute(select(FlowAlert)).scalars()}
    assert kinds == {("NVDA", 200.0): ("single", True), ("MU", 300.0): ("roll", False), ("MU", 310.0): ("single", False)}
    obj = mod.write_day(sf, D)
    assert obj["alerts"] == 1 and obj["posted"] == 1 and [r["kind"] for r in obj["rows"]][0] == "single"


def test_live_caps_lines_and_skips_stale(engine, runner):
    mod, sf, sent = runner
    _load(engine, [_p(f"10:00:{5 * i:02d}", "NVDA", 200 + i, "C", 2500, 10.0) for i in range(8)]
          + [_p("09:31:00", "NVDA", 150, "C", 2500, 10.0)])
    assert mod.live_pass(sf, D, datetime(2026, 12, 21, 10, 3)) == mod.LIVE_MAX
    assert "+2 more on the cockpit Unusual tab" in sent[0] and "150C" not in sent[0]    # 09:31 is > 15 min old


def test_morning_card_once_per_session(engine, runner, monkeypatch):
    mod, sf, sent = runner
    with sf() as s:
        _row(s, trade_date=PREV, posted_ts=datetime(2026, 12, 18, 10, 1), oi_prev=900)
    monkeypatch.setattr(F, "fill_oi", lambda *a, **k: 0)
    with sf() as s:
        r = s.execute(select(FlowAlert)).scalar_one()
        r.oi_next, r.oi_read = 3200, "opened"
        s.commit()
    assert mod.morning(sf, D, datetime(2026, 12, 21, 9, 32))
    assert "did Fri 12/18's alerts open?" in sent[0] and "✓ NVDA Jan15'27 200C calls bought $2.5M" in sent[0]
    assert not mod.morning(sf, D, datetime(2026, 12, 21, 9, 33))                          # once a day
    assert not mod.morning(sf, date(2026, 12, 22), datetime(2026, 12, 22, 9, 32))         # no new session: no repeat
    assert len(sent) == 1


def test_morning_waits_for_occ_open_interest(engine, runner, monkeypatch):
    mod, sf, sent = runner
    with sf() as s:
        _row(s, trade_date=PREV, posted_ts=datetime(2026, 12, 18, 10, 1))
    monkeypatch.setattr(F, "fill_oi", lambda *a, **k: 0)
    assert not mod.morning(sf, D, datetime(2026, 12, 21, 9, 32)) and not sent
    assert mod.morning(sf, D, datetime(2026, 12, 21, 10, 31)) and "? no read 1" in sent[0]


def test_evening_building_card(engine, runner):
    mod, sf, sent = runner
    for i, d in enumerate((date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18))):
        _load(engine, [_p("11:00:00", "MU", 300 + i, "C", 4000, 6.0, day=d)])
    _load(engine, [_p("11:00:00", "NVDA", 200, "C", 2500, 10.0),
                   _p("11:00:00", "NVDA", 200, "C", 2500, 10.0, day=date(2026, 12, 14))])
    with sf() as s:
        for d in (date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)):
            F.build_day(s, d)
    obj = mod.evening(sf, D)
    assert [b["symbol"] for b in obj["builds"]] == ["MU"] and obj["builds"][0]["status"] == "still"
    assert "names building, Mon 12/21" in sent[0] and "🟢🟢🟢🟢⚪ **MU** calls bought / puts sold" in sent[0]
    assert mod.evening(sf, D) == {} and len(sent) == 1                                     # once
    assert mod.evening(sf, date(2026, 12, 25)) == {} and len(sent) == 1                   # holiday: no card
    idx = json.loads((mod.DIR / "flow_index.json").read_text(encoding="utf-8"))
    assert idx["days"][0]["day"] == "2026-12-21" and (mod.DIR / "flow_score.json").exists()


def test_texts_fit_discord_and_say_what_they_are():
    a = dict(symbol="NVDA", root="NVDA", expiry=EXP, strike=200.0, cp="C", direction=-1, lots=3000, premium_usd=2.4e6,
             avg_price=8.0, buy_lots=0, sell_lots=3000, tier="mega", first_ts=datetime(2026, 12, 21, 10, 0),
             oi_prev=1000)
    line = F.live_line(a, rare=True, earn=date(2026, 12, 30))
    assert line.startswith("🔴 10:00") and "calls sold" in line and "OI before 1,000: bigger than all open contracts, likely opening" in line and "🔔" in line
    assert "📅 earnings 12/30" in line
    many = F.live_text([a] * 6, extra=3)
    assert len(many) < 1990 and many.endswith("Flow alerts")
    bl = [{"symbol": "XYZ", "side": -1, "status": "new", "strip": [0, 0, -1, -1, -1], "days_on": 1, "net": -5e6,
           "lots": 9000, "oi_built": 0, "alerts": 4, "calls": 0, "puts": 4}]
    t = F.building_text(D, bl, {"since": "2026-09-22", "horizon": 5,
                                "labels": {"alerts (single, sure side)": {"n": 2186, "mean": 0.52, "hit": 52}}})
    assert "distribution · watch" in t and "NEW" in t and "alerts +0.52% hit 52% (n 2186)" in t


def test_whales_feed_hook_never_stops_the_feed(monkeypatch):
    src = (ROOT / "scripts" / "whales_feed.py").read_text(encoding="utf-8")
    assert src.count("run_flow(sf, ") == 2 and 'whales_feed.flow_alerts ERROR' in src
    wf = _script("whales_feed")
    import sys
    sys.modules.pop("flow_alerts", None)
    monkeypatch.setitem(sys.modules, "flow_alerts", type("M", (), {"run": staticmethod(lambda *a: 1 / 0)}))
    wf.run_flow(None, D)                                   # raises inside: caught
