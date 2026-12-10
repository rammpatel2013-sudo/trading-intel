"""Tests for the market repair checklist (heal_check, pure) + its safety-page block - 2026-12-10."""
from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path

from trading_intel.market import heal_check as hc


def _days(n: int) -> list[str]:
    d0 = date(2026, 1, 2)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def _series(vals: list[float]) -> list[tuple[str, float]]:
    return list(zip(_days(len(vals)), vals, strict=True))


def test_cross_price_puts_lines_together():
    e10, e21 = 100.0, 102.0
    p = hc.cross_price(e10, e21)
    n10 = e10 + 2 / 11 * (p - e10)
    n21 = e21 + 2 / 22 * (p - e21)
    assert abs(n10 - n21) < 1e-9


def test_days_to_cross_flat_price():
    # price above both lines with the 10 under the 21 -> crosses in a finite number of days
    assert hc.days_to_cross(273.60, 270.51, 272.59) == 11
    # price under the 21-day line -> never at a flat price
    assert hc.days_to_cross(7345.91, 7287.89, 7380.50) is None


def test_mcclellan_all_up_is_positive():
    ad = [(d, 80, 20) for d in _days(60)]
    out = hc.mcclellan(ad)
    assert len(out) == 60 and out[-1][2] >= 0


def test_daily_counts_stockbee_and_highs():
    days = _days(300)
    up = [(d, 100 + i, 99 + i, 100 + i, 1000 + i) for i, d in enumerate(days)]  # steady rise, volume up
    jump = list(up)
    jump[-1] = (days[-1], 650.0, 500.0, 600.0, 9999)  # +50% day -> 4% up, 25% month, new high
    c = hc.daily_counts({"A": up, "B": jump}, days[-3:])
    t = c[days[-1]]
    assert t["n"] == 2 and t["up4"] == 1 and t["dn4"] == 0
    assert t["nh"] == 2 and t["nl"] == 0
    assert t["upm"] == 1


def test_build_marks_stale_rows_and_counts():
    n = 120
    rise = [100 + i * 0.5 for i in range(n)]
    fall = [200 - i * 0.5 for i in range(n)]
    idx = {s: _series(rise) for s in ("SPX", "IXIC", "IWM", "NYA", "RSP", "SMH", "SPY")}
    idx["SMH"] = _series(fall)
    vol = {"VIX": _series([20 - i * 0.05 for i in range(n)]), "VIX3M": _series([22.0] * n),
           "VXN": _series([25.0] * (n - 1) + [40.0]), "RVX": _series([22.0] * 60)}  # RVX ends early -> stale
    sb = {d: {"n": 1500, "up4": 30, "dn4": 10, "upq": 50, "dnq": 20, "upm": 5, "dnm": 15, "nh": 60, "nl": 20}
          for d in _days(n)[-15:]}
    nasi = [(d, 1.0, float(i)) for i, d in enumerate(_days(n))]
    b = hc.build({"idx": idx, "vol": vol, "sb": sb, "nymo": [(_days(n)[-2], -3.0), (_days(n)[-1], 5.0)],
                  "nasi": nasi, "ref_date": _days(n)[-1]})
    names = {r["name"]: r for r in b["rows"]}
    assert len(b["rows"]) == 16
    assert names["S&P 500: 10-day above 21-day"]["ok"] is True
    assert names["Semis beating the S&P (SMH/SPY lines rising)"]["ok"] is False
    assert names["VXN below its 50-day average"]["ok"] is False
    assert "drop" in names["VXN below its 50-day average"]["need"]
    assert names["RVX below its 50-day average"]["stale"] is True
    assert "RVX below its 50-day average" in b["stale"]
    sbr = names["Stockbee: no red columns (S&P 1500)"]
    assert sbr["ok"] is False and "25% month" in sbr["val"]
    assert names["NYMO > 0 (our S&P 500 McClellan)"]["arrow"] == "up"
    assert b["four_index"] == 4
    assert b["n"] == 15 and 0 < b["pass"] < b["n"]


def test_build_with_nothing_does_not_crash():
    b = hc.build({})
    assert b["color"] == "n" and b["n"] == 0 and len(b["rows"]) == 16


def test_page_renders_block():
    spec = importlib.util.spec_from_file_location("sp", Path(__file__).resolve().parents[2] / "scripts" / "safety_page.py")
    sp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sp)
    n = 60
    hb = hc.build({"idx": {"SPX": _series([100 + i for i in range(n)])}, "ref_date": _days(n)[-1]})
    h = sp.heal_html(hb)
    assert "Market repair checklist" in h and "PASS" in h and "NO DATA" in h
    assert sp.heal_html(None) == ""
