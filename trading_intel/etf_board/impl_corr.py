"""Sector implied correlation (2026-11-30, McElligott round 2, Q3). Pure maths.

How much the options market expects an ETF's holdings to move TOGETHER over the next month, from 30-day ATM
implied vols we already bank (the ETF's and its holdings', weights from etf_holdings):

    rho = (sigma_ETF^2 - sum(w_i^2 sigma_i^2)) / (sum over i != j of w_i w_j sigma_i sigma_j)

Weights are re-scaled to the holdings that have an IV; ``cover`` = the fund weight they stand for (below
``MIN_COVER`` -> no number). High rho = the sector trades as one block (macro / de-grossing); low rho = stock
picking inside the sector. Descriptor only (rule 4).
"""

from __future__ import annotations

from collections.abc import Mapping

MIN_COVER = 0.60
MIN_NAMES = 5


def implied_corr(iv_etf: float | None, holdings: Mapping[str, float], ivs: Mapping[str, float | None]) -> dict | None:
    """``holdings`` = {symbol: weight %}; ``ivs`` = {symbol: 30-day ATM IV as a decimal}."""
    if not iv_etf or iv_etf <= 0:
        return None
    total = sum(w for w in holdings.values() if w and w > 0)
    pairs = [(w, ivs.get(s)) for s, w in holdings.items() if w and w > 0 and ivs.get(s)]
    pairs = [(w, v) for w, v in pairs if v and 0.01 < v < 5.0]
    if total <= 0 or len(pairs) < MIN_NAMES:
        return None
    cover = sum(w for w, _ in pairs) / total
    if cover < MIN_COVER:
        return None
    ws = sum(w for w, _ in pairs)
    wv = [(w / ws) * v for w, v in pairs]
    own = sum(x * x for x in wv)                 # sum w^2 sigma^2
    cross = sum(wv) ** 2 - own                   # sum_{i != j} w_i w_j sigma_i sigma_j
    if cross <= 0:
        return None
    rho = (iv_etf * iv_etf - own) / cross
    return {"rho": max(-0.25, min(1.25, rho)), "cover": cover, "n": len(pairs)}
