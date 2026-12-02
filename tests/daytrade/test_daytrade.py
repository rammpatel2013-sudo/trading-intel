"""batch5 (2026-12-01): break tracker, wall-hold read, optionsdata record join, paper-track outcome."""

from __future__ import annotations

from datetime import datetime, timedelta

from trading_intel.clients import optionsdata as OD
from trading_intel.daytrade import tracker as TR
from trading_intel.daytrade import wallread as WR
from trading_intel.scheduler.jobs.daytrade_score import outcome

D = datetime(2026, 12, 1)


def t(h, m):
    return D.replace(hour=h, minute=m)


def q(px, hi, lo, vol=1e6):
    return {"price": px, "dayHigh": hi, "dayLow": lo, "volume": vol, "open": 100, "previousClose": 100}


def test_opening_range_break_then_fail():
    st = TR.NameState("AAA", prev_high=110, prev_low=90, avg_vol20=2e6)
    assert TR.on_quote(st, q(101, 101, 99.5), t(9, 35)) == []
    TR.on_quote(st, q(101.5, 102, 99), t(9, 45))
    TR.on_quote(st, q(101, 102, 99), t(10, 0))
    assert st.ranges["or30"] == (102, 99)
    ev = TR.on_quote(st, q(102.4, 102.4, 99), t(10, 5))
    assert [e["kind"] for e in ev] == ["or30_bo"] and ev[0]["level"] == 102 and ev[0]["relvol"]
    assert TR.on_quote(st, q(102.5, 102.5, 99), t(10, 6)) == []            # fires once
    ev = TR.on_quote(st, q(101.5, 102.5, 99), t(10, 20))                  # back under 102 by > 0.3%
    assert [e["kind"] for e in ev] == ["fail_bo"] and ev[0]["side"] == -1


def test_prior_day_and_hod_after_base():
    st = TR.NameState("AAA", prev_high=103, prev_low=95, avg_vol20=1e6)
    TR.on_quote(st, q(102, 102, 100), t(9, 50))
    TR.on_quote(st, q(101, 102, 100), t(10, 0))
    ev = TR.on_quote(st, q(103.5, 103.5, 100), t(10, 40))
    kinds = {e["kind"] for e in ev}
    assert "pdh_bo" in kinds and "hod" in kinds and "or30_bo" in kinds
    ev = TR.on_quote(st, q(103.7, 103.7, 100), t(10, 45))                  # new high but no 30-min base
    assert not any(e["kind"] == "hod" for e in ev)


def test_wall_pick_and_reads():
    g = {(105.0, "C"): 5e6, (110.0, "C"): 9e6, (95.0, "P"): 7e6, (90.0, "P"): 2e6, (100.0, "C"): 1e9}
    cw, pw = WR.pick_walls(g, 100.0)
    assert cw == (110.0, 9e6) and pw == (95.0, 7e6)                         # ATM strike is not above spot
    hist = []
    base = {"cw_k": 110.0, "pw_k": 95.0}
    for i, (spot, cw_iv, atm) in enumerate([(108, 0.30, 0.28), (109, 0.30, 0.28), (109.5, 0.295, 0.28),
                                            (109.6, 0.29, 0.285)]):
        row = {**base, "ts": t(10, 0) + timedelta(minutes=10 * i), "spot": spot, "cw_iv": cw_iv, "atm_iv": atm}
        row["cw_read"] = WR.read("cw", row, hist)
        hist.append(row)
    assert hist[-1]["cw_read"] == "hold"
    test_row = {**base, "ts": t(11, 0), "spot": 109.8, "cw_iv": 0.31, "atm_iv": 0.285}
    assert WR.read("cw", test_row, hist) == "test"
    far = {**base, "ts": t(11, 5), "spot": 104.0, "cw_iv": 0.29, "atm_iv": 0.285}
    assert WR.read("cw", far, hist) == "-"


