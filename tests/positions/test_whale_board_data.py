"""2026-12-10 Whales tab loader on a tiny SQLite book: history votes, financing out, today's packages, JSON shape."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from trading_intel.positions import whale_board_data as D

D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
FEB = "2027-02-19"


@pytest.fixture
def sf(tmp_path, monkeypatch):
    eng = create_engine("sqlite://", future=True)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE flow_player_sightings (date DATE, player_slug TEXT, ref TEXT, structure TEXT, cp TEXT, "
                       "expiry DATE, strike FLOAT, strike2 FLOAT, dte INTEGER, otm_pct FLOAT, lots FLOAT, side INTEGER, "
                       "action TEXT, premium_usd FLOAT, clips INTEGER, fingerprint TEXT)"))
        c.execute(text("CREATE TABLE flow_players (slug TEXT, name TEXT, status TEXT)"))
        c.execute(text("CREATE TABLE tas_prints (ts TIMESTAMP, trade_date DATE, root TEXT, expiry DATE, strike FLOAT, "
                       "cp TEXT, side TEXT, quote_loc TEXT, size INTEGER, price FLOAT, spot FLOAT)"))
        c.execute(text("CREATE TABLE oi_chain_eod (symbol TEXT, ts TIMESTAMP, source TEXT, expiry DATE, strike FLOAT, "
                       "cp TEXT, oi INTEGER, iv FLOAT, vol_buy FLOAT, vol_sell FLOAT)"))
        c.execute(text("CREATE TABLE od_positions (expiry DATE, as_of TIMESTAMP, chart TEXT, strike FLOAT, "
                       "open_pos FLOAT, current_pos FLOAT)"))
        # the IB Whale spread (book: sold), a box (two halves) and a weekly seller seen 3 times
        ins = ("INSERT INTO flow_player_sightings VALUES (:d, :slug, :ref, :st, :cp, :e, :k, :k2, 80, :otm, :lots, :side, "
               "'open', :prem, 1, 'P-vert-s-d100-o0-w>125')")
        c.execute(text(ins), {"d": D1, "slug": "auto-P-vert-s-d100-o0-w>125", "ref": "a", "st": "vertical", "cp": "P",
                              "e": FEB, "k": 7300, "k2": 6900, "otm": -1.3, "lots": 3145, "side": -1, "prem": 24.8e6})
        c.execute(text(ins), {"d": D1, "slug": "auto-P-vert-s-d100-o0-w>125", "ref": "a2", "st": "vertical", "cp": "P",
                              "e": FEB, "k": 7300, "k2": 6900, "otm": -1.3, "lots": 3145, "side": -1, "prem": 24.8e6})
        for cp, k, k2, otm in (("P", 8000, 7000, 8.1), ("C", 7000, 8000, -5.4)):
            c.execute(text(ins), {"d": D3, "slug": "auto-x", "ref": cp, "st": "vertical", "cp": cp, "e": FEB, "k": k,
                                  "k2": k2, "otm": otm, "lots": 1900, "side": 1, "prem": 91e6})
        for d in (date(2026, 11, 3), date(2026, 11, 10), date(2026, 11, 17), D1):
            c.execute(text(ins), {"d": d, "slug": "weekly-putspread-seller", "ref": "w" + str(d), "st": "vertical",
                                  "cp": "P", "e": "2027-01-15", "k": 6100, "k2": 6000, "otm": -18, "lots": 60000,
                                  "side": -1, "prem": 30e6})
        c.execute(text("INSERT INTO flow_players VALUES ('weekly-putspread-seller', 'Weekly Put-Spread Seller', 'named')"))
        tp = "INSERT INTO tas_prints VALUES (:ts, :d, 'SPX', :e, :k, 'P', :side, :q, :n, :px, 7400)"
        c.execute(text(tp), {"ts": "2026-12-01 10:49:13", "d": D1, "e": FEB, "k": 7300, "side": "sell", "q": "in_lo", "n": 800, "px": 167})
        c.execute(text(tp), {"ts": "2026-12-01 10:49:13", "d": D1, "e": FEB, "k": 6900, "side": "buy", "q": "in_hi", "n": 800, "px": 87})
        # today (12/03): a 1,500 x 1,500 put spread paid at the ask / sold at the bid, 16:07 (after the bell)
        c.execute(text(tp), {"ts": "2026-12-03 16:07:00", "d": D3, "e": FEB, "k": 7300, "side": "buy", "q": "at_ask", "n": 1500, "px": 120})
        c.execute(text(tp), {"ts": "2026-12-03 16:07:01", "d": D3, "e": FEB, "k": 6900, "side": "sell", "q": "at_bid", "n": 1500, "px": 60})
        ch = "INSERT INTO oi_chain_eod VALUES ('SPX', :ts, :src, :e, :k, 'P', :oi, :iv, :vb, :vs)"
        for ts, oi7, oi6 in (("2026-12-01 00:00:00", 8294, 8170), ("2026-12-02 00:00:00", 15413, 17220)):
            c.execute(text(ch), {"ts": ts, "src": "convex_eod_set", "e": FEB, "k": 7300, "oi": oi7, "iv": 0.17, "vb": None, "vs": None})
            c.execute(text(ch), {"ts": ts, "src": "convex_eod_set", "e": FEB, "k": 6900, "oi": oi6, "iv": 0.21, "vb": None, "vs": None})
        c.execute(text(ch), {"ts": "2026-12-01 00:00:00", "src": "cvx_full_set", "e": FEB, "k": 7300, "oi": 0, "iv": None, "vb": 2024, "vs": 8805})
        c.execute(text(ch), {"ts": "2026-12-01 00:00:00", "src": "cvx_full_set", "e": FEB, "k": 6900, "oi": 0, "iv": None, "vb": 5963, "vs": 6576})
    for name in ("DATA", "OUT", "HIST", "OVERRIDES", "LIVE", "PAGE_OUT"):
        monkeypatch.setattr(D, name, tmp_path / getattr(D, name).name)
    return sessionmaker(eng)


def test_history_votes_dedupe_and_financing(sf):
    h = D.build_history(sf, D3, log=lambda *_: None)
    s = [x for x in h["sightings"] if x["expiry"] == FEB and x["cp"] == "P" and x["dear"] == 7300]
    assert len(s) == 1                                              # the two book rows of one event -> one
    v = s[0]["votes"]
    assert v["quote"] == -1 and v["tape"] == -1 and v["book"] == -1
    assert v["convex"] == 0                                          # both legs sold on Convex's day volume: no reading
    assert s[0]["oi"]["word"] == "opened" and s[0]["oi"]["d"] == 15413 - 8294
    assert abs(s[0]["cost_pts"] - 80) < 1e-9
    fin = [x for x in h["sightings"] if x["dear"] in (8000, 7000) and x["date"] == D3.isoformat()]
    assert fin and all(x["financing"] for x in fin)                  # the box halves never reach the board


def test_manual_override_wins(sf, tmp_path):
    (tmp_path / "whale_overrides.json").write_text(json.dumps({f"{D1}|{FEB}|P|7300|6900": "buy"}))
    h = D.build_history(sf, D3, log=lambda *_: None)
    x = next(x for x in h["sightings"] if x["dear"] == 7300)
    out = D.assemble(h, [], 7046.6, D3)
    card = next(c for c in out["whales"] if c["dear"] == 7300)
    assert x["votes"]["manual"] == 1 and card["position"] == 3145 and card["lines"][0]["conf"]["label"] == "Manual"


def test_today_package_after_bell_and_assemble(sf):
    tp = D.today_packages(sf, D3)
    assert len(tp) == 1
    t = tp[0]
    assert (t["dear"], t["cheap"], t["lots"]) == (7300.0, 6900.0, 1500.0) and t["avg_pts"] == 60.0
    assert t["votes"] == {"quote": 1, "tape": 1} and t["conf"]["label"] == "Medium"
    assert t["when"]["label"] == "after bell"
    h = D.build_history(sf, D3, log=lambda *_: None)
    out = D.assemble(h, tp, 7046.6, D3)
    names = {p["name"]: p for p in out["players"]}
    assert names["Weekly Put-Spread Seller"]["cadence"]["label"] == "weekly"
    assert out["counts"]["weekly"] >= 1 and out["today"][0]["date"] == D3.isoformat()
    json.dumps(out, default=str)


def test_run_writes_files(sf):
    out = D.run(sf, D3, log=lambda *_: None)
    assert D.OUT.exists() and D.HIST.exists() and out["date"] == D3.isoformat()


def test_synthetic_combo_is_left_out(sf):
    eng = sf.kw["bind"]
    with eng.begin() as c:
        for cp, side in (("C", "buy"), ("P", "sell")):
            c.execute(text("INSERT INTO tas_prints VALUES ('2026-12-03 11:00:00', :d, 'SPX', '2027-03-19', 7100, :cp, "
                           ":s, 'mid', 6500, 300, 7400)"), {"d": D3, "cp": cp, "s": side})
    tp = D.today_packages(sf, D3)
    assert all(t["dear"] != 7100 for t in tp)


def test_spy_repeat_flow_from_tape(sf):
    """2026-12-11: SPY has no book - a weekly 700/680 put spread (rolled to ~45 days each time) in the tape becomes a
    weekly SPY player; the big
    (30,000-lot, $2.1bn notional) one gets the Convex vote and the next-session OI change."""
    eng = sf.kw["bind"]
    days = (date(2026, 11, 4), date(2026, 11, 11), date(2026, 11, 18), date(2026, 11, 25))
    with eng.begin() as c:
        tp = "INSERT INTO tas_prints VALUES (:ts, :d, 'SPY', :e, :k, 'P', :side, :q, :n, :px, 700)"
        for d in days:
            n, e = (30000 if d == days[-1] else 8000), d + timedelta(days=45)
            c.execute(text(tp), {"ts": f"{d} 16:10:00", "d": d, "e": e, "k": 700, "side": "buy", "q": "at_ask", "n": n, "px": 9})
            c.execute(text(tp), {"ts": f"{d} 16:10:01", "d": d, "e": e, "k": 680, "side": "sell", "q": "at_bid", "n": n, "px": 3})
        ch = "INSERT INTO oi_chain_eod VALUES ('SPY', :ts, :src, '2027-01-09', :k, 'P', :oi, :iv, :vb, :vs)"
        for k, vb, vs in ((700, 31000, 1000), (680, 900, 30500)):
            c.execute(text(ch), {"ts": "2026-11-25 00:00:00", "src": "cvx_full", "k": k, "oi": 5000, "iv": 0.2, "vb": vb, "vs": vs})
            c.execute(text(ch), {"ts": "2026-11-25 00:00:00", "src": "convex_am", "k": k, "oi": 5000, "iv": 0.2, "vb": None, "vs": None})
            c.execute(text(ch), {"ts": "2026-11-27 00:00:00", "src": "convex_am", "k": k, "oi": 35000, "iv": 0.2, "vb": None, "vs": None})
    h = D.build_history(sf, D3, log=lambda *_: None)
    rows = [r for v in h["tape"].values() for r in v if r["fam"] == "SPY"]
    assert len(rows) == 4 and all(r["when"]["label"] == "after bell" for r in rows)
    big = next(r for r in rows if r.get("big"))
    assert big["votes"] == {"quote": 1, "tape": 1, "convex": 1} and big["conf"]["label"] == "High"
    assert big["oi"]["word"] == "opened" and big["oi"]["d"] == 30000
    out = D.assemble(h, [], 7046.6, D3, spots={"SPY": 700.0})
    spy = [p for p in out["players"] if p["group"] == "SPY"]
    assert len(spy) == 1 and spy[0]["cadence"]["label"] == "weekly" and spy[0]["name"].startswith("SPY Put spread")
    card = next(c for c in out["whales"] if c["fam"] == "SPY")
    assert card["position"] == 30000 and card["max_usd"] == 20 * 30000 * 100 and card["avg_cost"] == 6.0
    assert out["counts_by"]["SPY"]["weekly"] == 1 and out["tape_from"] == days[0].isoformat()
