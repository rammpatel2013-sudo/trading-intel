"""Trade grader (2026-12-02; spec: project doc claude/trade-grader-spec-20261202.md).

Grade a single-name option trade before entry, or give a symbol and get the best risk/reward trades across
three families (Delta = pick a direction, Theta = collect decay, Vol = own movement), each with exits
(+50% target, stop sized to a loss budget) and a phone card (4H / daily / weekly charts, levels, gamma,
volume, P/L). Reads the foundational database; writes nothing. Descriptors, not signals (rule 4).

    run_grade(session, cv, "AAPL", "+1 P350 -2 P340 +1 P330", expiry=date(2027, 1, 8))
    run_find(session, cv, "AAPL")
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from trading_intel.grader.card_html import render
from trading_intel.grader.finder import best_by_family, find
from trading_intel.grader.inputs import gather
from trading_intel.grader.pricing import parse_legs
from trading_intel.grader.service import build_context, grade, summary


def run_grade(session: Session, cv: Any, symbol: str, legs: str, *, expiry: date | None = None,  # noqa: ANN401
              budget: float = 250.0) -> tuple[dict[str, Any], str]:
    """Grade one trade. Returns (result dict, phone-card html)."""
    ctx = build_context(gather(session, cv, symbol, expiry=expiry))
    g = grade(ctx, parse_legs(legs), budget=budget)
    return {"summary": summary(ctx), "trade": g}, render(ctx, g)


def run_find(session: Session, cv: Any, symbol: str, *, expiry: date | None = None,  # noqa: ANN401
             budget: float = 250.0, top: int = 12) -> tuple[dict[str, Any], str]:
    """Rank candidate trades for a symbol. Returns (result dict, phone-card html of the top pick)."""
    ctx = build_context(gather(session, cv, symbol, expiry=expiry))
    ranked = find(ctx, budget=budget, top=top)
    if not ranked:
        raise ValueError(f"no gradable trades for {symbol} {ctx.mi.expiry}")
    best = best_by_family(ranked)
    lite = [{k: g[k] for k in ("name", "family", "letter", "total", "entry", "lots", "max_gain", "max_loss",
                               "undefined_risk", "ev_per_stop", "odds", "exit_take", "exit_stop")} for g in ranked]
    return ({"summary": summary(ctx), "ranked": lite, "best_by_family": {k: v["name"] for k, v in best.items()},
             "top": ranked[0]}, render(ctx, ranked[0], ranked))