def test_optionsdata_record_join():
    rows = [
        {"record": "contract", "iid": "7", "strike": "110.000", "right": "call", "expiration": "2026-12-05", "symbol": "X"},
        {"record": "option_analytics", "iid": "7", "iv": "0.31", "mid": "1.2", "delta": "0.3"},
        {"record": "quote", "iid": "7", "bid": "1.1", "ask": "1.3"},
        {"record": "trade", "iid": "7", "vendor_day_volume": "540"},
        {"record": "exposure", "iid": "15", "level": "strike", "basis": "oi", "strike": "110.000", "right": "call",
         "gamma_dollar_oi": "123.5"},
        {"record": "exposure", "iid": "15", "level": "expiration", "basis": "oi", "strike": "", "right": "call",
         "gamma_dollar_oi": "999"},
    ]
    c = OD.contracts(rows)[7]
    assert c["strike"] == 110 and c["right"] == "C" and c["iv"] == 0.31 and c["bid"] == 1.1 and c["volume"] == 540
    assert OD.strike_gamma(rows) == {(110.0, "C"): 123.5}
    assert OD.ns_to_et("1796135460000000000").hour in (9, 10, 11, 12, 13, 14, 15, 16)


def test_outcome_in_event_direction():
    path = [(t(10, m), 100 + m * 0.1 + 0.05, 100 + m * 0.1 - 0.05, 100 + m * 0.1) for m in range(1, 59)]
    o = outcome(path, t(10, 0), 100.0, 1)
    assert o["ret_30"] == 3.0 and o["mfe"] > 5 and o["mae"] > 0
    s = outcome(path, t(10, 0), 100.0, -1)
    assert s["ret_30"] == -3.0


def test_wall_row_with_fake_optionsdata(tmp_path, monkeypatch):
    import importlib.util
    from datetime import date
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("dtl", Path(__file__).resolve().parents[2] / "scripts" / "daytrade_live.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    class FakeOD:
        def expirations(self, sym):
            return [date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 11)]

        def chain(self, sym, exp, lo, hi):
            assert exp == date(2026, 12, 4)                               # the Friday, not the daily 12/02
            rows = [{"record": "exposure", "level": "strike", "basis": "oi", "strike": f"{k}", "right": r,
                     "gamma_dollar_oi": f"{g}"} for k, r, g in ((105, "call", 9e5), (110, "call", 2e5),
                                                                 (95, "put", 7e5), (100, "call", 1e6))]
            for iid, k, r, iv in ((1, 100, "call", 0.30), (2, 100, "put", 0.32), (3, 105, "call", 0.28),
                                  (4, 95, "put", 0.35)):
                if lo - 1e-9 <= k <= hi + 1e-9:
                    rows += [{"record": "contract", "iid": str(iid), "strike": str(k), "right": r},
                             {"record": "option_analytics", "iid": str(iid), "iv": str(iv), "mid": "1.0"},
                             {"record": "quote", "iid": str(iid), "bid": "0.9", "ask": "1.1"},
                             {"record": "trade", "iid": str(iid), "vendor_day_volume": "100"}]
            return rows

    row = m.wall_row(FakeOD(), "AAA", 100.2, date(2026, 12, 1), t(10, 5))
    assert row["expiry"] == date(2026, 12, 4) and row["atm_k"] == 100 and abs(row["atm_iv"] - 0.31) < 1e-9
    assert row["cw_k"] == 105 and row["cw_iv"] == 0.28 and row["cw_iid"] == 3
    assert row["pw_k"] == 95 and row["pw_iv"] == 0.35 and row["pw_bid"] == 0.9
    monkeypatch.setattr(m, "OUT_DIR", tmp_path)
    monkeypatch.setattr(m, "PAGE", tmp_path / "p.html")
    st = TR.NameState("AAA", prev_high=101, prev_low=99)
    TR.on_quote(st, q(100.2, 100.5, 99.8), t(10, 5))
    m.page(date(2026, 12, 1), t(10, 5), ["AAA"], {"AAA": "your list"}, {"AAA": st}, {"AAA": row}, [])
    assert "AAA" in (tmp_path / "p.html").read_text() and (tmp_path / "latest.json").exists()


