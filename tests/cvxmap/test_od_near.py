"""od_near (2026-12-12 Single Definition Plan stage 5): +-10% / 60-day near book from optionsdata.ai, near_book shape."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import od_near  # noqa: E402

TODAY = dt.date(2026, 12, 14)


class FakeClient:
    calls = 0

    def expirations(self, sym):
        return [TODAY, TODAY + dt.timedelta(days=4), TODAY + dt.timedelta(days=45), TODAY + dt.timedelta(days=120)]

    def chain(self, sym, exp, strike_min=None, strike_max=None):
        self.calls += 1
        rows, iid = [], 0
        for k in range(5000, 8501, 50):
            if strike_min is not None and not (strike_min <= k <= strike_max):
                continue
            for right in ("C", "P"):
                iid += 1
                rows += [{"record": "contract", "iid": iid, "strike": k, "right": right, "expiration": exp.isoformat(),
                          "root": "SPXW", "symbol": "x"},
                         {"record": "option_analytics", "iid": iid, "iv": 0.2, "mid": 1, "delta": 0.5, "forward": 6800,
                          "gamma": 0.001, "tau_minutes": 100},
                         {"record": "oi", "iid": iid, "open_interest": 100},
                         {"record": "trade", "iid": iid, "vendor_day_volume": 7}]
        return rows


def test_pull_symbol_band_and_horizon():
    c = FakeClient()
    b = od_near.pull_symbol(c, "SPX", TODAY)
    assert b["spot"] == 6800 and b["expiries"] == 3                  # 120-day expiry left to the nightly full chain
    ks = [r["k"] for r in b["rows"]]
    assert min(ks) >= 6800 * 0.9 and max(ks) <= 6800 * 1.1
    r = b["rows"][0]
    assert r["cOI"] == 100 and r["pV"] == 7 and r["cIV"] == 0.2 and r["exp_t"].endswith("16:00:00")
    assert c.calls == 3


def test_one_pass_keeps_going_when_a_symbol_fails():
    class Half(FakeClient):
        def expirations(self, sym):
            if sym == "QQQ":
                raise RuntimeError("503")
            return super().expirations(sym)

    out = od_near.one_pass(Half(), TODAY, dt.datetime(2026, 12, 14, 10, 0))
    assert out["SPX"]["rows"] and out["QQQ"]["rows"] == [] and "503" in out["QQQ"]["error"]
