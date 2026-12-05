"""Batch-2 report pages in the standard look (2026-12-04): each renders from small data, no scripts, key numbers in."""

from __future__ import annotations

from datetime import date, timedelta

from trading_intel.market.gex_transition import TransitionResult, TransitionRow
from trading_intel.market.skew_vanna import SkewPoint, VannaRead
from trading_intel.market.vol_surface_cm import SurfaceView
from trading_intel.report_pages import (
    breadth,
    gex_transition,
    letf_flow,
    put_buy,
    skew_vanna,
    tenor_gamma,
    vol_board,
    vol_read,
    vol_regime,
    vol_surface,
)

D0 = date(2026, 11, 2)


def _ok(html: str, *must: str) -> None:
    assert "<script" not in html and html.startswith("<!DOCTYPE html>")
    for m in must:
        assert m in html, m


def test_breadth() -> None:
    rows = [(D0 + timedelta(days=i), 300, 200, 100, 1000 + i * 10, 20, 3, 64, 61, 13.0, 7000 + i, "none")
            for i in range(10)]
    _ok(breadth.render({"rows": rows, "small": {}}), "Broad participation: 64%", "20 / 3")


def test_put_buy() -> None:
    rows = [{"date": f"2026-11-{10 + i:02d}", "spot": 7000.0 + i, "rr": 0.05, "cvx_prem": 0.5, "tape": 0.52,
             "tape_n": 1200, "z_cvx": 0.8 if i == 9 else None, "d_rr": 0.01, "agree": True} for i in range(10)]
    _ok(put_buy.render(rows, lambda r: "Customers bought more. Put skew steepened with the buying."),
        "Customers bought more OTM puts than usual", "1,200 prints", "Put skew steepened with the buying")


def test_letf_empty_and_full() -> None:
    _ok(letf_flow.render({"days": [], "rebalance": {}, "as_of": D0}), "No share-count data")
    html = letf_flow.render({"days": [("2026-11-10", 5e7, -1e7)], "rebalance": {"QQQ": 2e8}, "as_of": D0})
    _ok(html, "leaning bull", "buy $200M")


def test_vol_read() -> None:
    vr = {"found": True, "as_of": "2026-12-03", "n_sessions": 114,
          "verdict": {"band": "Mixed", "score": -1, "of": 8, "text": "Hands-off."},
          "fear_release": {"line": "Fear release: none."},
          "checks": [{"name": "Skew gate", "value": "RR 91th pct", "score": -1, "verdict": "NO THETA", "line": "x"}],
          "info": [{"name": "Daily breakeven", "value": "0.83%", "score": None, "verdict": "-", "line": "y"}]}
    _ok(vol_read.render(vr), "Mixed · Hands-off.", "Skew gate: NO THETA", "Daily breakeven")


def test_tenor_gamma() -> None:
    curve = [-10.0, -5.0, 0.0, 5.0]
    b = {"curve": curve, "at_spot": -2.0, "zero_cross": 7400.0, "share_pct": 50.0}
    obj = {"asof": "2026-12-04", "spot": 7350.0, "buckets": [{"key": "1d", "label": "1 day"}],
           "gamma": {"units": "$bn", "grid": [7300.0, 7350.0, 7400.0, 7450.0], "buckets": {"1d": b},
                     "total": {"curve": curve, "at_spot": -2.0, "zero_cross": 7400.0}},
           "vega": {"buckets": {"1d": {"naive": -5.0, "short_all": -9.0}}}, "read": ["line one"]}
    _ok(tenor_gamma.render(obj), "Dealers short gamma at spot", "7,400", "all-short -9")


def test_gex_transition() -> None:
    rows = [TransitionRow(date=D0 + timedelta(days=i), net_gex=100.0 - i, d_gex_z=-0.2, atm_iv=14.0, d_iv_pt=0.1,
                          spot=7000.0, flip=6950.0) for i in range(5)]
    _ok(gex_transition.render(TransitionResult(rows=rows, mu=0.0, sigma=10.0, n_changes=4)), "Nothing firing")


