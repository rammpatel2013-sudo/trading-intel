"""2026-12-05: the after-close SPX full pull must not carry settled same-day greeks into the books."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from trading_intel.scheduler.jobs import oi_chain_eod as job

TS = datetime(2026, 12, 4, 0, 0)  # the full pull stamps 00:00 of the session


def _frame() -> pd.DataFrame:
    return pd.DataFrame({
        "expiration": [pd.Timestamp("2026-12-04"), pd.Timestamp("2026-12-07")],
        "strike": [7300.0, 7300.0], "opt_kind": ["put", "put"],
        "symbol": [".SPXW261204P7300", ".SPXW261207P7300"],
        "oi": [6003, 4000], "oi_change": [0, 0], "volume": [900, 100],
        "delta": [-1.0, -0.4], "gamma": [0.0, 0.002], "iv": [19.07, 0.18],
        "gxoi": [0.0, 5.0], "dxoi": [1.0, 2.0], "vxoi": [0.0, 3.0],
        "bid_price": [0.0, 20.0], "ask_price": [0.05, 20.5],
        "gammas_buy": [1.0, 1.0], "gammas_sell": [1.0, 1.0], "deltas_buy": [1.0, 1.0], "deltas_sell": [1.0, 1.0],
        "volm_buy": [500, 60], "volm_sell": [400, 40], "value_buy": [1.0, 1.0], "value_sell": [1.0, 1.0],
    })


def _records():
    return job._chain_to_records(_frame(), symbol="SPX", ts=TS, window_days=job.FULL_WINDOW_DAYS,
                                 source=job.FULL_SOURCE, signed=True)


def test_settled_rows_lose_greeks_but_keep_positions():
    recs = _records()
    assert job._null_settled_greeks(recs) == 1
    same = next(r for r in recs if r["dte"] == 0)
    for c in job._FLOAT_COLS:
        assert same[c] is None
    assert same["oi"] == 6003 and same["vol_buy"] == 500 and same["vol_sell"] == 400


def test_live_expiries_untouched():
    recs = _records()
    job._null_settled_greeks(recs)
    live = next(r for r in recs if r["dte"] == 3)
    assert live["iv"] == 0.18 and live["gamma"] == 0.002 and live["bid_price"] == 20.0


def test_closing_book_skips_same_day_expiry():
    recs = _records()
    book = job._closing_book(recs, TS)
    assert [r["dte"] for r in book] == [3]
    assert book[0]["source"] == "convex_eod" and book[0]["ts"].hour == 16
