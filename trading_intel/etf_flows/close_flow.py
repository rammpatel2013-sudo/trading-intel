"""Leveraged-ETF close flow - the forced end-of-day rebalance, estimated live (2026-11-19).

Every leveraged / inverse fund must reset its exposure near the close. For one fund with signed daily
leverage ``L`` and assets ``AUM`` (shares x prior close), when the index has moved ``r`` since the prior
close the fund must trade::

    rebalance $ = L * (L - 1) * AUM * r  =  (L - 1) * AUM * fund_return

``L*(L-1)`` is positive for bull AND bear funds (3x -> 6, 2x -> 2, -1x -> 2, -2x -> 6, -3x -> 12), so on
a down day every fund sells and on an up day every fund buys. Summed per index and divided by one
future (ES = 50 x SPX, NQ = 20 x NDX) it is the "close flow" card. The sign flips where today's index
move is zero = the index's prior close.

We use each fund's OWN move (its 1-minute bars) when its last bar is fresh, else ``L x`` the index move.
Pure functions only; ``scheduler/jobs/letf_close_live.py`` pulls the data into the DB and calls these.
Descriptor only (rule 4). Not tested against realised close moves ([stated] 2026-11-19 "no testing").
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from trading_intel.etf_flows.registry import REGISTRY, LetfMeta

# 2026-11-25 (monday1 #21, McElligott gap G1): one group per Nomura bucket. ``unds`` = the registry underlying
# keys in the group; ``future`` / ``mult`` only where one index future hedges the whole group (else no contract
# count). ``equity`` False = not stock exposure (VIX ETPs trade VIX futures) -> never added to the equity total.
GROUPS: dict[str, dict] = {
    "SPX": {"name": "S&P 500", "future": "ES", "mult": 50.0, "unds": ("SPX",)},
    "NDX": {"name": "Nasdaq-100 (tech)", "future": "NQ", "mult": 20.0, "unds": ("NDX",)},
    "SEMI": {"name": "Semiconductors", "unds": ("SOX",)},
    "TECH": {"name": "Tech sector", "unds": ("XLK",)},
    "MAG7": {"name": "Mag7 single stocks", "unds": ("NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "GOOGL", "META")},
    "SINGLE": {"name": "Other single stocks", "unds": ("MSTR", "COIN", "PLTR", "AMD")},
    "RUT": {"name": "Russell 2000", "future": "RTY", "mult": 50.0, "unds": ("RUT",)},
    "DJI": {"name": "Dow 30", "future": "YM", "mult": 5.0, "unds": ("DJI",)},
    "FIN": {"name": "Financials", "unds": ("FIN",)},
    "BTC": {"name": "Bitcoin", "unds": ("BTC",)},
    "GOLD": {"name": "Gold + gold miners", "unds": ("GOLD", "GOLDMINERS", "JRGOLDMINERS")},
    "SILVER": {"name": "Silver", "unds": ("SILVER",)},
    "OTHER": {"name": "Other (biotech, nat gas, China)", "unds": ("BIOTECH", "NATGAS", "CHINA")},
    "VIX": {"name": "VIX ETNs (trade VIX futures)", "unds": ("VIXF",), "equity": False},
}
# underlying key -> (our bars_1m symbol, FMP symbol). Indexes keep our index names; everything else is the real
# ticker (one truth: bars_1m holds each traded symbol once).
UNDERLYINGS: dict[str, tuple[str, str]] = {
    "SPX": ("SPX", "^GSPC"), "NDX": ("NDX", "^NDX"), "RUT": ("RUT", "^RUT"), "DJI": ("DJI", "^DJI"),
    "SOX": ("SOXX", "SOXX"), "XLK": ("XLK", "XLK"), "FIN": ("XLF", "XLF"), "BTC": ("IBIT", "IBIT"),
    "GOLD": ("GLD", "GLD"), "GOLDMINERS": ("GDX", "GDX"), "JRGOLDMINERS": ("GDXJ", "GDXJ"),
    "SILVER": ("SLV", "SLV"), "BIOTECH": ("XBI", "XBI"), "NATGAS": ("UNG", "UNG"), "CHINA": ("FXI", "FXI"),
    "VIXF": ("VXX", "VXX"),
    **{k: (k, k) for k in ("NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "MSTR", "COIN", "PLTR", "AMD")},
}
# |$| thresholds -> label (ES ~$360k: 2,000 ES ~ $0.7B; the 11/19 card showed 4,500 ES = MODERATE)
STRENGTH: tuple[tuple[float, str], ...] = ((0.7e9, "LIGHT"), (2.2e9, "MODERATE"), (4.4e9, "HEAVY"))
FLAT_USD = 50e6
FRESH = timedelta(minutes=20)  # a fund bar older than this -> use L x index move
# same as scripts/cvxmap/market_cal.py EARLY_CLOSE (a test keeps them equal)
EARLY_CLOSE: dict[date, tuple[int, int]] = {
    date(2026, 11, 27): (13, 0),
    date(2026, 12, 24): (13, 0),
    date(2027, 11, 26): (13, 0),
}


def session_close(d: date) -> time:
    h, m = EARLY_CLOSE.get(d, (16, 0))
    return time(h, m)


def funds_for(group: str) -> list[LetfMeta]:
    unds = GROUPS[group]["unds"] if group in GROUPS else (group,)
    return [m for m in REGISTRY.values() if m.underlying in unds]


def is_equity(group: str) -> bool:
    return bool(GROUPS.get(group, {}).get("equity", True))


def strength(usd: float) -> str:
    a = abs(usd)
    for lim, lab in STRENGTH:
        if a < lim:
            return lab
    return "EXTREME"


@dataclass(frozen=True)
class FundIn:
    symbol: str
    leverage: float
    shares: float | None
    prev_close: float | None
    last: float | None
    last_ts: datetime | None
    und_ret: float | None = None  # the fund's OWN underlying move (single-stock / multi-underlying groups)


def fund_flow(f: FundIn, index_ret: float | None, now: datetime) -> dict:
    """One fund's forced rebalance $ (None when shares / prior close are missing). ``notional_usd`` =
    leverage x AUM = the fund's net exposure to its underlying (for the VIX ETPs: net vega exposure)."""
    out = {"symbol": f.symbol, "leverage": f.leverage, "aum_usd": None, "fund_ret": None,
           "used": None, "rebalance_usd": None, "per_1pct_usd": None, "notional_usd": None}
    if not f.shares or not f.prev_close:
        out["used"] = "missing"
        return out
    aum = float(f.shares) * float(f.prev_close)
    out["aum_usd"] = aum
    out["notional_usd"] = f.leverage * aum
    out["per_1pct_usd"] = f.leverage * (f.leverage - 1.0) * aum * 0.01
    fresh = f.last and f.last_ts is not None and now - f.last_ts <= FRESH
    base = f.und_ret if f.und_ret is not None else index_ret
    if fresh:
        ret = float(f.last) / float(f.prev_close) - 1.0
        out["used"] = "own"
    elif base is not None:
        ret = f.leverage * base
        out["used"] = "index"
    else:
        out["used"] = "missing"
        return out
    out["fund_ret"] = ret
    out["rebalance_usd"] = (f.leverage - 1.0) * aum * ret
    return out


