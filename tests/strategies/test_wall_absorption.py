"""Absorption at an auction level (2026-12-18 auction-theory version) - synthetic 1-second tapes."""
from datetime import date, datetime, timedelta

from trading_intel.strategies import wall_absorption as wa

DAY = date(2026, 12, 18)
LEVELS = [{"fut": 7200.0, "cash": 7126.0, "label": "Thu 17 Dec value low", "kind": "value"}]


def _normal(vol=3000.0, rng=6.0):
    return {"vol": {k: vol for k in range(9 * 60 + 30, 16 * 60, 15)}, "rng": {k: rng for k in range(570, 960, 15)}}


def _tape(t0, path, vol=20, sell_share=0.8, turn_buy=True):
    """path: list of prices, one per second. Volume ``vol`` per second; at the low rows sellers do ``sell_share``;
    after the low, buyers lead when ``turn_buy``."""
    rows, low_i = [], len(path) - 1 - path[::-1].index(min(path))
    for i, px in enumerate(path):
        after = i > low_i
        b = vol * (0.7 if (after and turn_buy) else (1 - sell_share))
        rows.append({"ts": t0 + timedelta(seconds=i), "last": px, "vol": vol, "buy_vol": b, "sell_vol": vol - b})
    return rows


def _absorb_path():
    down = [7206 - 0.05 * i for i in range(120)]            # 7206 -> 7200
    sit = [7200.0 + (0.25 if i % 3 else 0.0) for i in range(100)]   # stalls at the low with heavy selling
    up = [7200.25 + 0.03 * i for i in range(80)]             # back up 2.4 pts
    return down + sit + up


def _run(rows, levels=LEVELS, normal=None, vol_scale=1.0):
    det = wa.Detector("ES", normal=normal or _normal())
    evs = []
    for r in rows:
        r["vol"] *= vol_scale
        r["buy_vol"] *= vol_scale
        r["sell_vol"] *= vol_scale
    for k in range(60, len(rows), 5):
        evs += det.step(rows[: k + 1], rows[k]["ts"], levels)
    return det, evs


def test_absorption_at_a_value_low_alerts_once():
    rows = _tape(datetime(2026, 12, 18, 11, 0), _absorb_path())
    det, evs = _run(rows)
    conf = [e for e in evs if e["kind"] == "confirmed"]
    assert len(conf) == 1
    e = conf[0]
    assert e["side"] == "low" and e["wall"] == 7200.0 and e["label"] == "Thu 17 Dec value low"
    assert e["vol_x"] >= 1.5 and e["share"] >= 0.6 and e["range_x"] <= 1.2 and e["invalid"] == 7199.0
    assert "trapped" in wa.alert_text(e, "SPX") and "value low" in wa.alert_text(e, "SPX")


def test_no_effort_no_alert():
    rows = _tape(datetime(2026, 12, 18, 11, 0), _absorb_path())
    _, evs = _run(rows, vol_scale=0.5)          # 5-min volume ~0.6x normal
    assert evs == []


def test_away_from_any_level_no_alert():
    rows = _tape(datetime(2026, 12, 18, 11, 0), _absorb_path())
    _, evs = _run(rows, levels=[{"fut": 7150.0, "cash": 7076.0, "label": "far", "kind": "value"}])
    assert evs == []


def test_no_turn_no_alert():
    rows = _tape(datetime(2026, 12, 18, 11, 0), _absorb_path(), turn_buy=False)
    _, evs = _run(rows)
    assert evs == []


def test_two_closes_through_the_level_fail():
    t0 = datetime(2026, 12, 18, 11, 0)
    rows = _tape(t0, _absorb_path())
    more = [7202.0] * 60 + [7197.0 - 0.01 * i for i in range(700)]
    rows += [{"ts": rows[-1]["ts"] + timedelta(seconds=i + 1), "last": px, "vol": 20, "buy_vol": 8, "sell_vol": 12}
             for i, px in enumerate(more)]
    det, evs = _run(rows)
    kinds = [e["kind"] for e in evs]
    assert kinds[0] == "confirmed" and "failed" in kinds
    f = next(e for e in evs if e["kind"] == "failed")
    assert "FAILED" in wa.alert_text(f, "SPX")


def test_restart_does_not_resend():
    rows = _tape(datetime(2026, 12, 18, 11, 0), _absorb_path())
    det, evs = _run(rows)
    again = wa.Detector("ES", normal=_normal())
    again.seen = wa.seen_from_rows([wa.jsonable(e) for e in evs])
    out = []
    for k in range(60, len(rows), 5):
        out += again.step(rows[: k + 1], rows[k]["ts"], LEVELS)
    assert out == []


def test_outside_cash_session_quiet():
    rows = _tape(datetime(2026, 12, 18, 8, 50), _absorb_path())
    _, evs = _run(rows)
    assert evs == []


def test_levels_from_read_keeps_value_area_levels_only():
    read = {"built": "2026-12-18T08:10", "markets": {"ES": {"ladder": [
        {"fut": 7383.75, "cash": 7309.9, "kind": "reference", "label": "Overnight high"},
        {"fut": 7373.75, "cash": 7300.0, "kind": "options", "label": "Max pain, front expiry"},
        {"fut": 7355.0, "cash": 7281.2, "kind": "last", "label": "Last"},
        {"fut": 7273.75, "cash": 7200.0, "kind": "options", "label": "Pin, book scope; Call wall"},
        {"fut": 7271.0, "cash": 7197.2, "kind": "value", "label": "Thu 17 Dec value high"},
        {"fut": 7242.75, "cash": 7168.8, "kind": "options", "label": "Desk gamma flip, book scope"},
        {"fut": 7089.25, "cash": 7015.4, "kind": "unfilled", "label": "Unfilled gap"}]}}}
    lv = wa.levels_from_read(read, "ES", DAY)
    assert [x["fut"] for x in lv] == [7271.0]            # value-area levels only (12/18 replay)
    assert lv[0]["label"] == "Thu 17 Dec value high"
    assert wa.levels_from_read(read, "ES", date(2026, 12, 21)) == []


def test_normal_5m_from_15m_bars():
    bars = []
    for d in range(1, 8):
        for k in range(26):
            t = datetime(2026, 12, d, 9, 30) + timedelta(minutes=15 * k)
            bars.append({"ts": t, "volume": 9000.0, "high": 10.0, "low": 0.0})
    n = wa.normal_5m(bars, DAY)
    assert n["days"] == 7 and n["vol"][570] == 3000.0 and round(n["rng"][570], 2) == 5.77


def test_share_threshold_is_55pct():
    """2026-12-18 night (Mithil 'yes'): the hitting side needs 55% at the extreme, no longer 60%."""
    assert wa.PARAMS["ES"].min_share == 0.55 and wa.PARAMS["NQ"].min_share == 0.55
    t0 = datetime(2026, 12, 18, 11, 0)
    _, evs = _run(_tape(t0, _absorb_path(), sell_share=0.58))     # 58% sellers: alerts now
    assert [e["kind"] for e in evs] == ["confirmed"]
    _, evs = _run(_tape(t0, _absorb_path(), sell_share=0.52))     # 52%: still no alert
    assert evs == []
