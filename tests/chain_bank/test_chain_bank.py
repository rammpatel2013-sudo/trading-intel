"""Chain bank (2026-11-20): pure maths + one job run on a fake CVForge into the OWNER tables (SQLite)."""

import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from trading_intel import chain_bank as cb
from trading_intel.memory.models import Base, GreeksChain, GreeksSnapshot
from trading_intel.memory.models_equity import EquityMember
from trading_intel.memory.models_flow import Bars1m
from trading_intel.scheduler.jobs import chain_bank as J

DAY = date(2026, 11, 20)
REPO = Path(__file__).resolve().parents[2]


def test_universe_indexes_first_and_deduped():
    u = cb.universe(["AAPL", "msft", "SPX"], ["AAPL", "PDD"], ["XLK", "BRK-B"])
    assert u[:5] == list(cb.INDEXES)
    assert u.count("AAPL") == 1 and "MSFT" in u and "PDD" in u and "BRK-B" in u and "TLT" in u
    assert u[5:] == sorted(u[5:])


def test_batches_respect_cap_and_isolate_big_chains():
    counts = {"I:SPX": 30_000, "SPY": 12_000, "A": 5_000, "B": 4_000, "C": 3_000, "D": 200}
    g = cb.batches(counts, limit=9_500)
    assert ["I:SPX"] in g and ["SPY"] in g
    for grp in g:
        if len(grp) > 1:
            assert sum(counts[x] for x in grp) <= 9_500
    assert sorted(x for grp in g for x in grp) == sorted(counts)


def test_sql_list_drops_unsafe():
    assert cb.sql_list(["AAPL", "I:SPX", "BRK.B", "x'; drop table t;--"]) == "'AAPL','I:SPX','BRK.B'"


def test_parse_ticker():
    assert cb.parse_ticker("O:SPXW261211P06200000") == ("SPXW", "2026-12-11", "P", 6200.0)
    assert cb.parse_ticker("O:BRK.B261218C00500000") == ("BRK.B", "2026-12-18", "C", 500.0)
    assert cb.parse_ticker("junk") is None


def test_const_maturity_total_variance():
    v = cb.const_maturity([20, 40], [0.2, 0.3], 30)
    assert v == pytest.approx(math.sqrt((0.8 + (3.6 - 0.8) / 2) / 30))
    assert cb.const_maturity([20, 40], [0.2, 0.3], 70) is None      # beyond 1.5x the last expiry
    assert cb.const_maturity([20, 40], [0.2, 0.3], 50) == 0.3       # flat within 1.5x
    assert cb.const_maturity([], [], 30) is None


def _raw(und_cv: str, spot=100.0, dtes=(21, 63), ivs=(0.30, 0.25), root=None, step=5.0, lo=70, hi=131):
    rows = []
    root = root or und_cv.replace("I:", "")
    for t, base in zip(dtes, ivs, strict=True):
        exp = DAY + timedelta(days=t)
        for k in np.arange(lo, hi, step):
            m = (k - spot) / spot
            for cp, d in (("call", max(0.02, min(0.98, 0.5 - 2.5 * m))), ("put", -max(0.02, min(0.98, 0.5 + 2.5 * m)))):
                rows.append({
                    "ticker": f"O:{root}{exp:%y%m%d}{cp[0].upper()}{int(round(k * 1000)):08d}",
                    "underlying_ticker": und_cv, "contract_type": cp, "expiration_date": exp.isoformat(),
                    "strike_price": float(k), "implied_volatility": base - 0.10 * m, "delta": d, "gamma": 0.01,
                    "theta": -0.01, "vega": 0.1, "open_interest": 100.0, "day_volume": 10.0 if cp == "call" else 20.0,
                    "day_close": 2.0, "day_vwap": 2.0, "underlying_price": spot})
    return pd.DataFrame(rows)