def group_flow(group: str, funds: Sequence[FundIn], index_prev: float | None,
               index_last: float | None, now: datetime) -> dict:
    """Total close flow for one index: $, futures, direction, strength, flip level, per-fund rows."""
    g = GROUPS[group]
    ret = (index_last / index_prev - 1.0) if index_prev and index_last else None
    rows = [fund_flow(f, ret, now) for f in funds]
    total = sum(r["rebalance_usd"] or 0.0 for r in rows)
    per1 = sum(r["per_1pct_usd"] or 0.0 for r in rows)
    level = index_last or index_prev
    fut = total / (g["mult"] * level) if (level and g.get("mult")) else None
    direction = "FLAT" if abs(total) < FLAT_USD else ("BUY" if total > 0 else "SELL")
    return {
        "group": group,
        "name": g["name"],
        "future": g.get("future"),
        "equity": is_equity(group),
        "unds": list(g.get("unds", (group,))),
        "index_prev": index_prev,
        "index_last": index_last,
        "index_ret": ret,
        "rebalance_usd": total,
        "futures": fut,
        "direction": direction,
        "strength": strength(total),
        "flip_level": index_prev,  # the sign changes where today's move is zero
        "per_1pct_usd": per1,
        "aum_usd": sum(r["aum_usd"] or 0.0 for r in rows),
        "net_notional_usd": sum(r["notional_usd"] or 0.0 for r in rows),
        "gross_notional_usd": sum(abs(r["notional_usd"] or 0.0) for r in rows),
        "n_funds": len(rows),
        "n_index_fallback": sum(1 for r in rows if r["used"] == "index"),
        "n_missing": sum(1 for r in rows if r["used"] == "missing"),
        "funds": sorted(rows, key=lambda r: -abs(r["rebalance_usd"] or 0.0)),
    }