def test_skew_vanna() -> None:
    s = [SkewPoint(d=D0 + timedelta(days=i), spot=7000.0 + i, atm=0.13, put25=0.16, call25=0.11) for i in range(6)]
    vr = VannaRead(grid=[6900.0, 7000.0, 7100.0], now=[1.0, 2.0, 3.0], before=None, spot=7000.0,
                   as_of_now="2026-12-04", as_of_before=None, at_spot_now=2.0)
    data = {"series": s, "read": {"label": "skew-steady", "norm_skew": 0.38, "pctile": 0.5, "n": 6},
            "smile_now": [], "smile_prev": [], "vanna": vr}
    _ok(skew_vanna.render(data), "Skew steady", "0.380", "none in range")


def test_vol_regime() -> None:
    skew = [{"date": f"2026-11-{10 + i:02d}", "spx_rr_25d_30d": 0.07, "spx_rr_pctile_252d": 0.91, "cor1m": 11.0,
             "cboe_skew": 139.0} for i in range(5)]
    vix = [{"date": f"2026-11-{10 + i:02d}", "vix": 18.5, "vrp": -13.7, "vix9d": 18.0, "vix3m": 20.3}
           for i in range(5)]
    _ok(vol_regime.render({"skew": skew, "vix": vix, "iv_rows": [], "iv_latest": []}),
        "Puts expensive - skew 91th percentile", "Options cheap vs realized moves")


def test_vol_surface() -> None:
    iv = {(r, d, s): 15.0 + d / 10 for r in (14, 30) for d in (10.0, 25.0, 50.0) for s in ("put", "call")}
    v = SurfaceView(rungs=[7, 14, 30], deltas=[10.0, 25.0, 50.0], iv_now=iv, iv_chg={k: -1.0 for k in iv},
                    atm_now={14: 15.0, 30: 14.0}, atm_prior={14: 20.0, 30: 19.0}, spot_now=7400.0, spot_prior=7200.0,
                    ts_now="2026-12-03", ts_prior="2026-11-25", read_label="rally-unconfirmed",
                    read_text="Spot up but vol flat. More.", bad_rungs=[7],
                    split={30: {"total": -5.0, "slide": -2.0, "lift": -3.0, "regime": "relief"}})
    html = vol_surface.render(v)
    _ok(html, "Rally unconfirmed", "curve -3.0 · slide -2.0 · relief", "7d today")
    assert ">7d<" not in html  # broken horizon left out of the grids


def test_vol_board() -> None:
    d = {"symbol": "SPY", "spot": 729.76, "ref": "2026-12-04", "exp": "2026-12-31", "strike": 730.0,
         "dates": [f"2026-11-{10 + i:02d}" for i in range(5)], "fs_iv": [16.0, 16.5, 17.0, 16.2, 16.1],
         "spot_cum": [0.0, 0.5, -0.5, 1.0, 0.8], "skew30": [5.0, 6.0, None, 7.0, 6.5],
         "smile": [(700.0, 20.0), (730.0, 15.0), (760.0, 14.0)], "hist_pts": [(725.0, 16.0, 0), (730.0, 15.5, 1)],
         "implied": 0.03, "implied_r2": 0.5, "realized": -0.8, "realized_r2": 0.7, "lam": -27.0, "min_r2": 0.15,
         "cur": {30: 0.157}, "qs": {30: {"lo": 12.0, "q1": 14.0, "med": 15.0, "q3": 17.0, "hi": 27.0, "n": 240}},
         "tenors": [30], "headline": "SMILE OVERSTATES THE VOL RESPONSE", "narrative": "Sticky strike.",
         "span": "2025-10-30 → 2026-12-04"}
    _ok(vol_board.render(d), "Smile overstates the vol response", "729.76", "IV30", "15.7")