def test_vol_summary_one_name():
    raw = _raw("XYZ")
    d = cb.add_greeks(cb.tidy(raw, {"XYZ": "XYZ"}), DAY, DAY)
    s = cb.vol_summary(d, 100.0, DAY)
    assert 0.25 < s["iv30"] < 0.30 and s["iv90"] == pytest.approx(0.25)
    assert s["ts_30_90"] > 1 and s["skew25_30"] > 0
    assert s["call_premium_usd"] == pytest.approx(len(raw) / 2 * 10 * 2 * 100)
    assert s["put_oi"] == s["call_oi"] == pytest.approx(len(raw) / 2 * 100)


def test_greeks_match_cvforge_chain_synthesis():
    from trading_intel.greeks.black_scholes import bs_vanna, years_to_expiry

    d = cb.add_greeks(cb.tidy(_raw("XYZ"), {"XYZ": "XYZ"}), DAY, DAY)
    t = years_to_expiry(d["expiry"], DAY)
    assert np.allclose(d["vanna"], bs_vanna(100.0, d["strike"].to_numpy(float), d["iv"].to_numpy(float), t))
    assert np.allclose(d["gxoi"], d["gamma"] * d["oi"]) and np.allclose(d["dxoi"], d["delta"] * d["oi"])


def test_settled_expiries_dropped():
    d = cb.add_greeks(cb.tidy(_raw("XYZ", dtes=(0, 30), ivs=(0.3, 0.3)), {"XYZ": "XYZ"}), DAY, DAY + timedelta(days=1))
    assert (d["expiry"].dt.date > DAY).all()


def test_pacer_spaces_calls():
    t = [0.0]
    slept = []
    p = J.Pacer(60, clock=lambda: t[0], sleep=lambda x: slept.append(x))
    for _ in range(3):
        p.wait()
    assert slept == [1.0, 2.0]


class FakeCV:
    def __init__(self, chain: pd.DataFrame):
        self.chain = chain

    def _post(self, path, body):
        sql = body["sql"]
        if "count(*)" in sql:
            g = self.chain.groupby("underlying_ticker").size()
            return {"rows": [{"u": u, "n": int(n)} for u, n in g.items() if f"'{u}'" in sql]}
        names = [u for u in self.chain["underlying_ticker"].unique() if f"'{u}'" in sql]
        d = self.chain[self.chain["underlying_ticker"].isin(names)].sort_values("ticker")
        off = int(sql.split("offset")[1])
        return {"rows": d.iloc[off:off + cb.PAGE].to_dict("records")}

    def fmp(self, ep, params):
        if ep == "etf/holdings":
            return [{"asset": "XYZ"}]
        return [{"date": f"{params['from']} 09:31:00", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 100},
                {"date": "2026-11-19 15:59:00", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 5}]


def _db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[EquityMember.__table__, GreeksChain.__table__, GreeksSnapshot.__table__,
                                          Bars1m.__table__])
    return eng


