"""batch5 fix 3 (2026-12-01): one evening Convex pull per name, shared by the four evening jobs."""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd

from trading_intel.clients.shared_chain import SharedChainSource, slice_chain

EXPS = [date(2026, 12, d) for d in (2, 3, 4, 5, 8)]


def _wide(spot=100.0, n_exp=5, rng=0.30):
    rows = []
    for e in EXPS[:n_exp]:
        for k in np.arange(spot * (1 - rng), spot * (1 + rng) + 0.01, 5.0):
            for cp in ("call", "put"):
                rows.append({"symbol": "AAA", "expiration": e, "strike": float(k), "opt_kind": cp,
                             "gamma": 0.01, "oi": 100, "delta": 0.5 if cp == "call" else -0.5})
    return pd.DataFrame(rows)


class FakeConvex:
    def __init__(self):
        self.calls = []

    def chain_long(self, symbol, *, max_exps=40, strike_range=0.20):
        self.calls.append(("chain_long", symbol, max_exps, strike_range))
        return slice_chain(_wide(), 100.0, first=max_exps, rng=strike_range)

    def chain(self, symbol, *, exps=(1, 2, 3), strike_range=0.15):
        self.calls.append(("chain", symbol, exps, strike_range))
        return slice_chain(_wide(), 100.0, positions=tuple(exps), rng=strike_range)

    def _spot(self, symbol):
        self.calls.append(("spot", symbol))
        return 100.0

    def exposures(self, symbol, exps=(1, 2, 3)):
        ch = self.chain(symbol, exps=exps)
        return {"n": len(ch), "spot": self._spot(symbol)}

    def full_chain(self, symbol):
        self.calls.append(("full", symbol))
        return pd.DataFrame()


AFTER = datetime(2026, 12, 1, 17, 5)
DURING = datetime(2026, 12, 1, 14, 5)


def test_one_pull_serves_every_evening_cut(tmp_path):
    inner = FakeConvex()
    src = SharedChainSource(inner, now=AFTER, root=tmp_path)
    a = src.chain_long("AAA", max_exps=40, strike_range=0.30)        # chain_snapshot
    b = src.chain_long("AAA")                                         # oi_chain_eod / gex_rolling (+-20%)
    s = src._spot("AAA")                                              # gex_rolling
    e = src.exposures("AAA")                                          # greeks_snapshot (3 expiries, +-15%)
    pulls = [c for c in inner.calls if c[0] in ("chain_long", "chain")]
    assert pulls == [("chain_long", "AAA", 40, 0.30)] and inner.calls.count(("spot", "AAA")) == 1
    assert len(a) == len(_wide()) and set(b["expiration"]) == set(EXPS)
    assert (b["strike"] / 100 - 1).abs().max() <= 0.20 + 1e-9 and len(b) < len(a)
    assert s == 100.0
    direct = FakeConvex().chain("AAA")                                # what a direct 3-expiry +-15% pull returns
    assert e["n"] == len(direct) and e["spot"] == 100.0
    assert src.stats["pull"] == 1 and src.stats["hit"] >= 3


def test_later_job_reads_the_parked_file(tmp_path):
    SharedChainSource(FakeConvex(), now=AFTER, root=tmp_path).chain_long("AAA")
    inner2 = FakeConvex()
    src2 = SharedChainSource(inner2, now=datetime(2026, 12, 1, 22, 0), root=tmp_path)
    got = src2.chain("AAA", exps=(1, 2), strike_range=0.10)
    assert inner2.calls == [] and set(got["expiration"]) == set(EXPS[:2])
    assert src2.stats == {"hit": 1, "pull": 0, "pass": 0}


def test_during_the_session_everything_goes_live(tmp_path):
    inner = FakeConvex()
    src = SharedChainSource(inner, now=DURING, root=tmp_path)
    src.chain_long("AAA")
    src.chain_long("AAA")
    assert [c[0] for c in inner.calls] == ["chain_long", "chain_long"] and not any(tmp_path.iterdir())


def test_wider_than_parked_and_other_methods_pass_through(tmp_path):
    inner = FakeConvex()
    src = SharedChainSource(inner, now=AFTER, root=tmp_path)
    src.chain("AAA", strike_range=0.50)
    src.full_chain("SPX")
    assert ("chain", "AAA", (1, 2, 3), 0.50) in inner.calls and ("full", "SPX") in inner.calls


def test_old_days_pruned(tmp_path):
    (tmp_path / "2026-11-20").mkdir()
    (tmp_path / "2026-11-30").mkdir()
    SharedChainSource(FakeConvex(), now=AFTER, root=tmp_path)
    assert not (tmp_path / "2026-11-20").exists() and (tmp_path / "2026-11-30").exists()


class FakeConvexUnd(FakeConvex):
    def _get_und(self, symbols, params):
        self.calls.append(("und", tuple(symbols)))
        return pd.DataFrame({"symbol": list(symbols), "price": [100.0] * len(symbols)})


def test_prefetch_batches_prices_so_a_pull_is_one_call(tmp_path, monkeypatch):
    import trading_intel.clients.shared_chain as sc

    monkeypatch.setattr(sc, "SPOT_CHUNK", 2)
    inner = FakeConvexUnd()
    src = SharedChainSource(inner, now=AFTER, root=tmp_path)
    sc.prefetch(src, ["AAA", "BBB", "CCC", "aaa"])
    assert [c for c in inner.calls if c[0] == "und"] == [("und", ("AAA", "BBB")), ("und", ("CCC",))]
    src.exposures("AAA")
    assert ("spot", "AAA") not in inner.calls                      # price came from the batch
    assert [c[0] for c in inner.calls if c[0] != "und"] == ["chain_long"]
    sc.prefetch(src, ["AAA"])                                       # parked already -> no new call
    assert len([c for c in inner.calls if c[0] == "und"]) == 2


def test_prefetch_is_a_noop_during_the_session_and_for_plain_clients(tmp_path):
    import trading_intel.clients.shared_chain as sc

    inner = FakeConvexUnd()
    src = SharedChainSource(inner, now=DURING, root=tmp_path)
    assert src.prefetch_spots(["AAA"]) == 0 and inner.calls == []
    sc.prefetch(FakeConvex(), ["AAA"])                              # no attribute -> nothing happens
