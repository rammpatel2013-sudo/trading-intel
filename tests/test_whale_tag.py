"""Stock whale tag (2026-12-14): big for the name, repeated, one side, OI opened."""
from trading_intel.flow.unusual_context import mark_whales, whale_tag

BASE = {"premium_usd": 400_000, "prem_x_name": 0.3, "buy_lots": 900, "sell_lots": 50, "accum_days": 1,
        "oi_read": "opened", "cp": "C", "symbol": "MU", "trade_date": "2026-12-11"}


def test_confirmed_and_pending() -> None:
    assert whale_tag(BASE) == "confirmed"
    assert whale_tag({**BASE, "oi_read": None}) == "pending"
    assert whale_tag({**BASE, "oi_read": "closed"}) is None


def test_gates() -> None:
    assert whale_tag({**BASE, "premium_usd": 200_000}) is None
    assert whale_tag({**BASE, "prem_x_name": 0.05, "pct_name": 3}) is None
    assert whale_tag({**BASE, "buy_lots": 500, "sell_lots": 400}) is None
    assert whale_tag({**BASE, "accum_days": 0}) is None
    assert whale_tag({**BASE, "accum_days": 0}, same_side_lines=2) == "confirmed"


def test_mark_counts_same_side() -> None:
    a = {**BASE, "accum_days": 0}
    b = {**BASE, "accum_days": 0, "cp": "P", "buy_lots": 10, "sell_lots": 800}   # puts sold = bullish too
    rows = [a, b]
    assert mark_whales(rows) == 2 and a["whale"] == "confirmed"
