"""Fixed-strike / 25-delta 30-day surface (2026-12-19, bottom watch). Synthetic smiles with known vols."""
from __future__ import annotations

from datetime import date

import numpy as np

from trading_intel.market.clean_book import b76
from trading_intel.vol import fixed_strike_surface as fss

DAY = date(2026, 12, 1)


def smile(x: float) -> float:
    """Known vol by log-moneyness: 18% ATM, puts richer."""
    return 0.18 - 0.35 * x + 0.8 * x * x


def chain(expiry: date, spot: float = 7000.0, fwd: float | None = None) -> list[dict]:
    t = ((expiry - DAY).days - 0.3) / 365
    fwd = fwd or spot * 1.002
    rows = []
    for k in np.arange(5500, 7800, 25.0):
        s = smile(float(np.log(k / fwd)))
        for cp in ("C", "P"):
            p = b76(fwd, np.array([k]), np.array([s]), t, np.array([cp == "C"]))
            rows.append({"cp": cp, "strike": float(k), "close": float(p[0]), "volume": 10, "day": DAY})
    return rows


def test_surface_recovers_known_vols():
    e = date(2026, 12, 31)
    s = fss.expiry_surface(chain(e), 7000.0, e, DAY)
    assert s is not None
    assert abs(s["fwd"] - 7014.0) < 1.0                  # parity forward
    assert abs(s["atm"] - 0.18) < 0.002
    assert s["p25"] > s["atm"] > s["c25"]                # put skew
    assert s["p10"] > s["p25"]


def test_cm30_and_fixed_strike():
    e1, e2 = date(2026, 12, 18), date(2027, 1, 15)
    surfs = [fss.expiry_surface(chain(e), 7000.0, e, DAY) for e in (e1, e2)]
    c = fss.cm30(surfs)
    assert c["expiries"] == [e1.isoformat(), e2.isoformat()]
    assert abs(c["atm"] - 0.18) < 0.003                  # same smile both expiries -> same 30-day vol
    assert abs(fss.fixed_strike_iv(surfs, 7014.0) - c["atm"]) < 0.003
    assert fss.fixed_strike_iv(surfs, 6500.0) > c["atm"]
    assert fss.fixed_strike_iv(surfs, 1000.0) is None    # off the smile


def test_skips_untraded_and_out_of_range():
    e = date(2026, 12, 31)
    rows = [dict(r, volume=0) for r in chain(e)]
    assert fss.expiry_surface(rows, 7000.0, e, DAY) is None
    assert fss.expiry_surface(chain(date(2027, 6, 18)), 7000.0, date(2027, 6, 18), DAY) is None   # > 70 days
    assert fss.cm30([]) is None


def test_daily_cm_groups_by_day():
    e1, e2 = date(2026, 12, 18), date(2027, 1, 15)
    out = fss.daily_cm({e1: chain(e1), e2: chain(e2)}, {DAY: 7000.0})
    assert list(out) == [DAY] and len(out[DAY]["surfs"]) == 2
