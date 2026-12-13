# ruff: noqa: N812  (house style: L / V / W / DV module aliases)
"""2026-12-13 VIX tab "Dealer vega": the live number in vix_map / wide_feed is the shared dealer_vega() on the
minute's own forwards (one calculation for live and nightly)."""

import datetime
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import cvx_live as L
import vix_map as V

from trading_intel.vol import vix_dealer_vega as DV

from .test_vix_map import make_vix_rec


def test_column_carries_dealer_vega_from_the_shared_function():
    rec = make_vix_rec()
    now = datetime.datetime.fromisoformat(rec["ts"])
    dv = L.decode(rec)["VIX"]
    ex = V.expiries(dv, now)
    col = V.column(dv, now, V.grid_for(17.2), ex)
    want = DV.dealer_vega(ex)
    assert col["vg"] == pytest.approx(want["net"] / 1e6, abs=1e-3)
    assert want["calls"] > 0 and want["puts"] > 0 and len(want["by_exp"]) == 3


def test_live_vega_file_payload_and_series():
    rec = make_vix_rec()
    dv = L.decode(rec)["VIX"]
    vd = V.VixDay("20261106")
    assert vd.live_vega() is None
    for hm in ("09:31", "09:35", "09:37"):
        assert vd.feed(dv, datetime.datetime.fromisoformat("2026-11-06T" + hm))
    lv = vd.live_vega()
    assert lv["day"] == "2026-11-06" and lv["t"] == "09:37" and lv["vix"] == 17.2
    assert [p[0] for p in lv["series"]] == ["09:31", "09:35", "09:37"]          # stored columns + the newest minute
    assert lv["series"][-1][1] == pytest.approx(lv["net"] / 1e6, abs=1e-3) and lv["net"] < 0
    assert [e["e"] for e in lv["by_exp"]] == [e["e"] for e in vd.payload()["exps"]]
    json.dumps(lv)                                                                # the file is plain JSON


def test_wide_feed_writes_the_live_file_only_for_today(tmp_path, monkeypatch):
    import wide_feed as W

    monkeypatch.setattr(W, "DATA", str(tmp_path))
    rec = make_vix_rec()
    dv = L.decode(rec)["VIX"]

    obj = W.Day.__new__(W.Day)                 # only the attributes write() touches
    obj.dirty, obj.sf_dirty, obj.slots, obj.sframes = False, False, {}, {}
    obj.ymd = "20261106"
    obj.vix = V.VixDay("20261106")
    obj.vix.feed(dv, datetime.datetime(2026, 11, 6, 10, 35))
    monkeypatch.setattr(L, "now_et", lambda: datetime.datetime(2026, 11, 6, 10, 36))
    obj.write()
    assert json.loads((tmp_path / "vix_dvega_live.json").read_text())["t"] == "10:35"
    # a replayed old day writes its vixmap file but never the live file
    (tmp_path / "vix_dvega_live.json").unlink()
    obj.vix.feed(dv, datetime.datetime(2026, 11, 6, 10, 40))
    monkeypatch.setattr(L, "now_et", lambda: datetime.datetime(2026, 11, 9, 10, 0))
    obj.write()
    assert (tmp_path / "vixmap_20261106.json").exists() and not (tmp_path / "vix_dvega_live.json").exists()