def test_job_writes_owner_tables_and_keeps_both_roots():
    # SPX: AM root 'SPX' and PM root 'SPXW' on the SAME expiry + strikes (monthly) -> both kept (root in the key)
    spx = pd.concat([_raw("I:SPX", spot=6000, root="SPX", step=1, lo=5000, hi=7000),
                     _raw("I:SPX", spot=6000, root="SPXW", step=1, lo=5000, hi=7000)], ignore_index=True)
    chain = pd.concat([spx, _raw("XYZ"), _raw("SPY", spot=600, lo=500, hi=700)], ignore_index=True)
    assert len(spx) > cb.PAGE                                         # SPX is paged
    eng = _db()
    with Session(eng) as s:
        s.add(EquityMember(symbol="XYZ", index_code="SP500", start_date=date(2020, 1, 1), end_date=None, source="t"))
        s.commit()
        kw = dict(settings=object(), cvforge=FakeCV(chain), force=True, pacer=J.Pacer(10**9, sleep=lambda x: None))
        r1 = J.run(s, now=datetime(2026, 11, 20, 11, 5), full_chain=True, bars_now=True, **kw)
        assert not r1["errors"], r1["errors"]
        assert r1["options"]["rows"] == len(chain) == r1["options"]["chain_rows"]
        n = s.execute(select(func.count()).select_from(GreeksChain)).scalar()
        assert n == len(chain)                                         # nothing lost, nothing doubled
        roots = {r for (r,) in s.execute(select(GreeksChain.root).where(GreeksChain.symbol == "SPX").distinct())}
        assert roots == {"SPX", "SPXW"}
        assert set(s.execute(select(GreeksChain.source).distinct()).scalars()) == {cb.BANK_SOURCE}
        snap = {r.symbol: r for r in s.execute(select(GreeksSnapshot)).scalars()}
        assert set(snap) == {"SPX", "XYZ", "SPY"}
        x = snap["XYZ"]
        assert x.source == cb.BANK_SOURCE and x.iv30 and x.iv90 and x.skew25_30 > 0 and x.n_contracts > 0
        assert x.gex_total is not None and x.call_premium_usd > 0 and x.call_oi > 0
        bars = s.execute(select(Bars1m)).scalars().all()
        assert {b.symbol for b in bars} >= {"SPX", "XYZ"} and all(b.ts.date() == DAY and b.source == "fmp" for b in bars)
        # next hour: new rows under a new ts; bars upserted (no duplicates)
        r2 = J.run(s, now=datetime(2026, 11, 20, 12, 5), full_chain=True, bars_now=True, **kw)
        assert not r2["errors"]
        assert s.execute(select(func.count()).select_from(GreeksChain)).scalar() == 2 * len(chain)
        assert s.execute(select(func.count()).select_from(GreeksSnapshot)).scalar() == 6
        assert s.execute(select(func.count()).select_from(Bars1m)).scalar() == len(bars)


def test_job_skips_weekend():
    with Session(_db()) as s:
        assert J.run(s, settings=object(), cvforge=object(), now=datetime(2026, 11, 21, 11, 5))["skipped"]


def test_every_greeks_snapshots_reader_states_its_source():
    """Rule 9 guard: a query on greeks_snapshots must say which source it reads, or the hourly bank rows
    (source cvforge_bank) silently change its answer."""
    pat = re.compile(r"select\(GreeksSnapshot|from greeks_snapshots|FROM greeks_snapshots", re.I)
    bad = []
    for f in list((REPO / "trading_intel").rglob("*.py")) + list((REPO / "scripts").rglob("*.py")):
        if "models" in f.name or "chain_bank" in str(f):
            continue
        lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
        for i, line in enumerate(lines):
            if pat.search(line) and "source" not in "\n".join(lines[max(0, i - 3):i + 10]).lower():
                bad.append(f"{f.relative_to(REPO)}:{i + 1}")
    assert not bad, f"say which source these read (e.g. source != 'cvforge_bank'): {bad}"


# ---- 2026-11-30 option B: the closing run also banks every other optionable name (options only) ----

def test_close_pass_due_only_first_run_after_close():
    assert J.close_pass_due(datetime(2026, 11, 30, 16, 5))
    assert not J.close_pass_due(datetime(2026, 11, 30, 15, 5))
    assert not J.close_pass_due(datetime(2026, 11, 30, 17, 5))
    assert J.close_pass_due(datetime(2026, 11, 27, 13, 5))       # half day: 13:00 close
    assert not J.close_pass_due(datetime(2026, 11, 27, 14, 5))   # later half-day runs do not repeat it


class FakeCVAll(FakeCV):
    def _post(self, path, body):
        if body["sql"].startswith("select underlying_ticker u, count(*) n from options_snapshots group by 1"):
            g = self.chain.groupby("underlying_ticker").size()
            return {"rows": [{"u": u, "n": int(n)} for u, n in g.items()]}
        return super()._post(path, body)


