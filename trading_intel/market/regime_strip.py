"""regime_strip.py - created 2026-12-21. Market regime score (4 pillars) + moving-average chips, from our own data.

Mithil 12/20 (Judah Rhodie's 12/20 regime post): one score from -4 to +4 built from four pillars - credit, dealer
gamma, breadth, volatility - plus chips that show where each index and sector sits against its moving averages,
the weekly 8/21 trend, and context rows that do NOT change the score (sector correlation, implied correlation,
risk appetite ratios, the SPX bottom-watch log). Work order (12/20 rule): data first, then a simple card.

Pillar rules (v1, set 2026-12-21, not back-tested - each pillar is +1 / 0 / -1):
  credit   HYG/IEF ratio above its 21-day EMA and 50-day SMA = +1, below both = -1, else 0
  gamma    price above the house all-expiry gamma flip (defs D6, stored close chain) on SPX, SPY and QQQ = +1,
           below on all three = -1, else 0
  breadth  % of S&P 500 stocks above their 50-day >= 55 = +1, <= 45 = -1, else 0
  vol      VIX/VIX3M <= 0.90 and VVIX < 105 = +1, VIX/VIX3M >= 1.00 or VVIX >= 115 = -1, else 0

DB only (equity_bars, breadth_snapshots, vix_data, index_skew_daily, sector_corr_snapshots, sd_levels, signals).
No new table: the daily score is one ``signals`` row REGIME_SCORE (posted to Discord only when the score changes).
Descriptor only (rule 4) - conditions, not a trade signal.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any

SIGNAL = "REGIME_SCORE"
INDEXES: tuple[str, ...] = ("SPX", "QQQ", "IWM")
SECTORS: tuple[tuple[str, str], ...] = (
    ("XLK", "Tech"), ("XLC", "Comms"), ("XLY", "Discretionary"), ("XLP", "Staples"), ("XLF", "Financials"),
    ("XLRE", "Real estate"), ("XLI", "Industrials"), ("XLB", "Materials"), ("XLV", "Health"), ("XLU", "Utilities"),
    ("XLE", "Energy"), ("SMH", "Semis"), ("XBI", "Biotech"),
)
DAILY_MA: tuple[tuple[str, str, int], ...] = (("8", "ema", 8), ("21", "ema", 21), ("50", "sma", 50),
                                              ("100", "sma", 100), ("200", "sma", 200))
LABELS = {4: "Risk on", 3: "Risk on", 2: "Early repair", 1: "Early repair", 0: "Mixed",
          -1: "Weakening", -2: "Weakening", -3: "Stress", -4: "Stress"}
WORD = {1: "Bullish", 0: "Neutral", -1: "Bearish", None: "No data"}


# ------------------------------------------------------------------ math (pure)
def ema(v: Sequence[float], n: int) -> list[float]:
    """Plain EMA seeded with the first value (alpha = 2 / (n + 1))."""
    out: list[float] = []
    k = 2.0 / (n + 1)
    for x in v:
        out.append(x if not out else out[-1] + k * (x - out[-1]))
    return out


def sma(v: Sequence[float], n: int) -> float | None:
    return sum(v[-n:]) / n if len(v) >= n else None


def ma_value(v: Sequence[float], kind: str, n: int) -> float | None:
    if len(v) < n:
        return None
    return ema(v, n)[-1] if kind == "ema" else sma(v, n)


def weekly_closes(dated: Sequence[tuple[date, float]]) -> list[tuple[date, float]]:
    """Last close of each ISO week (the current week counts as of its last session so far)."""
    out: dict[tuple[int, int], tuple[date, float]] = {}
    for d, c in dated:
        out[d.isocalendar()[:2]] = (d, c)
    return [out[k] for k in sorted(out)]


def cross_state(fast: Sequence[float], slow: Sequence[float], days: Sequence[date]) -> dict[str, Any]:
    """Which line is on top now and the day the order last changed."""
    if not fast or not slow:
        return {"up": None, "since": None}
    up = fast[-1] > slow[-1]
    since = None
    for i in range(len(fast) - 1, 0, -1):
        if (fast[i] > slow[i]) != (fast[i - 1] > slow[i - 1]):
            since = days[i]
            break
    return {"up": up, "since": since.isoformat() if since else None}


def index_chips(sym: str, dated: Sequence[tuple[date, float]]) -> dict[str, Any] | None:
    """Price vs daily 8/21 EMA + 50/100/200 SMA, weekly 8/21 EMA trend, daily 50/200 order."""
    if len(dated) < 30:
        return None
    days = [d for d, _ in dated]
    v = [c for _, c in dated]
    px = v[-1]
    chips = []
    for k, kind, n in DAILY_MA:
        m = ma_value(v, kind, n)
        chips.append({"k": k, "ma": m, "above": None if m is None else px > m})
    wk = weekly_closes(dated)
    wv = [c for _, c in wk]
    w8, w21 = ema(wv, 8), ema(wv, 21)
    weekly = cross_state(w8, w21, [d for d, _ in wk]) if len(wv) >= 21 else {"up": None, "since": None}
    weekly.update(e8=w8[-1] if wv else None, e21=w21[-1] if wv else None)
    gc = {"up": None, "since": None}
    if len(v) >= 200:
        s50 = [sum(v[i - 49:i + 1]) / 50 for i in range(199, len(v))]
        s200 = [sum(v[i - 199:i + 1]) / 200 for i in range(199, len(v))]
        gc = cross_state(s50, s200, days[199:])
    n_above = sum(1 for c in chips if c["above"])
    return {"sym": sym, "close": px, "day": days[-1].isoformat(), "chips": chips, "n_above": n_above,
            "weekly": weekly, "golden": gc}


def ratio_vs(a: Sequence[tuple[date, float]], b: Sequence[tuple[date, float]]) -> list[tuple[date, float]]:
    bm = dict(b)
    return [(d, x / bm[d]) for d, x in a if bm.get(d)]


def ratio_read(r: Sequence[tuple[date, float]]) -> dict[str, Any] | None:
    """Ratio vs its 21-day EMA and 50-day SMA (the Rhodie / our credit test)."""
    if len(r) < 50:
        return None
    v = [x for _, x in r]
    e21, s50 = ema(v, 21)[-1], sma(v, 50)
    return {"value": v[-1], "ema21": e21, "sma50": s50, "above21": v[-1] > e21, "above50": v[-1] > s50,
            "day": r[-1][0].isoformat()}


# ------------------------------------------------------------------ pillars (pure)
def pillar_credit(hyg_ief: dict | None) -> dict[str, Any]:
    if not hyg_ief:
        return {"name": "Credit", "v": None, "why": "HYG/IEF bars missing"}
    a21, a50 = hyg_ief["above21"], hyg_ief["above50"]
    v = 1 if (a21 and a50) else -1 if (not a21 and not a50) else 0
    where = "above" if v == 1 else "below" if v == -1 else "between"
    return {"name": "Credit", "v": v,
            "why": f"HYG/IEF {hyg_ief['value']:.4f} {where} its 21-day and 50-day lines "
                   f"(junk bonds vs Treasuries: {'buyers taking risk' if v == 1 else 'risk money leaving' if v == -1 else 'no clear side'})"}


def pillar_gamma(flips: dict[str, dict] | None) -> dict[str, Any]:
    got = {s: f for s, f in (flips or {}).items() if f and f.get("flip") is not None and f.get("spot") is not None}
    if not got:
        return {"name": "Dealer gamma", "v": None, "why": "house flips missing"}
    above = [s for s, f in got.items() if f["spot"] > f["flip"]]
    v = 1 if len(above) == len(got) else -1 if not above else 0
    parts = " · ".join(f"{s} {f['spot']:,.2f} vs {f['flip']:,.2f}" if f["flip"] < 1000 else f"{s} {f['spot']:,.0f} vs {f['flip']:,.0f}"
                       for s, f in got.items())
    tail = ("price above the flip on all three: dealers damp moves" if v == 1 else
            "price below the flip on all three: dealers add to moves" if v == -1 else "the three disagree")
    return {"name": "Dealer gamma", "v": v, "why": f"{parts} (all-expiry flip) - {tail}"}


def pillar_breadth(pct50: float | None) -> dict[str, Any]:
    if pct50 is None:
        return {"name": "Breadth", "v": None, "why": "breadth row missing"}
    v = 1 if pct50 >= 55 else -1 if pct50 <= 45 else 0
    return {"name": "Breadth", "v": v,
            "why": f"{pct50:.0f}% of S&P 500 stocks above their 50-day (55%+ healthy, 45% or less weak)"}


def pillar_vol(ratio: float | None, vvix: float | None) -> dict[str, Any]:
    if ratio is None:
        return {"name": "Volatility", "v": None, "why": "VIX / VIX3M missing"}
    if ratio >= 1.0 or (vvix is not None and vvix >= 115):
        v = -1
    elif ratio <= 0.90 and (vvix is None or vvix < 105):
        v = 1
    else:
        v = 0
    vv = f" · VVIX {vvix:.1f}" if vvix is not None else ""
    tail = ("calm curve: near-term fear below 3-month" if v == 1 else
            "panic curve or vol-of-vol spiking" if v == -1 else "in between")
    return {"name": "Volatility", "v": v, "why": f"VIX/VIX3M {ratio:.2f}{vv} - {tail}"}


def score(pillars: Sequence[dict]) -> tuple[int, str, int]:
    vals = [p["v"] for p in pillars if p["v"] is not None]
    s = sum(vals)
    return s, LABELS[max(-4, min(4, s))], len(vals)


def context_rows(c: dict) -> list[dict[str, Any]]:
    """Readings that explain the score but do not change it."""
    out: list[dict[str, Any]] = []
    sc = c.get("sector_corr")
    if sc and sc.get("c21") is not None:
        hi = sc.get("c63") is not None and sc["c21"] > sc["c63"]
        out.append({"name": "Sectors moving together (realized)",
                    "val": f"{sc['c21']:.2f} 1-month vs {sc['c63']:.2f} 3-month" if sc.get("c63") is not None else f"{sc['c21']:.2f}",
                    "plain": ("higher than usual: one big story is driving everything" if hi else
                              "lower than usual: stocks doing their own thing"),
                    "c": "a" if hi else "g", "day": sc.get("day")})
    ic = c.get("implied_corr")
    if ic and ic.get("cor1m") is not None and ic.get("cor3m"):
        r = ic["cor1m"] / ic["cor3m"]
        out.append({"name": "Implied correlation 1M / 3M", "val": f"{ic['cor1m']:.1f} / {ic['cor3m']:.1f} = {r:.2f}x",
                    "plain": ("near term priced calmer than 3 months: macro stress gone" if r < 1 else
                              "near term priced worse than 3 months: 'sell everything' stress"),
                    "c": "g" if r < 1 else "r", "day": ic.get("day")})
    for key, name, good in (("xly_xlp", "Risk appetite (XLY/XLP)", "shoppers' stocks beating staples"),
                            ("smh_spy", "Chips vs S&P (SMH/SPY)", "chips leading"),
                            ("rsp_spy", "Average stock vs S&P (RSP/SPY)", "the average stock keeping up")):
        r = c.get(key)
        if not r:
            continue
        both = r["above21"] and r["above50"]
        none = not r["above21"] and not r["above50"]
        out.append({"name": name, "val": f"{r['value']:.4f} · {'above' if r['above21'] else 'below'} 21-day, "
                                         f"{'above' if r['above50'] else 'below'} 50-day",
                    "plain": good if both else ("not yet: " + good if none else "turning: " + good),
                    "c": "g" if both else "r" if none else "a", "day": r.get("day")})
    return out


def build(c: dict) -> dict[str, Any]:
    """Collected inputs -> the card dict (JSON-safe)."""
    pillars = [pillar_credit(c.get("hyg_ief")), pillar_gamma(c.get("flips")),
               pillar_breadth(c.get("pct50")), pillar_vol(c.get("vix_ratio"), c.get("vvix"))]
    s, label, n = score(pillars)
    for p in pillars:
        p["word"] = WORD[p["v"]]
    idx = [x for x in (c.get("indexes") or []) if x]
    sec = [x for x in (c.get("sectors") or []) if x]
    above = [x["sym"] for x in sec if x.get("above50")]
    weekly_down = [x["sym"] for x in idx if x["weekly"]["up"] is False]
    return {
        "day": c.get("day"), "score": s, "label": label, "n": n, "pillars": pillars,
        "context": context_rows(c), "indexes": idx, "sectors": sec,
        "sector_line": f"{len(above)} of {len(sec)} sectors above their 50-day" + (f": {' '.join(above)}" if above else ""),
        "trend_line": (f"Weekly 8/21 downtrend: {', '.join(weekly_down)}" if weekly_down else
                       "Every index in a weekly 8/21 uptrend") if idx else "",
        "bounce_log": c.get("bounce_log") or [],
    }


def signed(n: int) -> str:
    return f"{n:+d}" if n else "0"


def discord_text(r: dict, prev: dict | None) -> str:
    """Three short lines for the post; only sent when the score changes."""
    was = f" (was {signed(prev['score'])} {prev['label']})" if prev else ""
    pil = " · ".join(f"{p['name']} {p['word'].lower()}" for p in r["pillars"])
    return (f"**Market regime · {r['day'][5:].replace('-', '/')}: {signed(r['score'])} {r['label']}**{was}\n{pil}\n"
            f"{r['trend_line']}. {r['sector_line']}.\n_Score -4 to +4 from credit, dealer gamma, breadth and vol. "
            "Conditions, not a trade signal._")


# ------------------------------------------------------------------ DB -> inputs (no vendor calls)
def _closes(session: Any, syms: Sequence[str], since: date, until: date) -> dict[str, list[tuple[date, float]]]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar

    rows = session.execute(
        select(EquityBar.symbol, EquityBar.date, EquityBar.close)
        .where(EquityBar.symbol.in_(list(syms)), EquityBar.date >= since, EquityBar.date <= until,
               EquityBar.close.isnot(None))
        .order_by(EquityBar.symbol, EquityBar.date)
    ).all()
    out: dict[str, list[tuple[date, float]]] = {}
    for s, d, c in rows:
        out.setdefault(s, []).append((d, float(c)))
    return out


def collect(session: Any, today: date | None = None) -> dict[str, Any]:  # noqa: ANN401, C901, PLR0912
    """Every source in its own try - a missing source leaves its pillar as 'no data'."""
    from sqlalchemy import select

    from trading_intel.timeutils import eastern_today

    today = today or eastern_today()
    c: dict[str, Any] = {}
    syms = set(INDEXES) | {s for s, _ in SECTORS} | {"HYG", "IEF", "SPY", "RSP"}
    try:
        bars = _closes(session, sorted(syms), today - timedelta(days=760), today)
    except Exception:  # noqa: BLE001
        bars = {}
    spx = bars.get("SPX") or []
    c["day"] = spx[-1][0].isoformat() if spx else None
    c["indexes"] = [index_chips(s, bars.get(s) or []) for s in INDEXES]
    sec = []
    for s, name in SECTORS:
        b = bars.get(s) or []
        m = sma([x for _, x in b], 50)
        if b and m:
            sec.append({"sym": s, "name": name, "close": b[-1][1], "sma50": m, "above50": b[-1][1] > m})
    c["sectors"] = sec
    c["hyg_ief"] = ratio_read(ratio_vs(bars.get("HYG") or [], bars.get("IEF") or []))
    c["xly_xlp"] = ratio_read(ratio_vs(bars.get("XLY") or [], bars.get("XLP") or []))
    c["smh_spy"] = ratio_read(ratio_vs(bars.get("SMH") or [], bars.get("SPY") or []))
    c["rsp_spy"] = ratio_read(ratio_vs(bars.get("RSP") or [], bars.get("SPY") or []))
    try:
        from trading_intel.memory.models import BreadthSnapshot

        row = session.execute(select(BreadthSnapshot.pct_above_50).where(
            BreadthSnapshot.source == "fmp_sp500", BreadthSnapshot.ts <= today, BreadthSnapshot.pct_above_50.isnot(None))
            .order_by(BreadthSnapshot.ts.desc()).limit(1)).scalar()
        c["pct50"] = float(row) if row is not None else None
    except Exception:  # noqa: BLE001
        c["pct50"] = None
    try:
        from trading_intel.mcp.extra_tools import get_vix

        rows = (get_vix(session, days=5) or {}).get("rows") or []
        if rows and rows[-1].get("vix") and rows[-1].get("vix3m"):
            c["vix_ratio"] = rows[-1]["vix"] / rows[-1]["vix3m"]
            c["vvix"] = rows[-1].get("vvix")
    except Exception:  # noqa: BLE001
        pass
    try:
        from trading_intel.greeks import session_levels as sl

        fl = {}
        for s in ("SPX", "SPY", "QQQ"):
            h = sl.read(session, s) or {}
            a = (h.get("books") or {}).get("all") or {}
            fl[s] = {"flip": a.get("flip"), "spot": h.get("spot")}
        c["flips"] = fl
    except Exception:  # noqa: BLE001
        c["flips"] = None
    try:
        from trading_intel.mcp.vol_tools import get_implied_correlation

        ic = get_implied_correlation(session, days=5) or {}
        c["implied_corr"] = {"cor1m": ic.get("cor1m"), "cor3m": ic.get("cor3m"), "day": ic.get("as_of")}
    except Exception:  # noqa: BLE001
        c["implied_corr"] = None
    try:
        from trading_intel.memory.models import SectorCorrSnapshot

        r = session.execute(select(SectorCorrSnapshot).where(SectorCorrSnapshot.as_of <= today)
                            .order_by(SectorCorrSnapshot.as_of.desc()).limit(1)).scalar_one_or_none()
        if r is not None:
            c["sector_corr"] = {"c21": r.avg_corr_21, "c63": r.avg_corr_63, "day": r.as_of.isoformat()}
    except Exception:  # noqa: BLE001
        pass
    try:
        from trading_intel.memory.models import Signal

        r = session.execute(select(Signal.payload).where(Signal.signal_type == "BOTTOM_WATCH", Signal.symbol == "SPX")
                            .order_by(Signal.ts.desc()).limit(1)).scalar()
        c["bounce_log"] = ((r or {}).get("log") or [])[-6:]
    except Exception:  # noqa: BLE001
        c["bounce_log"] = []
    return c


def save(session: Any, r: dict) -> dict | None:  # noqa: ANN401
    """Store tonight's score as one signals row; return the previous session's row payload (or None)."""
    from sqlalchemy import select

    from trading_intel.memory.models import Signal

    if not r.get("day"):
        return None
    ts = datetime.combine(date.fromisoformat(r["day"]), time(18, 50))
    prev = session.execute(select(Signal.payload).where(Signal.signal_type == SIGNAL, Signal.ts < ts)
                           .order_by(Signal.ts.desc()).limit(1)).scalar()
    keep = {k: r[k] for k in ("day", "score", "label", "n")}
    keep["pillars"] = [{k: p[k] for k in ("name", "v", "word")} for p in r["pillars"]]
    row = session.execute(select(Signal).where(Signal.signal_type == SIGNAL, Signal.symbol == "SPX",
                                               Signal.ts == ts)).scalar_one_or_none()
    if row is None:
        session.add(Signal(ts=ts, symbol="SPX", signal_type=SIGNAL, payload=keep, confidence=None))
    else:
        row.payload = {**keep, "posted": (row.payload or {}).get("posted", False)}
    session.commit()
    return prev


def changed(r: dict, prev: dict | None) -> bool:
    """Post only when the score or a pillar word changes (first night: post once)."""
    if prev is None:
        return True
    return prev.get("score") != r["score"] or [p.get("v") for p in prev.get("pillars") or []] != [p["v"] for p in r["pillars"]]
