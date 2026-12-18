"""factor_desk (2026-12-14): leadership ratios + rolling macro betas."""
from datetime import date, timedelta

import numpy as np

from trading_intel.equity import factor_desk as FD


def _closes(n=300, seed=0):
    rng = np.random.default_rng(seed)
    d0, days = date(2026, 1, 1), []
    d = d0
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    out = {}
    for s in sorted(set(FD.PAIR_FUNDS) | set(FD.DRIVER_FUNDS)):
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
        out[s] = dict(zip(days, c.tolist()))
    return days, out


def test_leadership_pairs() -> None:
    days, C = _closes()
    L = FD.leadership(C)
    assert len(L["pairs"]) == 12 and all(p["found"] for p in L["pairs"])
    p = L["pairs"][0]
    want = 100 * (C["RSP"][days[-1]] / C["SPY"][days[-1]] / (C["RSP"][days[-22]] / C["SPY"][days[-22]]) - 1)
    assert abs(p["c1m"] - round(want, 2)) < 1e-6
    assert len(p["trail"]) == 6 and len(p["ratio"]) == 130


def test_macro_beta_recovers_known_slope() -> None:
    days, C = _closes()
    spy = C["SPY"]
    r = np.array([spy[d] for d in days])
    ret = np.r_[0, r[1:] / r[:-1] - 1]
    name = 50 * np.cumprod(1 + 1.5 * ret)          # exactly 1.5x SPY every day
    o = FD.macro_one(dict(zip(days, name.tolist())), *FD.driver_returns(C))
    spy_row = next(x for x in o["drivers"] if x["k"] == "SPY")
    assert abs(spy_row["last"] - 1.5) < 1e-3
    assert len(o["drivers"]) == 12


def test_short_history_is_skipped() -> None:
    days, C = _closes(60)
    assert FD.macro_one(C["SPY"], *FD.driver_returns(C)) is None


def test_crowding_and_fundamentals() -> None:
    days, C = _closes(320)
    out = FD.crowding(C, {})
    r = next(x for x in out["rows"] if x["s"] == "XLK")
    assert r["found"] and r["parts"]["calls"] is None and 0 <= r["score"] <= 100
    assert r["tag"] in ("crowded", "washed out", "normal")
    q = [{"revenue": 100 + i, "operating_income": 10 + i, "eps_diluted": 1.0 + 0.1 * i} for i in range(9)]
    c = FD.company_fund(q, price=50.0)
    assert abs(c["rev_yoy"] - 100 * (108 / 104 - 1)) < 1e-9
    assert c["pe"] and c["eps_yoy"] > 0
    f = FD.fundamentals({"A": c, "B": c}, {"A": "Tech", "B": "Tech"})
    assert f["rows"][0]["sector"] == "Tech" and f["rows"][0]["n"] == 2 and f["rows"][0]["up_share"] == 100.0
