"""Cross-asset vol board (2026-12-10): realized vol, ranks, pair-average ATM, curves, the per-name read, the page."""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from trading_intel.vol import cross_asset as X
from trading_intel.vol import cross_asset_read as R

DAY = date(2026, 12, 9)
ROOT = Path(__file__).resolve().parents[2]


def _bars(n: int = 400, vol: float = 0.20, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    r = rng.normal(0, vol / math.sqrt(252), n)
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[100.0, c[:-1]]                               # open = prior close: no overnight gap
    h = np.maximum(o, c) * 1.002
    lo = np.minimum(o, c) * 0.998
    d = [DAY - timedelta(days=n - i) for i in range(n)]
    return pd.DataFrame({"date": d, "open": o, "high": h, "low": lo, "close": c})


def test_realized_vol_recovers_true_vol() -> None:
    b = _bars(n=2000, vol=0.25)
    assert X.rv_cc(b["close"], 1500) == pytest.approx(0.25, rel=0.1)
    yz = X.rv_yz(b["open"], b["high"], b["low"], b["close"], 1500)
    assert yz is not None and 0.15 < yz < 0.35
    assert X.rv_blend(b) is not None
    s = X.rv_series(b)
    assert len(s) > 1900 and s.index[-1] == b["date"].iloc[-1]


def test_short_history_gives_none() -> None:
    assert X.rv_cc([100, 101], 21) is None
    assert X.pct([0.1] * 5, 0.2) is None
    assert X.zscore([0.1] * 10, 0.2) is None
    assert X.cone([0.1] * 3) is None


def test_pct_z_cone_signal() -> None:
    h = list(np.linspace(0.10, 0.30, 100))
    assert X.pct(h, 0.30) == 100.0 and X.pct(h, 0.0) == 0.0
    assert X.zscore(h, float(np.mean(h))) == pytest.approx(0.0, abs=1e-9)
    c = X.cone(h)
    assert c["lo"] == pytest.approx(0.10) and c["hi"] == pytest.approx(0.30) and c["p25"] < c["med"] < c["p75"]
    assert X.signal(80, 90) == ("Rich", "r")
    assert X.signal(10, 20) == ("Cheap", "g")
    assert X.signal(85, 5)[0] == "High IV, below RV"
    assert X.signal(50, 50) == ("", "n") and X.signal(None, 50) == ("", "n")
    assert X.bp_vol(0.071, "IEF") == pytest.approx(100.0)
    assert X.bp_vol(0.2, "SPY") is None


def _chain(spot: float = 100.0, iv: float = 0.20, stale: float = 0.0, oi: int = 500) -> pd.DataFrame:
    """Calls / puts on monthly expiries; ``stale`` pushes put IV up and call IV down by the same amount."""
    rows = []
    for dte in (9, 37, 72, 100, 191, 373):
        e = DAY + timedelta(days=dte)
        for k in np.arange(70, 131, 2.5):
            m = math.log(k / spot)
            for cp in ("C", "P"):
                base = iv - 0.25 * m                       # downside skew
                v = base + (stale if cp == "P" else -stale)
                d = 0.5 - m * 4 if cp == "C" else -0.5 - m * 4
                rows.append({"expiry": e, "strike": float(k), "cp": cp, "iv": v,
                             "delta": max(min(d, 0.99), 0.01) if cp == "C" else min(max(d, -0.99), -0.01),
                             "oi": oi, "volume": 10})
    return pd.DataFrame(rows)


def test_pair_average_cancels_stale_prices() -> None:
    clean = X.curve(_chain(), 100.0, DAY)["term"][30]
    stale = X.curve(_chain(stale=0.10), 100.0, DAY)["term"][30]
    assert clean == pytest.approx(0.20, abs=0.005)
    assert stale == pytest.approx(clean, abs=0.005)          # put +10, call -10 -> pair average unchanged


def test_atm_paired_falls_back_to_otm() -> None:
    g = _chain()
    g = g[g["expiry"] == g["expiry"].min()]
    only_otm = g[((g["cp"] == "P") & (g["strike"] <= 100)) | ((g["cp"] == "C") & (g["strike"] >= 100))]
    assert X.atm_paired(only_otm[only_otm["strike"] != 100], 100.0) == pytest.approx(0.20, abs=0.01)


def test_curve_term_and_skew_shape() -> None:
    c = X.curve(_chain(), 100.0, DAY)
    assert set(c["term"]) == set(X.TENORS) and all(v is not None for v in c["term"].values())
    sk = c["skew"]
    assert sk["p10"] > sk["p25"] > sk["atm"] > sk["c25"] > sk["c10"]       # downside skew survives
    assert X.curve(pd.DataFrame(), 100.0, DAY) == {"term": {}, "skew": {}}


def test_thin_expiries_skipped() -> None:
    main = _chain(oi=1000)
    junk = _chain(iv=0.60, oi=1)
    junk["expiry"] = junk["expiry"] + timedelta(days=3)                  # weeklies holding ~0.1% of OI
    assert X.curve(pd.concat([main, junk]), 100.0, DAY)["term"][30] == pytest.approx(0.20, abs=0.01)


def test_correlations_flip_yields() -> None:
    a = _bars(seed=3)
    b = a.copy()
    rets = X.returns({"SPY": a, "IEF": b})
    m = X.corr_matrix(rets, ["SPY", "IEF"])
    assert m[0][0] == 1.0 and m[0][1] == pytest.approx(-1.0)              # same price path, IEF read as the yield
    assert len(X.rolling_corr(rets, "SPY", "IEF")) > 300


def test_spot_vol_beta_sign() -> None:
    px = _bars(n=300, seed=4).set_index("date")["close"]
    vix = 20 - (px.pct_change().fillna(0) * 100 * 1.5).cumsum()
    beta = X.spot_vol_beta(vix, px)
    assert beta.iloc[-1] == pytest.approx(-1.5, abs=0.01)


def _hist(n: int = 300, iv: float = 0.18) -> pd.DataFrame:
    d = [DAY - timedelta(days=n - i) for i in range(n)]
    return pd.DataFrame({"date": d, "iv30": np.linspace(iv - 0.05, iv + 0.05, n), "iv60": iv, "skew25": 0.05})


def test_name_read_and_compass_cols() -> None:
    r = R.name_read("SPY", DAY, _bars(), _hist(), X.curve(_chain(), 100.0, DAY), None, 1e6)
    assert r["iv"] == pytest.approx(0.20, abs=0.01) and r["rv"] is not None
    assert r["iv_pct"] is not None and r["iv_z"] is not None and r["cone"] and r["cone_pos"] is not None
    assert r["ivrv"] == pytest.approx((r["iv"] - r["rv"]) * 100)
    assert r["term"] is not None and r["skew25"] > 0 and not r["thin"]
    cols = R.compass_cols(r)
    from trading_intel.vol.cross_asset_data import XV_COLS
    assert tuple(cols) == XV_COLS
    thin = R.name_read("FXE", DAY, _bars(), None, None, None, 200)
    assert thin["thin"] and thin["iv"] is None and thin["signal"] == ""


def test_cross_checks_band() -> None:
    rows = {"SPY": {"iv": 0.171}, "QQQ": {"iv": 0.40}, "IEF": {"bp": 85.0}}
    m = R.cross_checks(rows, {"vix": 20.7, "vxn": 28.9, "move": 88.7})
    assert m["SPY"]["ok"] and not m["QQQ"]["ok"] and m["IEF"]["ok"]       # ATM sits below VIX by the skew


def test_bottom_line_plain() -> None:
    rows = {s: {"sym": s, "name": X.NAME[s], "group": X.GROUP[s], "iv": 0.17, "rv": 0.27, "ivrv": -10.0,
                "iv_1w": 2.0, "signal": "", "thin": False} for s in ("SPY", "QQQ", "IWM")}
    rows["USO"] = {"sym": "USO", "name": "Oil", "group": "Cross-asset", "signal": "Cheap", "ivrv": -4}
    v, tone, lines = R.bottom_line(rows, {"vix": 20.7, "vix_pct": 82.0, "vix_1w": 2.4})
    assert "less movement" in v and tone == "a"
    assert any("82nd percentile" in s for s in lines) and any("Oil (USO)" in s for s in lines)
    assert R.ordinal(1) == "1st" and R.ordinal(12) == "12th" and R.ordinal(23) == "23rd"


def test_page_renders_without_scripts() -> None:
    from trading_intel.report_pages.cross_asset_vol import render

    rows = {}
    for i, a in enumerate(X.UNIVERSE):
        r = R.name_read(a.sym, DAY, _bars(seed=i + 10), _hist(), X.curve(_chain(), 100.0, DAY), None,
                        1e6 if i % 5 else 100)
        rows[a.sym] = r
    d = {"day": DAY, "rows": rows, "ordered": [rows[s] for s in X.SYMBOLS], "marks": R.cross_checks(rows, {"vix": 21}),
         "gauges": {"vix": 20.7, "vix_pct": 82.0, "vix_1w": 2.4, "move": 88.7}, "vix": {}, "us": {}, "zs": {},
         "corr": {"labels": ["S&P", "10Y"], "matrix": [[1.0, 0.4], [0.4, 1.0]]}, "roll": [],
         "lines": ["One plain line."], "verdict": "Test verdict", "tone": "a", "hist_short": 0, "built": "x"}
    html = render(d)
    assert html.startswith("<!DOCTYPE html>") and "<script" not in html
    for must in ("Test verdict", "Snapshot", "Rich or cheap?", "Vol cone", "Correlations", "FXY", "20.7"):
        assert must in html, must


def test_schema_wiring() -> None:
    """Migration 0104, the ORM columns and the writer agree; the board's three new names are collected."""
    from trading_intel.chain_bank import MACRO_ETFS
    from trading_intel.compass import GRID
    from trading_intel.memory.models_compass import CompassDaily
    from trading_intel.vol.cross_asset_data import XV_COLS

    mig = (ROOT / "alembic" / "versions" / "0104_cross_asset_vol.py").read_text(encoding="utf-8")
    for c in XV_COLS:
        assert f'"{c}"' in mig and c in CompassDaily.__table__.c
    for s in ("FEZ", "EWG", "CPER"):
        assert s in MACRO_ETFS and s in GRID
    assert set(X.SYMBOLS) <= set(MACRO_ETFS)