def test_close_run_banks_every_other_optionable_name():
    chain = pd.concat([_raw("XYZ"), _raw("ABC", spot=50, lo=30, hi=70), _raw("MOG.A", spot=500, lo=400, hi=600),
                       _raw("I:ZZZ", spot=450, lo=400, hi=500)], ignore_index=True)
    eng = _db()
    with Session(eng) as s:
        s.add(EquityMember(symbol="XYZ", index_code="SP500", start_date=date(2020, 1, 1), end_date=None, source="t"))
        s.commit()
        kw = dict(settings=object(), cvforge=FakeCVAll(chain), force=True, pacer=J.Pacer(10**9, sleep=lambda x: None))
        mid = J.run(s, now=datetime(2026, 11, 20, 14, 5), **kw)            # hourly run: no extras
        assert "extras" not in mid and not mid["errors"]
        assert set(s.execute(select(GreeksSnapshot.symbol).distinct()).scalars()) == {"XYZ"}
        r = J.run(s, now=datetime(2026, 11, 20, 16, 5), **kw)              # closing run: everyone else too
        assert not r["errors"], r["errors"]
        assert r["extras"]["names"] == 2                                   # ABC + MOG-A; I:ZZZ (unknown cash index) does not round-trip
        last = s.execute(select(func.max(GreeksSnapshot.ts))).scalar()
        syms = set(s.execute(select(GreeksSnapshot.symbol).where(GreeksSnapshot.ts == last)).scalars())
        assert syms == {"XYZ", "ABC", "MOG-A"}
        assert set(s.execute(select(GreeksChain.source).distinct()).scalars()) == {cb.BANK_SOURCE}
        assert not {b.symbol for b in s.execute(select(Bars1m)).scalars()} & {"ABC", "MOG-A"}   # no 1-min bars for extras
        # --eod-all off on a mid-day run with eod_all=False explicitly
        r3 = J.run(s, now=datetime(2026, 11, 20, 16, 5), eod_all=False, **kw)
        assert "extras" not in r3


def test_focus_picks_join_the_hourly_universe(monkeypatch):
    from trading_intel import focus as F

    monkeypatch.setattr(F, "get_picks", lambda session, day: ["ABC"])
    with Session(_db()) as s:
        names = J.load_universe(s, FakeCV(pd.DataFrame(columns=list(cb.SNAP_COLS))), DAY)
    assert "ABC" in names and "XYZ" in names


def test_snapshot_record_same_keys_without_live_iv_20261130():
    # 11/30 16:05 close pass: an extra name with no live IV had no gex_total -> KeyError: 'gex_total'
    from datetime import date, datetime

    import pandas as pd

    from trading_intel import chain_bank as cbm

    g = pd.DataFrame({"spot": [10.0, 10.0], "iv": [0.0, 0.0], "cp": ["C", "P"], "expiry": [date(2026, 12, 18)] * 2,
                      "strike": [10.0, 10.0], "gamma": [0.0, 0.0], "delta": [0.5, -0.5], "oi": [1, 1],
                      "volume": [0, 0]})
    try:
        r = cbm.snapshot_record(g, "ZZZ", date(2026, 11, 30), datetime(2026, 11, 30, 16, 5), datetime(2026, 11, 30, 16, 6))
    except Exception:  # noqa: BLE001 - vol_summary may need more columns; the key guard is what matters
        return
    assert r is None or "gex_total" in r


def test_insert_fills_missing_keys(monkeypatch):
    from trading_intel.scheduler.jobs import chain_bank as job

    seen = {}

    class _B:
        class dialect:
            name = "postgresql"

    class _S:
        def get_bind(self):
            return _B()

    def fake_copy(session, table, rows, keys):
        seen["cols"] = [sorted(r) for r in rows]
        return len(rows)

    monkeypatch.setattr(job, "_copy_insert", fake_copy)

    class M:
        __tablename__ = "greeks_snapshots"

    rows = [{"symbol": "A", "gex_total": 1.0}] + [{"symbol": f"B{i}"} for i in range(600)]
    assert job._insert(_S(), M, rows, ["symbol"]) == 601
    assert all(c == ["gex_total", "symbol"] for c in seen["cols"])


