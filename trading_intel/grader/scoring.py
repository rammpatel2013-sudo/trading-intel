"""Trade grader - the 8-part score (2026-12-02; rules in project doc claude/trade-grader-spec-20261202.md).

Each part 0-10, weighted, total 0-100, letter A >= 80, B 65-79, C 50-64, D 35-49, F < 35.
Every part also returns one plain sentence saying why. Descriptors, not signals (rule 4).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

WEIGHTS = {"price": 15, "vol": 15, "skew": 10, "time": 10, "odds": 20, "levels": 15, "trend": 10, "liquidity": 5}
NAMES = {"price": "Price vs fair", "vol": "Option price level", "skew": "Skew", "time": "Time decay",
         "odds": "Odds & payoff", "levels": "Dealer levels", "trend": "Trend", "liquidity": "Liquidity"}
LEVEL_PULL = {"vpoc": 0.35, "put_wall": 0.30, "flip": 0.15, "call_wall": 0.20}


@dataclass(frozen=True)
class Part:
    key: str
    score: float
    why: str


def letter(total: float) -> str:
    return "A" if total >= 80 else "B" if total >= 65 else "C" if total >= 50 else "D" if total >= 35 else "F"


def _c(x: float) -> float:
    return float(np.clip(x, 0.0, 10.0))


def price_part(edge: float, max_gain: float, entry_src: str) -> Part:
    if "no live quote" in entry_src:
        return Part("price", 5.0, "No live quote, so price is not judged: the entry shown is the smile-curve value. "
                                  "Paying more than that at the broker lowers this grade.")
    pct = float(np.clip(edge / max(max_gain, 1e-9) * 100, -10, 10))
    word = "better than" if pct > 1 else "worse than" if pct < -1 else "about the same as"
    return Part("price", _c(5 + pct / 2), f"Your price is {word} the smooth smile curve ({pct:+.1f}% of max gain; "
                                         f"priced from {entry_src}).")


def vol_part(vega_per_stop: float, iv_atm: float, rv: float) -> Part:
    """``vega_per_stop`` = P/L for a 1-point IV rise as a share of the planned stop."""
    vrp = (iv_atm - rv) * 100
    expo = float(np.clip(vega_per_stop / 0.05, -1.0, 1.0))
    head = f"Options price {iv_atm*100:.0f}% moves vs {rv*100:.0f}% actual ({'cheap' if vrp < 0 else 'rich'})"
    if abs(expo) < 0.2:
        return Part("vol", 5.0, head + "; this trade barely cares.")
    good = (expo > 0) == (vrp < 0)
    side = "owns" if expo > 0 else "sells"
    return Part("vol", _c(5 - expo * vrp), head + f"; this trade {side} options, which is "
                                                   f"{'on' if good else 'against'} your side.")


def skew_part(rich_put_exposure: float, rr_pct: float | None) -> Part:
    s = _c(5 - rich_put_exposure * 0.6)
    rank = (f"lower than {(1 - rr_pct) * 100:.0f}%" if rr_pct is not None and rr_pct < 0.5
            else f"higher than {(rr_pct or 0) * 100:.0f}%")
    pct = f" (put skew {rank} of the past year)" if rr_pct is not None else ""
    if rich_put_exposure < -0.5:
        why = "You sell the expensive downside puts" + pct + "."
    elif rich_put_exposure > 0.5:
        why = "You pay up for expensive downside puts" + pct + "."
    else:
        why = "Little net exposure to the expensive downside puts" + pct + "."
    return Part("skew", s, why)


def time_part(theta_day: float, stop: float, *, holidays: bool, earnings_inside: bool, short_premium: bool) -> Part:
    pct = theta_day / max(stop, 1e-9) * 100
    s = 5 + pct * 3 - (1 if holidays else 0)
    if earnings_inside:
        s += 2 if short_premium else -3
    why = f"Time decay {'earns' if theta_day >= 0 else 'costs'} {abs(pct):.1f}% of your planned loss a day"
    if holidays:
        why += "; holiday weeks inside the trade"
    if earnings_inside:
        why += "; earnings inside the trade"
    return Part("time", _c(s), why + ".")


def odds_part(p_target: float, avg_pl: float, stop: float, p_profit_rn: float) -> Part:
    evr = avg_pl / max(stop, 1e-9)
    s = _c(5 + 12 * evr + 6 * (p_target - 0.5))
    return Part("odds", s, f"Hits +target before the stop in {p_target*100:.0f}% of simulated paths; "
                           f"average result {evr*100:+.0f}% of the stop; market-implied chance of profit at "
                           f"expiry {p_profit_rn*100:.0f}%.")


def levels_part(pl_at: dict[str, float], levels: dict[str, float]) -> Part:
    w = {k: v for k, v in LEVEL_PULL.items() if k in pl_at}
    tot = sum(w.values()) or 1.0
    score = sum(v * np.sign(pl_at[k]) for k, v in w.items()) / tot
    wins = [f"{k.replace('_', ' ')} {levels[k]:g}" for k in w if pl_at[k] > 0]
    loses = [f"{k.replace('_', ' ')} {levels[k]:g}" for k in w if pl_at[k] <= 0]
    why = (f"Makes money at {', '.join(wins)}" if wins else "Makes money at none of the dealer levels") + \
          (f"; loses at {', '.join(loses)}." if loses else ".")
    return Part("levels", _c(5 + 5 * score), why)


def trend_part(bias: float, delta: float, by_tf: dict[str, float]) -> Part:
    tf = ", ".join(f"{k.upper()} {v:+.1f}".replace("-0.0", "+0.0") for k, v in by_tf.items())
    if abs(delta) < 0.08:
        return Part("trend", 5.0, f"Close to direction-neutral (lean: {tf}).")
    with_trend = np.sign(delta) == np.sign(bias)
    s = _c(5 + 8 * bias * np.sign(delta))
    return Part("trend", s, f"{'With' if with_trend else 'Against'} the price lean ({tf}).")


def liquidity_part(min_oi: float, n_legs: int) -> Part:
    s = _c(min_oi / 40 - max(n_legs - 2, 0) * 0.5)
    return Part("liquidity", s, f"Thinnest leg has {int(min_oi)} open contracts; {n_legs} legs to fill.")


def total(parts: list[Part]) -> float:
    return float(sum(WEIGHTS[p.key] * p.score for p in parts) / 10.0)
