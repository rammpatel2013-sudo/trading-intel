"""2026-11-25 builds (Mithil 11/24): minute chain bank (greeks_chain convex_min), the 30-day book feed for the
test cockpit, dealer re-price spikes from the tape, and the live week rows keeping their old ~16-day reach."""
import datetime
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import book30_feed as B30  # noqa: E402
import chain_bank_min as CB  # noqa: E402
import cvx_live  # noqa: E402
import reprice_feed as RP  # noqa: E402

from trading_intel.memory.models import GreeksChain  # noqa: E402

TODAY = datetime.date(2026, 11, 24)


def _c(sym, oi=100, v=10, vb=6, vs=4, iv=0.2, bid=1.0, ask=1.2):
    return {"_sym": sym, "oi": oi, "volm": v, "volm_buy": vb, "volm_sell": vs, "volatility": iv,
            "bid_price": bid, "ask_price": ask, "delta": 0.5, "gamma": 0.01, "theta": -1, "vega": 1,
            "vanna": 0.1, "charm": 0.01, "gxoi": 1, "dxoi": 1, "vxoi": 1, "charmxoi": 1, "price": 1.1}


def _dec():
    def book(code, spot, step, n):
        out = {}
        for i in range(-n, n + 1):
            k = spot + i * step
            out[k] = (_c(".%sC%d" % (code, k)), _c(".%sP%d" % (code, k)))
        return out
    exps = [("2026-11-24", book("SPXW261124", 7200.0, 5.0, 65)),          # 0DTE, +-325 pts
            ("2026-12-01", book("SPXW261201", 7200.0, 5.0, 65)),
            ("2026-12-18", book("SPX261218", 7200.0, 5.0, 65)),           # AM monthly
            ("2027-01-15", book("SPXW270115", 7200.0, 5.0, 10))]          # 52 days - beyond 31
    return {"SPX": {"spot": 7200.0, "exps": exps, "kind": ["PM", "PM", "AM", "PM"], "pm_idx": [0, 1, 3]}}


def _exp(head):
    return head


def test_chain_bank_rows_minute_vs_full():
    ts = datetime.datetime(2026, 11, 24, 10, 7)
    rows = CB.rows_for(_dec(), ts, _exp, TODAY, full=False)
    assert {r["expiry"] for r in rows} == {TODAY}                          # same-day expiry only
    assert len(rows) == 41 * 2                                              # +-20 strikes, calls + puts
    assert {r["source"] for r in rows} == {"convex_min"} and rows[0]["root"] == "SPXW"
    r = rows[0]
    assert (r["vol_buy"], r["vol_sell"], r["bid"], r["ask"], r["iv"]) == (6, 4, 1.0, 1.2, 0.2)
    full = CB.rows_for(_dec(), ts, _exp, TODAY, full=True)
    assert len(full) == 131 * 2 * 3 + 21 * 2                                # every strike, every expiry in the pull
    assert {r["root"] for r in full} == {"SPXW", "SPX"}
    assert CB.is_full_minute(9 * 60 + 31) and CB.is_full_minute(600) and not CB.is_full_minute(601)


def test_chain_bank_writes_once(tmp_path):
    eng = create_engine("sqlite:///%s" % (tmp_path / "t.db"))
    GreeksChain.__table__.create(eng)
    ts = datetime.datetime(2026, 11, 24, 10, 0)
    rows = CB.rows_for(_dec(), ts, _exp, TODAY, full=False)
    CB.write_rows(eng, rows)
    CB.write_rows(eng, rows)                                                # re-run: nothing doubled
    with eng.connect() as cx:
        assert cx.execute(select(func.count()).select_from(GreeksChain.__table__)).scalar() == len(rows)


def test_chain_bank_off_switch(monkeypatch):
    monkeypatch.setenv("CHAIN_MIN_BANK", "0")
    assert CB.on_idx(_dec(), "2026-11-24T10:00:00", _exp, TODAY) == 0


def test_book30_window_and_expiries():
    ob = B30.build(_dec(), TODAY, "2026-11-24T10:07:00", _exp, lambda e, f: e + ("T09:30" if f == "AM" else "T16:00"))
    s = ob["syms"]["SPX"]
    assert (s["lo"], s["hi"]) == (6900.0, 7500.0)                          # +-4.2% of 7200 = +-60 strikes
    es = [(g["e"], g["set"], g["dte"]) for g in s["exps"]]
    assert es == [("2026-11-24", "PM", 0), ("2026-12-01", "PM", 7), ("2026-12-18", "AM", 24)]   # 52-day dropped
    g = s["exps"][1]
    assert len(g["k"]) == 121 and g["cOI"][0] == 100 and g["cVb"][0] == 6 and g["pIVv"][0] == 0.2
    json.dumps(ob)                                                          # file-safe


def test_week_rows_keep_old_reach():
    assert cvx_live.WEEK_MAX_DTE == 16


def test_reprice_spike():
    rows, t0 = [], 36000.0                                                  # 10:00:00 as seconds of the day
    for i in range(400):                                                    # quiet tape: same IV
        rows.append((t0 + i * 6, 7200.0, "C", 1, 0.20, 7200.0))
        rows.append((t0 + i * 6 + 3, 7200.0, "P", 1, 0.21, 7200.0))
    for j in range(5):                                                      # dealers re-price calls by 3 vol pts
        rows.append((t0 + 2400 + j, 7200.0, "C", 5, 0.23, 7200.0))
    rows.sort()
    b = RP.compute(rows)
    hot = [x for x in b if x.get("x", 0) >= RP.SPIKE_X]
    assert hot and hot[0]["t"].startswith("10:40") and hot[0]["xc"] > hot[0]["xp"]
    assert all("x" not in x for x in b[:29])                                # needs 30 earlier buckets
