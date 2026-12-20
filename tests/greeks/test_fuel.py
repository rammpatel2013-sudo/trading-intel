"""Tests for trading_intel.greeks.fuel + the Fuel tab wiring (2026-12-20)."""

import datetime as dt
import json
from pathlib import Path

from trading_intel.greeks import fuel as F  # noqa: N812

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures"
DAY = dt.date(2026, 12, 17)


def _legs(iv_c, iv_p, exp=dt.date(2027, 1, 15)):
    return [
        {"e": exp, "fam": "PM", "k": 7300.0, "cOI": 1000, "pOI": 0, "cIV": iv_c, "pIV": None},
        {"e": exp, "fam": "PM", "k": 7000.0, "cOI": 0, "pOI": 1000, "cIV": None, "pIV": iv_p},
    ]


def test_vol_drop_means_dealers_bought():
    base = F.ivs(_legs(0.20, 0.22), DAY)
    up = F.vol_fuel(_legs(0.18, 0.20), base, 7150.0, DAY)
    down = F.vol_fuel(_legs(0.22, 0.24), base, 7150.0, DAY)
    assert up > 0 > down


def test_expiring_within_two_days_keeps_base_iv():
    exp = DAY + dt.timedelta(days=1)
    base = F.ivs(_legs(0.20, 0.22, exp), DAY)
    assert F.vol_fuel(_legs(0.10, 0.12, exp), base, 7150.0, DAY) == 0


def test_no_base_no_fuel():
    assert F.vol_fuel(_legs(0.2, 0.2), {}, 7150.0, DAY) is None


def _pts(name):
    return json.loads((FIX / name).read_text())["points"]


def _at(pts, t):
    i = [p["t"] for p in pts].index(t)
    return F.judge(pts, i)


def test_thursday_up_page_stall_not_drop():
    pts = _pts("fuel_20261217.json")
    j = _at(pts, "13:30")
    assert (
        j["mode"] == "up"
        and j["h1"] == "Climb"
        and j["v1"] in ("Slowing", "Stalled")
        and j["v2"] == "Low"
    )
    assert j["tiles"]["gap"] == "r"  # price caught the flat line
    assert _at(pts, "10:30")["v1"] == "Climbing"


def test_tuesday_down_page():
    pts = _pts("fuel_20261215.json")
    j = _at(pts, "12:30")
    assert (
        j["mode"] == "down"
        and j["h1"] == "Drop"
        and j["v1"] == "Falling"
        and j["h2"] == "Bounce chance"
    )
    assert j["tiles"]["calls"] == "r"  # calls above under the normal 47%


def test_headline_plain():
    pts = _pts("fuel_20261217.json")
    i = [p["t"] for p in pts].index("13:30")
    h = F.headline(F.judge(pts, i), pts[i])
    assert "stall" in h and h.endswith(".")
    assert F.headline({"mode": None}, {}).startswith("Waiting")


def test_track_due_add_roundtrip():
    tr = F.FuelTrack()
    tr.reset(DAY)
    t945 = dt.datetime(2026, 12, 17, 9, 45)
    assert tr.due(t945) and not tr.due(t945.replace(minute=46))
    tr.add(t945, 7100.0, 7130.0, _legs(0.20, 0.22), {"ca": 48.0, "pb": 47.5})
    assert tr.base and tr.base_at == "09:45" and not tr.due(t945)
    tr.add(t945.replace(minute=50), 7110.0, 7135.0, _legs(0.19, 0.21), {"ca": 48.2, "pb": 47.4})
    out = tr.to_json(t945.replace(minute=50), {"bottom_watch": None})
    assert (
        out["points"][-1]["fuel"] > 0
        and out["read"]["mode"] == "up"
        and out["status"].startswith("on test")
    )
    tr2 = F.FuelTrack()
    tr2.load(json.loads(json.dumps(out, default=str)), DAY)
    assert tr2.base == tr.base and len(tr2.points) == 2
    tr3 = F.FuelTrack()
    tr3.load(out, DAY + dt.timedelta(days=1))
    assert not tr3.points


def test_vanna_ending_share():
    legs = [
        *_legs(0.2, 0.22, dt.date(2027, 1, 15)),
        {
            "e": dt.date(2027, 1, 20),
            "fam": "PM",
            "k": 7300.0,
            "cOI": 1000,
            "pOI": 0,
            "cIV": 0.2,
            "pIV": None,
        },
    ]
    r = F.vanna_ending(legs, 7150.0, dt.date(2026, 12, 21))
    assert r["by"] == "2027-01-15" and 0 < r["share"] < 100


def test_page_and_cockpit_wiring():
    page = (ROOT / "scripts" / "cvxmap" / "fuel_page.html").read_text(encoding="utf-8")
    assert "fuel.json" in page and "strip" in page
    ck = (ROOT / "scripts" / "cvxmap" / "cvx_cockpit.html").read_text(encoding="utf-8")
    assert 'data-tab="fuel"' in ck and 'id="tabFuel"' in ck and 'id="h-fuel"' in ck
    assert "fuel.html?strip=1" in ck and '"fuel","read"' in ck
    sd = (ROOT / "scripts" / "cvxmap" / "sd_live.py").read_text(encoding="utf-8")
    assert "fuel_live.step" in sd
