"""2026-12-10: plain vs adjusted option roots (MOD vs MOD1) - writers tag, readers keep the plain root."""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd

from trading_intel.chain_bank import atm_paired, vol_summary
from trading_intel.greeks import roots as R
from trading_intel.scheduler.jobs import chain_snapshot as snap
from trading_intel.scheduler.jobs import oi_chain_eod as eod

TS = datetime(2026, 12, 3, 0, 0)


def _mod_chain() -> pd.DataFrame:
    """The 12/03 collision: MOD and MOD1 both list Feb-19 190C."""
    return pd.DataFrame({
        "symbol": [".MOD270219C190", ".MOD1270219C190", ".MOD261218C190"],
        "expiration": [pd.Timestamp("2027-02-19")] * 2 + [pd.Timestamp("2026-12-18")],
        "strike": [190.0, 190.0, 190.0], "opt_kind": ["call", "call", "call"],
        "oi": [502, 3, 17731], "oi_change": [0, 0, 0], "volume": [0, 0, 187],
        "delta": [0.4, 0.4, 0.5], "gamma": [0.01, 0.01, 0.02], "iv": [0.6, 0.6, 0.6],
        "gxoi": [1.0, 0.1, 2.0], "dxoi": [1.0, 0.1, 2.0], "vxoi": [1.0, 0.1, 2.0],
    })


def test_base_root_and_contract_roots():
    assert R.base_root("BRK-B") == "BRKB" and R.base_root("brk.b") == "BRKB"
    got = R.contract_roots(pd.Series([".MOD1270219C190", ".MOD270219P190.5", "MOD", ".SPXW261204C7000"])).tolist()
    assert got[0] == "MOD1" and got[1] == "MOD" and pd.isna(got[2]) and got[3] == "SPXW"


def test_adjusted_mask_rules():
    c = _mod_chain()["symbol"]
    assert R.adjusted_mask(c, "MOD").tolist() == [False, True, False]
    # an index never: SPXO / SPXW keep their own rules
    assert not R.adjusted_mask(pd.Series([".SPXO261218C7000", ".SPXW261218C7000"]), "SPX").any()
    # no plain-root contract at all (a spelling we do not know) -> nothing tagged
    assert not R.adjusted_mask(pd.Series([".DD1270115C50"]), "Q").any()


def test_oi_chain_eod_keeps_the_plain_contract():
    recs = eod._chain_to_records(_mod_chain(), symbol="MOD", ts=TS, window_days=400)
    src = {(r["expiry"], r["oi"]): r["source"] for r in recs}
    assert src[(date(2027, 2, 19), 502)] == "convex_eod"
    assert src[(date(2027, 2, 19), 3)] == "adj_convex_eod"
    assert src[(date(2026, 12, 18), 17731)] == "convex_eod"
    keys = {(r["source"], r["expiry"], r["strike"], r["cp"]) for r in recs}
    assert len(keys) == len(recs)          # no two rows share the unique key any more


def test_spx_set_tag_unchanged():
    f = pd.DataFrame({"symbol": [".SPX261218C7000", ".SPXW261218C7000"],
                      "expiration": [pd.Timestamp("2026-12-18")] * 2, "strike": [7000.0, 7000.0],
                      "opt_kind": ["call", "call"], "oi": [1, 2]})
    recs = eod._chain_to_records(f, symbol="SPX", ts=TS, window_days=60)
    assert sorted(r["source"] for r in recs) == ["convex_eod", "convex_eod_set"]


def test_chain_snapshot_root_and_source():
    recs = snap._chain_to_records(_mod_chain(), symbol="MOD", ts=TS)
    adj = [r for r in recs if r["source"] == "adj_convex"]
    assert len(adj) == 1 and adj[0]["root"] == "MOD1" and adj[0]["oi"] == 3
    plain = [r for r in recs if r["source"] == "convex"]
    assert {r["root"] for r in plain} == {""} and {r["oi"] for r in plain} == {502, 17731}


def test_plain_only_single_and_multi():
    g = pd.DataFrame({"symbol": ["MOD"] * 3 + ["SPX"] * 2 + ["Q"],
                      "root": ["MOD", "MOD1", "", "SPXW", "SPXO", "DD1"], "oi": [1, 2, 3, 4, 5, 6]})
    assert R.plain_only(g[g.symbol == "MOD"], "MOD")["oi"].tolist() == [1, 3]
    assert R.plain_only(g[g.symbol == "SPX"], "SPX")["oi"].tolist() == [4, 5]
    assert R.plain_only(g[g.symbol == "Q"], "Q")["oi"].tolist() == [6]
    assert R.plain_only_multi(g)["oi"].tolist() == [1, 3, 4, 5, 6]


def _expiry(spot: float, put_iv: float, call_iv: float, exp: str) -> pd.DataFrame:
    ks = np.arange(spot * 0.85, spot * 1.16, 1.0)
    rows = []
    for k in ks:
        for cp, iv in (("C", call_iv), ("P", put_iv)):
            rows.append({"expiry": pd.Timestamp(exp), "strike": float(k), "cp": cp, "iv": iv, "oi": 50,
                         "volume": 1, "delta": 0.5 if cp == "C" else -0.5, "spot": spot, "root": "FXI",
                         "px_vwap": 1.0, "px_close": 1.0})
    return pd.DataFrame(rows)


def test_bank_atm_is_the_call_put_pair_average():
    # stale one-sided prints: puts 37.5%, calls 14% at every strike -> pair average 25.75%
    g = pd.concat([_expiry(31.5, 0.375, 0.14, "2027-01-15"), _expiry(31.5, 0.375, 0.14, "2027-02-19")])
    r = vol_summary(g, 31.5, date(2026, 12, 11))
    assert abs(r["iv30"] - 0.2575) < 1e-6
    assert atm_paired(g[g.expiry == pd.Timestamp("2027-01-15")], 31.5) == r["iv30"]