def test_quote_falls_back_to_one_minute_bars_20261202():
    import importlib.util
    from datetime import date
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("dtl2", Path(__file__).resolve().parents[2] / "scripts" / "daytrade_live.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    class CV:
        def __init__(self):
            self.calls = []

        def fmp(self, ep, p):
            self.calls.append(ep)
            if ep == "quote":
                raise RuntimeError("502")
            return [{"date": "2026-12-02 09:31:00", "open": 10, "high": 10.5, "low": 9.8, "close": 10.2, "volume": 100},
                    {"date": "2026-12-02 09:30:00", "open": 9.9, "high": 10.1, "low": 9.7, "close": 10.0, "volume": 50},
                    {"date": "2026-12-02 09:25:00", "open": 9, "high": 20, "low": 1, "close": 9, "volume": 999}]

    cv = CV()
    d = date(2026, 12, 2)
    for _ in range(4):
        q = m.quotes(cv, ["AAA"], d)["AAA"]
    assert q["price"] == 10.2 and q["dayHigh"] == 10.5 and q["dayLow"] == 9.7 and q["volume"] == 150 and q["open"] == 9.9
    assert cv.calls.count("quote") == 3                     # after 3 failures it stops asking for the quote


def _live():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("dtl3", Path(__file__).resolve().parents[2] / "scripts" / "daytrade_live.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_late_start_replays_bars_without_catch_up_events_20261202():
    m = _live()
    from datetime import date

    bars = []
    px = 100.0
    for i in range(0, 120):                       # 09:30-11:29: range 99-101 to 10:00, then up through 103 (pdh)
        tt = datetime(2026, 12, 2, 9, 30) + timedelta(minutes=i)
        px = 100 + (0 if i < 30 else min(4.0, (i - 30) * 0.1))
        bars.append({"date": tt.strftime("%Y-%m-%d %H:%M:%S"), "open": px, "high": px + (1 if i == 5 else 0.05),
                     "low": px - (1 if i == 7 else 0.05), "close": px, "volume": 1000})

    class CV:
        def fmp(self, ep, p):
            return bars

    st = TR.NameState("AAA", prev_high=103, prev_low=95, avg_vol20=1e6)
    assert m.warm(CV(), {"AAA": st}, date(2026, 12, 2), datetime(2026, 12, 2, 12, 32)) == 1
    assert st.ranges["or30"] == (101, 99)                       # the real 09:30-10:00 range, not the restart minute
    assert {"or30_bo", "pdh_bo"} <= st.fired
    ev = TR.on_quote(st, q(104.1, 104.2, 99), datetime(2026, 12, 2, 12, 33))
    assert not {e["kind"] for e in ev} & {"or30_bo", "pdh_bo"}  # already made this morning - no catch-up alert


def test_wall_event_once_per_strike_and_read_20261202():
    m = _live()
    fired: set = set()
    row = {"cw_k": 80.0, "cw_read": "test", "pw_k": 79.5, "pw_read": "-"}
    assert [e["kind"] for e in m.wall_events("TLT", row, 79.8, None, fired)] == ["wall_test"]
    row["cw_read"] = "near"
    assert m.wall_events("TLT", row, 79.8, None, fired) == []
    row["cw_read"] = "test"                                      # flicker back - no repeat
    assert m.wall_events("TLT", row, 79.8, None, fired) == []
    row["cw_read"] = "hold"                                      # a new read on the same strike fires once
    assert [e["kind"] for e in m.wall_events("TLT", row, 79.8, None, fired)] == ["wall_hold"]
    row["cw_k"] = 81.0                                           # new strike
    assert len(m.wall_events("TLT", row, 79.8, None, fired)) == 1


def test_pick_score_ranks_breaks_over_pullbacks_20261202():
    m = _live()
    assert m.MAX_NAMES == 5
    hot = m.pick_score("bo20", 2.2, 3.6, 10.1)
    assert hot == 3 + 2.2 + 3 + 3
    assert m.pick_score("flip_up", 1.0, 1.0, 4.0) > m.pick_score("pullback_up", 1.0, 1.0, 4.0)
    assert m.pick_score("pullback_dn", 50, 50, 50) == 1 + 3 + 3 + 3       # each part capped
