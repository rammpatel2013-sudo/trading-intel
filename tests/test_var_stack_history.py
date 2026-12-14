"""var_stack_history (2026-12-14): share = VIX^2/VIXEQ^2, zones from the trailing year, COR1M-over-COR3M shading."""
from datetime import date, timedelta

from trading_intel.vol.var_stack_history import build_from_rows, zone


def test_share_and_zones() -> None:
    d0 = date(2026, 1, 1)
    rows, vix = [], {}
    for i in range(300):
        d = d0 + timedelta(days=i)
        rows.append((d, 40.0, 30.0, 20.0 + (3 if i == 299 else 0), 20.0))
        vix[d] = 10.0 + (i % 10)  # share 6.25% .. 22.6%
    o = build_from_rows(rows, vix)
    last = o["series"][-1]
    assert abs(last["share"] - 100 * 19 * 19 / 1600) < 0.01
    assert last["gap"] is True and o["series"][-2]["gap"] is False
    assert o["normal"] < o["stress"]
    assert last["zone"] == "stress"
    assert zone(1.0, 19.0, 33.0) == "calm" and zone(20.0, 19.0, 33.0) == "fragile"


def test_skips_missing_vix() -> None:
    o = build_from_rows([(date(2026, 1, 2), 40.0, 30.0, None, None)], {})
    assert o["series"] == [] and o["asof"] is None