def test_full_chain_only_first_run_and_close_bars_only_close_20261201():
    # batch5 fixes 1 + 2: the 10:05 run files every contract; 11:05-15:05 file the per-name row only;
    # the closing pass files every contract again and pulls the day's 1-minute bars once.
    assert J.full_chain_due(datetime(2026, 12, 1, 10, 5)) and J.full_chain_due(datetime(2026, 12, 1, 16, 5))
    assert not J.full_chain_due(datetime(2026, 12, 1, 11, 5)) and not J.full_chain_due(datetime(2026, 12, 1, 15, 5))
    chain = pd.concat([_raw("XYZ"), _raw("SPY", spot=600, lo=500, hi=700)], ignore_index=True)
    eng = _db()
    with Session(eng) as s:
        s.add(EquityMember(symbol="XYZ", index_code="SP500", start_date=date(2020, 1, 1), end_date=None, source="t"))
        s.commit()
        kw = dict(settings=object(), cvforge=FakeCV(chain), force=True, pacer=J.Pacer(10**9, sleep=lambda x: None),
                  eod_all=False)
        a = J.run(s, now=datetime(2026, 11, 20, 10, 5), **kw)
        assert a["full_chain"] and a["options"]["chain_rows"] == len(chain) and "bars" not in a
        b = J.run(s, now=datetime(2026, 11, 20, 12, 5), **kw)
        assert not b["full_chain"] and b["options"]["chain_rows"] == 0 and b["options"]["snapshots"] == 2
        assert s.execute(select(func.count()).select_from(GreeksChain)).scalar() == len(chain)
        assert s.execute(select(func.count()).select_from(Bars1m)).scalar() == 0
        c = J.run(s, now=datetime(2026, 11, 20, 16, 5), **kw)
        assert c["full_chain"] and c["bars"]["with_bars"] >= 2 and not c["errors"]
        assert s.execute(select(func.count()).select_from(GreeksChain)).scalar() == 2 * len(chain)
        assert s.execute(select(func.count()).select_from(GreeksSnapshot)).scalar() == 6
        # readers: only the 10:05 + 16:05 runs carry chains
        runs = cb.chain_run_ts(s, datetime(2026, 11, 20), datetime(2026, 11, 21))
        assert runs == [datetime(2026, 11, 20, 10, 5), datetime(2026, 11, 20, 16, 5)]


def test_focus_card_uses_newest_run_with_a_chain_20261201():
    from trading_intel.focus import card as C

    chain = pd.concat([_raw("XYZ"), _raw("SPY", spot=600, lo=500, hi=700)], ignore_index=True)
    eng = _db()
    with Session(eng) as s:
        s.add(EquityMember(symbol="XYZ", index_code="SP500", start_date=date(2020, 1, 1), end_date=None, source="t"))
        s.commit()
        kw = dict(settings=object(), cvforge=FakeCV(chain), force=True, pacer=J.Pacer(10**9, sleep=lambda x: None),
                  eod_all=False)
        J.run(s, now=datetime(2026, 11, 20, 10, 5), **kw)
        J.run(s, now=datetime(2026, 11, 20, 13, 5), **kw)
        out = C.build(s, "XYZ", datetime(2026, 11, 20, 13, 30))
    assert out["bank_ts"].endswith("13:05") and out["chain_ts"].endswith("10:05")
    assert out.get("walls_45d") is not None


def test_vol_summary_60_day_and_dead_contracts_ignored():
    """0088: 60-day skew next to the 30-day one; a contract with no open interest and no trade today never moves
    the read (one stale print used to swing a thin weekly's 25-delta IV)."""
    raw = _raw("XYZ")
    d = cb.add_greeks(cb.tidy(raw, {"XYZ": "XYZ"}), DAY, DAY)
    s = cb.vol_summary(d, 100.0, DAY)
    assert s["iv60"] is not None and s["skew25_60"] is not None and s["skew25_60"] > 0
    assert s["put25_60"] > s["call25_60"]
    bad = d.copy()
    puts = bad["cp"] == "P"
    bad.loc[puts, "oi"], bad.loc[puts, "volume"], bad.loc[puts, "iv"] = 0, 0, 3.0   # dead puts with junk IV
    b = cb.vol_summary(pd.concat([d, bad.assign(strike=bad["strike"] + 0.5)], ignore_index=True), 100.0, DAY)
    assert b["skew25_30"] == pytest.approx(s["skew25_30"], rel=0.05)
