"""MCP tool: the skew board (2026-12-02, alembic 0088). Reads compass_daily only - no vendor calls.

Mithil 12/01 (Kris Abdelmessih's HOOD trade off a Moontower "Names by skew" table): every liquid name with its 30-
and 60-day 25-delta skew (put IV minus call IV, vol points), where that sits in its own past year, ATM vol, the
week's move, and the chart read from the all-stock technical study (Ripster 5/12 + 34/50 clouds, 200-day, Fib,
20-day high). Two reads are labelled (descriptors, rule 4 - each still needs its back-test before it is trusted):

* panic - puts at or above the 99th percentile of the past year right after a drop of 15%+ in 5 sessions
  (the HOOD 11/20 setup: everyone already hedged).
* panic_turn - a panic in the last 5 sessions and the daily 5/12 cloud has turned up since (price turning).
* divergence - 10%+ below the 20-day high while skew moved toward calls over 5 sessions (bottom 10% of its year's
  5-day changes) - the sd-v1 shape on Compass data.

Liquid = 20-session average of at least ``min_vol`` option contracts a day AND at least ``min_oi`` open interest
(defaults 5,000 / 50,000, ~500 names on 12/01).
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.memory.models_compass import CompassDaily as CD

MIN_VOL, MIN_OI = 5_000, 50_000
PANIC_RANK, PANIC_DROP = 0.99, -0.15
DIV_OFF_HIGH, DIV_CHG_RANK = -0.10, 0.10
SORTS = ("rank30", "rank60", "skew30", "skew60", "skew_pct", "atm30", "week", "vol")
COLS = ("close", "ret5", "ret20", "iv30", "iv60", "skew25", "skew25_60", "skew_rank", "skew_rank60", "skew_pct",
        "opt_vol20", "opt_oi", "tc_c512_d", "tc_c3450_d", "tc_c512_w", "tc_c3450_w", "tc_above200", "tc_hi20",
        "tc_fib_near", "tc_fib_pos", "tc_setup", "skew_src")


def _f(x: Any) -> float | None:  # noqa: ANN401
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _r(x: Any, n: int = 1) -> float | None:  # noqa: ANN401
    v = _f(x)
    return None if v is None else round(v, n)


def latest_day(s: Session) -> date | None:
    return s.execute(select(func.max(CD.date)).where(CD.skew_src.in_(("bank", "own")), CD.skew25.is_not(None))).scalar()


def cloud_word(v: Any) -> str | None:  # noqa: ANN401
    return {1: "up", -1: "down", 0: "inside"}.get(int(v)) if _f(v) is not None else None


def reads(hist: list[dict]) -> dict[str, Any]:
    """Labels for one name from its rows, oldest first, last = today (each: skew25, skew_rank, ret5, tc_c512_d,
    close, tc_hi20). Pure (tested)."""
    out: dict[str, Any] = {"panic": False, "panic_turn": False, "divergence": False, "panic_on": None}
    if not hist:
        return out
    now = hist[-1]
    for h in hist[-5:]:
        if (_f(h.get("skew_rank")) or 0) >= PANIC_RANK and (_f(h.get("ret5")) or 0) <= PANIC_DROP:
            out["panic_on"] = h.get("date")
    out["panic"] = (_f(now.get("skew_rank")) or 0) >= PANIC_RANK and (_f(now.get("ret5")) or 0) <= PANIC_DROP
    if out["panic_on"] is not None:
        since = [h for h in hist if h.get("date") is not None and h["date"] >= out["panic_on"]]
        fast = [_f(h.get("tc_c512_d")) for h in since]
        out["panic_turn"] = bool(fast) and fast[-1] == 1 and any(x == -1 for x in fast[:-1] if x is not None)
    sk = np.array([_f(h.get("skew25")) if _f(h.get("skew25")) is not None else np.nan for h in hist], float)
    if len(sk) >= 30:
        chg = sk[5:] - sk[:-5]
        c_now = chg[-1]
        past = chg[:-1][np.isfinite(chg[:-1])][-250:]
        close, hi20 = _f(now.get("close")), _f(now.get("tc_hi20"))
        off = (close / hi20 - 1) if close and hi20 else None
        if np.isfinite(c_now) and len(past) >= 20 and off is not None:
            out["divergence"] = off <= DIV_OFF_HIGH and float((past <= c_now).mean()) <= DIV_CHG_RANK
    return out


def board(s: Session, *, sort: str = "rank30", n: int = 40, liquid_only: bool = True, min_vol: float = MIN_VOL,
          min_oi: float = MIN_OI, symbols: list[str] | None = None, day: date | None = None) -> dict[str, Any]:
    day = day or latest_day(s)
    if day is None:
        return {"found": False, "note": "no Compass skew rows yet (the 0088 ship's first 16:35 run fills them)"}
    q = select(CD.symbol, *[getattr(CD, c) for c in COLS]).where(CD.date == day, CD.skew25.is_not(None))
    if symbols:
        q = q.where(CD.symbol.in_([x.upper() for x in symbols]))
    rows = [dict(zip(("symbol", *COLS), r, strict=True)) for r in s.execute(q).all()]
    total = len(rows)
    if liquid_only and not symbols:
        rows = [r for r in rows if (_f(r["opt_vol20"]) or 0) >= min_vol and (_f(r["opt_oi"]) or 0) >= min_oi]
    syms = [r["symbol"] for r in rows]
    hist: dict[str, list[dict]] = defaultdict(list)
    hcols = ("date", "close", "ret5", "skew25", "skew_rank", "tc_c512_d", "tc_hi20")
    for i in range(0, len(syms), 500):
        for h in s.execute(select(CD.symbol, *[getattr(CD, c) for c in hcols])
                           .where(CD.symbol.in_(syms[i:i + 500]), CD.date <= day, CD.date >= day - timedelta(days=400))
                           .order_by(CD.symbol, CD.date)).all():
            hist[h[0]].append(dict(zip(hcols, h[1:], strict=True)))
    out = []
    for r in rows:
        hs = hist.get(r["symbol"], [])
        prev = [h for h in hs if h["date"] <= day - timedelta(days=7) and _f(h.get("skew25")) is not None]
        lab = reads(hs)
        close, hi20 = _f(r["close"]), _f(r["tc_hi20"])
        out.append({
            "symbol": r["symbol"],
            "skew30_pts": _r((_f(r["skew25"]) or 0) * 100) if _f(r["skew25"]) is not None else None,
            "skew30_pctile": _r((_f(r["skew_rank"]) or 0) * 100, 0) if _f(r["skew_rank"]) is not None else None,
            "skew60_pts": _r((_f(r["skew25_60"]) or 0) * 100) if _f(r["skew25_60"]) is not None else None,
            "skew60_pctile": _r((_f(r["skew_rank60"]) or 0) * 100, 0) if _f(r["skew_rank60"]) is not None else None,
            "skew_vs_atm_pct": _r((_f(r["skew_pct"]) or 0) * 100) if _f(r["skew_pct"]) is not None else None,
            "skew30_week_chg_pts": (_r((_f(r["skew25"]) - _f(prev[-1]["skew25"])) * 100)
                                    if prev and _f(r["skew25"]) is not None else None),
            "atm30_vol_pct": _r((_f(r["iv30"]) or 0) * 100) if _f(r["iv30"]) is not None else None,
            "week_move_pct": _r((_f(r["ret5"]) or 0) * 100) if _f(r["ret5"]) is not None else None,
            "off_20d_high_pct": _r((close / hi20 - 1) * 100) if close and hi20 else None,
            "options_a_day": _r(r["opt_vol20"], 0), "open_interest": _r(r["opt_oi"], 0),
            "cloud_5_12_daily": cloud_word(r["tc_c512_d"]), "cloud_34_50_daily": cloud_word(r["tc_c3450_d"]),
            "cloud_34_50_weekly": cloud_word(r["tc_c3450_w"]),
            "above_200d": None if r["tc_above200"] is None else bool(r["tc_above200"]),
            "fib_near": _r(r["tc_fib_near"], 3), "chart_setup": r["tc_setup"],
            "history_days": sum(1 for h in hs if _f(h.get("skew25")) is not None),
            **{k: lab[k] for k in ("panic", "panic_turn", "divergence")},
            "panic_on": str(lab["panic_on"]) if lab["panic_on"] else None,
        })
    key = {"rank30": "skew30_pctile", "rank60": "skew60_pctile", "skew30": "skew30_pts", "skew60": "skew60_pts",
           "skew_pct": "skew_vs_atm_pct", "atm30": "atm30_vol_pct", "week": "week_move_pct",
           "vol": "options_a_day"}.get(sort.lstrip("-"), "skew30_pctile")
    asc = sort.startswith("-")
    out.sort(key=lambda x: (x[key] is None, (x[key] or 0) if asc else -(x[key] or 0), x["symbol"]))
    flagged = {k: [x["symbol"] for x in out if x[k]] for k in ("panic", "panic_turn", "divergence")}
    return {
        "found": True, "date": str(day), "names_with_skew": total, "shown_pool": len(out),
        "liquid_rule": (f"{int(min_vol):,}+ option contracts a day (20-session average) and {int(min_oi):,}+ open "
                        "interest" if liquid_only and not symbols else "off"),
        "flags": flagged, "rows": out[:n],
        "how_to_read": [
            "skew = 25-delta put vol minus 25-delta call vol, in vol points; positive = puts cost more than calls.",
            "pctile = where today's skew sits in the name's own past year (100 = most put fear in a year).",
            "skew_vs_atm_pct = skew as a share of ATM vol - rising with vol means panicky, sloppy hedging.",
            "panic = puts at the 1-year extreme right after a 15%+ week drop: everyone is hedged; panic_turn = the "
            "daily 5/12 cloud has turned up since. divergence = 10%+ off the 20-day high while skew moves toward "
            "calls. Labels describe; they are not proven trade signals until their back-test is in the ledger.",
            "history_days < 250 = the percentile still rests on a short history (the one-time back-fill fills it).",
        ],
    }


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    @mcp.tool()
    def get_skew_board(sort: str = "rank30", n: int = 40, liquid_only: bool = True, symbols: str = "",
                       min_vol: int = MIN_VOL, min_oi: int = MIN_OI, day: str = "") -> dict[str, Any]:
        """Skew board ("names by skew", Moontower style) from the Compass rows: per liquid name the 30- and
        60-day 25-delta skew (put vol minus call vol, vol points) and its percentile in the name's past year,
        skew as a share of ATM vol, ATM vol, the week's move, distance from the 20-day high, Ripster clouds
        (5/12 + 34/50 daily, 34/50 weekly), 200-day, Fib, chart setup, and three labels: panic, panic_turn,
        divergence. ``sort`` rank30 (default) / rank60 / skew30 / skew60 / skew_pct / atm30 / week / vol, prefix
        "-" for ascending. ``symbols="HOOD, NVDA"`` shows just those (no liquidity cut). DB only, descriptor only.
        """
        syms = [x.strip() for x in symbols.replace(";", ",").split(",") if x.strip()] or None
        with session_factory() as s:
            return board(s, sort=sort, n=max(1, min(int(n), 300)), liquid_only=liquid_only, min_vol=min_vol,
                         min_oi=min_oi, symbols=syms, day=date.fromisoformat(day) if day else None)
