"""ES / NQ tape from the Schwab stream (2026-12-10): per-second rows, buy / sell split, profiles, value area, payload."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from trading_intel.market import es_tape as et

T0 = datetime(2026, 12, 10, 10, 0, 0)


def _sec(i: int) -> datetime:
    return T0 + timedelta(seconds=i)


def test_first_update_is_a_baseline_then_volume_is_split_by_bid_ask() -> None:
    b = et.SecondBook("ES")
    b.on_l1({"bid": 100.0, "ask": 100.25, "last": 100.0, "total_volume": 1000}, _sec(0))   # baseline only
    b.on_l1({"last": 100.25, "total_volume": 1080}, _sec(1))                             # at the ask = buy 80
    b.on_l1({"last": 100.0, "total_volume": 1100}, _sec(2))                              # at the bid = sell 20
    rows = b.flush()
    assert [r["vol"] for r in rows] == [0.0, 80.0, 20.0]
    assert (rows[1]["buy_vol"], rows[1]["sell_vol"]) == (80.0, 0.0)
    assert (rows[2]["buy_vol"], rows[2]["sell_vol"]) == (0.0, 20.0)
    assert rows[2]["bid"] == 100.0 and rows[2]["ask"] == 100.25 and rows[2]["total_volume"] == 1100
    assert all(r["symbol"] == "ES" and r["source"] == "schwab" for r in rows)


def test_tick_rule_between_the_quotes_and_carry_on_unchanged_price() -> None:
    b = et.SecondBook("ES")
    b.on_l1({"bid": 99.0, "ask": 101.0, "last": 100.0, "total_volume": 0}, _sec(0))
    b.on_l1({"last": 100.5, "total_volume": 10}, _sec(1))        # first trade between: no previous trade price -> unknown
    b.on_l1({"last": 100.75, "total_volume": 15}, _sec(2))       # up-tick -> buy
    b.on_l1({"total_volume": 18}, _sec(3))                       # same price -> same side as before (buy)
    b.on_l1({"last": 100.25, "total_volume": 25}, _sec(4))       # down-tick -> sell
    r = b.flush()
    assert (r[1]["buy_vol"], r[1]["sell_vol"], r[1]["vol"]) == (0.0, 0.0, 10.0)
    assert r[2]["buy_vol"] == 5.0 and r[3]["buy_vol"] == 3.0 and r[4]["sell_vol"] == 7.0


def test_volume_reset_or_contract_switch_is_not_counted() -> None:
    b = et.SecondBook("ES", max_jump=1000)
    b.on_l1({"bid": 1.0, "ask": 2.0, "last": 2.0, "total_volume": 500}, _sec(0))
    b.on_l1({"total_volume": 400}, _sec(1))          # went down (new contract / reset): new baseline, 0 counted
    b.on_l1({"total_volume": 50_000}, _sec(2))       # jump past max_jump: not counted
    b.on_l1({"total_volume": 50_010}, _sec(3))       # normal again
    assert [r["vol"] for r in b.flush()] == [0.0, 0.0, 0.0, 10.0]


def test_updates_in_one_second_add_up_and_only_finished_seconds_flush() -> None:
    b = et.SecondBook("ES")
    b.on_l1({"bid": 1.0, "ask": 2.0, "last": 2.0, "total_volume": 0}, _sec(0))
    b.on_l1({"total_volume": 3}, _sec(1))
    b.on_l1({"total_volume": 7}, _sec(1))
    b.on_l1({"total_volume": 9}, _sec(2))
    rows = b.flush(before=_sec(2))
    assert [r["ts"] for r in rows] == [_sec(0), _sec(1)] and rows[1]["vol"] == 7.0 and rows[1]["n_updates"] == 2
    assert [r["vol"] for r in b.flush()] == [2.0]


def test_bar_profile_spreads_volume_and_value_area() -> None:
    bars = [{"high": 102.0, "low": 100.0, "volume": 30}, {"high": 101.0, "low": 101.0, "volume": 70}]
    prof = et.bar_profile(bars, 1.0)
    assert prof == {100.0: 10.0, 101.0: 80.0, 102.0: 10.0}
    val, poc, vah = et.value_area(prof, 1.0)
    assert (val, poc, vah) == (101.0, 101.5, 102.0)           # 80 of 100 at the POC already >= 70%: band = POC bin
    prof2 = {100.0: 30.0, 101.0: 40.0, 102.0: 20.0, 103.0: 10.0}
    assert et.value_area(prof2, 1.0) == (100.0, 101.5, 102.0)  # 40 + 30 = 70 -> band 100..101
    assert et.value_area({}, 1.0) is None


def test_side_profile_by_last_price() -> None:
    rows = [{"last": 100.25, "buy_vol": 5, "sell_vol": 0}, {"last": 100.75, "buy_vol": 0, "sell_vol": 4},
            {"last": 101.0, "buy_vol": 2, "sell_vol": 1}, {"last": None, "buy_vol": 9}]
    buy, sell = et.side_profile(rows, 1.0)
    assert buy == {100.0: 5, 101.0: 2} and sell == {100.0: 4, 101.0: 1}


def test_session_start_is_18h_the_day_before() -> None:
    assert et.session_start(date(2026, 12, 14)) == datetime(2026, 12, 13, 18, 0)   # Monday -> Sunday 18:00


def test_build_live_payload() -> None:
    day = date(2026, 12, 10)
    bars = [{"symbol": "ES", "ts": datetime(2026, 12, 9, 18, 0), "close": 7100.0, "high": 7105.0, "low": 7098.0,
             "volume": 500},
            {"symbol": "ES", "ts": datetime(2026, 12, 10, 9, 30), "close": 7090.0, "high": 7092.0, "low": 7088.0,
             "volume": 2000},
            {"symbol": "ES", "ts": datetime(2026, 12, 10, 9, 31), "close": 7091.0, "high": 7091.0, "low": 7089.0,
             "volume": 1000}]
    secs = [{"ts": datetime(2026, 12, 10, 8, 0, 1), "last": 7101.0, "bid": 7100.75, "ask": 7101.0, "buy_vol": 10,
             "sell_vol": 0, "total_volume": 400},
            {"ts": datetime(2026, 12, 10, 9, 30, 5), "last": 7089.0, "bid": 7089.0, "ask": 7089.25, "buy_vol": 0,
             "sell_vol": 30, "total_volume": 2430},
            {"ts": datetime(2026, 12, 10, 9, 31, 2), "last": 7091.0, "bid": 7090.75, "ask": 7091.0, "buy_vol": 5,
             "sell_vol": 0, "total_volume": 2435}]
    js = et.build_live({"ES": (bars, secs)}, datetime(2026, 12, 10, 9, 32), "live")
    es = js["symbols"]["ES"]
    assert es["last"] == 7091.0 and es["day_vol"] == 2435 and js["status"] == "live"
    assert es["cvd"] == -15 and es["cvd_rth"] == -25 and es["split_from"] == "08:00"
    assert es["onh"] == 7105.0 and es["onl"] == 7098.0
    assert es["rth"]["lo"] == 7088.0 and es["rth"]["step"] == 1.0 and abs(sum(es["rth"]["vol"]) - 3000) <= 2
    assert es["rth"]["sell"][1] == 30 and es["rth"]["buy"][3] == 5        # 7089 sell 30, 7091 buy 5
    assert es["rth"]["poc"] is not None and es["rth"]["val"] <= es["rth"]["poc"] <= es["rth"]["vah"]
    assert es["trail"][0] == ["18:00", 7100.0, None, 500] and es["trail"][-1] == ["09:31", 7091.0, -15, 1000]
    assert es["trail"][1][2] == -20 and day == datetime(2026, 12, 10).date()
