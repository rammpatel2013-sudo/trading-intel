"""monday1 #22 (2026-11-25): CTA trend model with per-window flip levels (McElligott gap G2)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from trading_intel.flows import cta


def _trend(n: int, start: float = 6000.0, step: float = 0.001, wiggle: float = 0.004) -> list[float]:
    out, p = [], start
    for i in range(n):
        p *= 1.0 + step + (wiggle if i % 2 else -wiggle)
        out.append(p)
    return out


def test_flip_level_is_the_close_the_next_return_is_measured_from() -> None:
    c = _trend(300)
    fl = {f["window"]: f for f in cta.flip_levels(c)}
    assert fl["12m"]["flip"] == c[-252] and fl["1m"]["flip"] == c[-21]
    # a next close exactly one tick above / below the 12m flip changes only that window's sign
    up = {s["window"]: s["sign"] for s in cta.window_signals(c, fl["12m"]["flip"] * 1.0001)}
    dn = {s["window"]: s["sign"] for s in cta.window_signals(c, fl["12m"]["flip"] * 0.9999)}
    assert up["12m"] == 1 and dn["12m"] == -1


def test_uptrend_is_long_and_shocks_are_monotone() -> None:
    m = cta.model(_trend(300), aum_usd=300e9)
    assert m["complete"] and m["regime"] == "long" and m["score"] > 0.2 and m["position_usd"] > 0
    flows = [r["flow_usd"] for r in m["shock_table"]]
    assert flows == sorted(flows)                       # bigger up move -> more buying
    assert next(r for r in m["shock_table"] if r["move_pct"] == 0.0)["flow_usd"] == pytest.approx(0, abs=5e9)


def test_downtrend_is_short_and_twelve_month_weight() -> None:
    m = cta.model(_trend(300, step=-0.001))
    assert m["regime"] == "short" and m["score"] < -0.2
    assert dict(zip(cta.WINDOWS, cta.WEIGHTS))[252] == 0.46 and sum(cta.WEIGHTS) == pytest.approx(1.0)


def test_short_history_is_flagged_incomplete() -> None:
    m = cta.model(_trend(100))
    assert m is not None and not m["complete"] and {w["window"] for w in m["windows"]} == {"1m", "3m"}
    assert cta.model(_trend(30)) is None


def test_mcp_tool_and_systematic_flow_carry_the_model() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from trading_intel.mcp import em_tools as em
    from trading_intel.memory.models import Base, QuoteDaily

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables["quotes_daily"]])
    s = sessionmaker(bind=eng)()
    d0 = date(2025, 9, 1)
    for i, px in enumerate(_trend(300)):
        s.add(QuoteDaily(symbol="SPX", date=d0 + timedelta(days=i), open=px, high=px, low=px, close=px, volume=0))
    s.commit()
    out = em.get_cta_levels(s, "spx")
    assert out["found"] and out["index"] == "SPX" and len(out["flips"]) == 4 and "warning" not in out
    sf = em.get_systematic_flow(s, "SPX")
    blk = sf["by_index"]["SPX"]["cta_model"]
    assert blk["regime"] == "long" and blk["flips"][0]["window"] in {"1m", "3m", "6m", "12m"}
    assert sf["by_index"]["SPX"]["trend_sign"] == pytest.approx(blk["score"], abs=1e-3)
    assert em.get_cta_levels(s, "NDX")["found"] is False