# ── G3: target-vol / vol-control same-day re-size (2026-11-25, monday1 #21) ──────────────────────────────
# S&P Daily Risk Control style: realized vol = the larger of a short and a long exponentially weighted
# vol (lambda 0.94 / 0.97); exposure = target / vol, capped. A big up OR down day raises vol -> these funds
# SELL into the close (Nomura 11/23: +4.7% day -> -$11B to -$16B), which offsets part of the LETF buy.
RC_LAMBDAS = (0.94, 0.97)


def ewma_vol(rets: Sequence[float], lam: float) -> float | None:
    """Annualised exponentially weighted vol of daily log returns (oldest first)."""
    r = [x for x in rets if x is not None]
    if len(r) < 20:
        return None
    var = sum(x * x for x in r[:20]) / 20.0
    for x in r[20:]:
        var = lam * var + (1.0 - lam) * x * x
    return (var * 252.0) ** 0.5


def risk_control_vol(rets: Sequence[float]) -> float | None:
    vs = [v for v in (ewma_vol(rets, lam) for lam in RC_LAMBDAS) if v]
    return max(vs) if vs else None


def vol_control_today(closes: Sequence[float], live: float | None, *, target_vol: float, w_max: float,
                      aum_usd: float) -> dict | None:
    """Same-day re-size of the vol-control cohort if the index closes at ``live`` (closes = prior sessions,
    oldest first). Returns rv before / after, exposure before / after and the $ to trade (+ buy / - sell)."""
    import math

    cl = [float(c) for c in closes if c]
    if live is None or len(cl) < 41:
        return None
    rets = [math.log(b / a) for a, b in zip(cl[:-1], cl[1:])]
    rv0 = risk_control_vol(rets)
    rv1 = risk_control_vol(rets + [math.log(float(live) / cl[-1])])
    if not rv0 or not rv1:
        return None
    w0, w1 = min(target_vol / rv0, w_max), min(target_vol / rv1, w_max)
    return {"rv_prev": rv0, "rv_now": rv1, "w_prev": w0, "w_now": w1, "target_vol": target_vol,
            "aum_usd": aum_usd, "rebalance_usd": (w1 - w0) * aum_usd,
            "index_prev": cl[-1], "index_last": float(live), "index_ret": float(live) / cl[-1] - 1.0}


def net_imbalance(groups: Iterable[dict], vol_control_usd: float | None) -> dict:
    """End-of-day systematic netting: every EQUITY leveraged-ETF group + the vol-control re-size. Computed on
    read (never stored - it is a sum of stored rows)."""
    eq = [g for g in groups if g.get("equity", True) and g.get("rebalance_usd") is not None]
    letf = sum(float(g["rebalance_usd"]) for g in eq)
    vc = float(vol_control_usd or 0.0)
    tot = letf + vc
    return {"letf_usd": letf, "vol_control_usd": vol_control_usd, "net_usd": tot,
            "direction": "FLAT" if abs(tot) < FLAT_USD else ("BUY" if tot > 0 else "SELL"),
            "strength": strength(tot), "n_groups": len(eq)}


def prev_session(d: date, is_session) -> date:  # noqa: ANN001 - is_session(date) -> bool
    p = d - timedelta(days=1)
    while not is_session(p):
        p -= timedelta(days=1)
    return p


def fmt_usd(x: float | None) -> str:
    if x is None:
        return "-"
    a = abs(x)
    s = f"${a / 1e9:.2f}B" if a >= 1e9 else f"${a / 1e6:.0f}M"
    return ("-" if x < 0 else "") + s


def telegram_line(groups: Iterable[dict], at: datetime) -> str:
    parts = []
    for g in groups:
        if g["index_last"] is None or g["group"] not in ("SPX", "NDX"):
            continue
        arrow = {"SELL": "▼", "BUY": "▲"}.get(g["direction"], "•")
        parts.append(
            f"{arrow} {g['group']} {g['direction']} ≈ {fmt_usd(abs(g['rebalance_usd']))} ≈ "
            f"{abs(g['futures'] or 0):,.0f} {g['future']} ({g['strength']}, flips "
            f"{'above' if g['direction'] == 'SELL' else 'below'} {g['flip_level']:,.2f})"
        )
    return f"<b>LETF close flow {at:%H:%M} ET</b> (forced rebalance into the close)\n" + "\n".join(parts)
