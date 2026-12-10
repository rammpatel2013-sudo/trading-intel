"""get_live_gex / get_intraday_flow / get_vol_drift read the cockpit's live.json (2026-12-10)."""
import math
from datetime import date

from trading_intel.mcp import exposure_tools as ext
from trading_intel.mcp import extra_tools as et
from trading_intel.mcp import live_readers as lr

DAY = date(2026, 12, 10)


def _row(k, c_oi, p_oi, cv=100, pv=50):
    return {"k": k, "gex": (c_oi - p_oi) / 1e4, "cGEX": c_oi / 1e4, "pGEX": p_oi / 1e4,
            "cV": cv, "pV": pv, "gexV": (cv - pv) / 1e4}


def _live(spot=7064.0):
    rows = [_row(k, 3000 if k >= 7065 else 500, 3000 if k < 7065 else 500) for k in range(7040, 7095, 5)]
    rows[[r["k"] for r in rows].index(7090)]["cGEX"] = 9.0
    rows[[r["k"] for r in rows].index(7045)]["pGEX"] = 8.0
    tl = [[f"14:{m:02d}", spot + (m % 3) - 1, 1.0, 1.0] for m in range(0, 30)]
    ser = [[f"14:{m:02d}", -12.0 - m / 100, -19.0, 0.3, -0.1, 0.0, 1000.0 + m, 2000.0 + m, 23.4] for m in range(0, 30)]
    return {"ts": "2026-12-10T14:29:05", "SPX": {"spot": spot, "iv": 0.3876, "exp": "2026-12-10", "rows": rows,
                                                  "tl": tl, "ser": ser}}


def _bars(n=60, start=7258.0, wiggle=2.0):
    out = [{"t": "2026-12-09 15:59", "c": 7257.0}]                 # yesterday's bar - must be ignored
    for i in range(n):
        h, m = divmod(9 * 60 + 30 + i, 60)
        out.append({"t": f"2026-12-10 {h:02d}:{m:02d}", "c": start + (wiggle if i % 2 else -wiggle)})
    return out


def test_live_gex_strikes_walls_and_old_fields():
    out = lr.live_gex_from(_live(), "spx")
    assert out["found"] and out["symbol"] == "SPX" and out["spot"] == 7064.0
    assert out["call_wall"] == 7090 and out["put_wall"] == 7045
    first = out["by_strike"][0]
    assert first["strike"] == 7040 and first["net_gex"] < 0 and first["put_gex"] < 0   # puts below spot
    assert out["count"] == len(out["by_strike"]) == 11
    assert math.isclose(out["net_gex_total"], sum(x["net_gex"] for x in out["by_strike"]), abs_tol=1e-3)


def test_live_gex_symbol_not_on_map_and_empty_file():
    out = lr.live_gex_from(_live(), "NVDA")
    assert out["found"] is False and "SPX, SPY, QQQ" in out["reason"] and out["by_strike"] == []
    assert lr.live_gex_from({"ts": "x"}, "SPX")["found"] is False


def test_intraday_flow_series_joins_spot_and_by_strike():
    out = lr.intraday_flow_from(_live(), "SPX")
    assert out["found"] and len(out["series"]) == 30 and out["window"] == "14:00-14:29"
    s0 = out["series"][0]
    assert s0["spot"] == 7063.0 and s0["net_gex_bn"] == -12.0 and s0["straddle"] == 23.4 and s0["puts_traded"] == 2000.0
    b = out["by_strike"][0]
    assert b["volume"] == 150 and b["call_volume"] == 100 and b["put_volume"] == 50


def test_vol_drift_uses_todays_bars_only():
    out = lr.vol_drift_from(_live(), "SPX", _bars(), DAY)
    assert out["found"] and out["window"] == "session" and out["n_ticks"] == 59
    assert out["atm_iv_0dte"] == 0.3876 and out["intraday_rv_annualized"] > 0
    assert out["drift_label"] in {"tape hotter than priced", "tape cooler than priced", "in line"}
    calm = lr.vol_drift_from(_live(), "SPX", _bars(wiggle=0.05), DAY)
    assert calm["drift_label"] == "tape cooler than priced" and "0DTE options price 39%" in calm["plain"]


def test_vol_drift_falls_back_to_cockpit_path():
    out = lr.vol_drift_from(_live(), "SPX", [], DAY)
    assert out["found"] and out["window"] == "14:00-14:29" and "last 2 hours" in out["rv_source"]
    assert lr.vol_drift_from({"ts": "x", "SPX": {"spot": 1, "rows": [{"k": 1}], "tl": []}}, "SPX", [], DAY)["found"] is False


def test_tool_wrappers_take_the_live_file(monkeypatch):
    live = _live()
    assert et.get_live_gex(None, "SPX", live=live)["found"]
    assert et.get_intraday_flow(None, "SPX", live=live)["found"]
    monkeypatch.setattr(ext, "eastern_now", lambda: __import__("datetime").datetime(2026, 12, 10, 14, 30))
    out = ext.get_vol_drift(None, "SPX", live=live, bars=_bars())
    assert out["found"] and out["day"] == "2026-12-10"
    assert ext.get_vol_drift(None, "SPX", as_of=date(2026, 12, 9), live=live, bars=[])["found"] is False


def test_wrappers_report_unreachable_cockpit(monkeypatch):
    monkeypatch.setattr(lr, "load_live", lambda settings=None: (None, "lan: ConnectError"))
    for out in (et.get_live_gex(None, "SPX"), et.get_intraday_flow(None, "SPX"), ext.get_vol_drift(None, "SPX")):
        assert out["found"] is False and "cockpit not reachable" in out["reason"]
