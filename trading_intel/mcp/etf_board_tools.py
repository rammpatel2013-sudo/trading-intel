"""MCP tool for the ETF board (2026-11-19). Reads the NAS DB only - no vendor calls. Since 0077 the board has no
table: the latest board date comes from compass_daily (board_minutes), the rows are rebuilt from owner tables by
``etf_board.build(store=False)`` (same numbers the page shows).

* ``get_etf_board(sort, n, day)`` - Mithil's "Alt ETF Selects" board (48 ETFs): 1D / 5D, Buying | Selling $,
  BSR, Strength, Building, Corr vs QQQ, Stretch, Mo1-3, RelVol, P/C, IVs. Page: http://192.168.1.211:8899/etf_board.html
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.etf_board import ETF_LIST
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_etf import FLOAT_COLS

SORTABLE = (
    "bsr",
    "chg_1d",
    "chg_5d",
    "strength",
    "building",
    "corr20",
    "stretch",
    "relvol",
    "pc_ratio",
    "iv",
    "rot_score",
    "rs_ratio",
    "rs_mom",
    "rel20",
)


def under_track(s: Session, d: date) -> dict:
    from trading_intel.etf_board import under

    return under.paper_track(s, d)


def etf_board(s: Session, sort: str = "bsr", n: int = 48, day: str = "") -> dict[str, Any]:
    from trading_intel.scheduler.jobs import etf_board as job

    d = date.fromisoformat(day) if day else s.execute(
        select(func.max(CompassDaily.date)).where(CompassDaily.symbol.in_(ETF_LIST),
                                                   CompassDaily.board_minutes.is_not(None))).scalar()
    if d is None:
        return {"error": "no ETF board rows yet (job etf_board, DSM 16:45 Mon-Fri)"}
    if sort.lstrip("-") not in SORTABLE:
        return {"error": f"sort must be one of {SORTABLE} (prefix - for ascending)"}
    rows = job.build(s, d, write_page=False, store=False)
    key, asc = sort.lstrip("-"), sort.startswith("-")
    have = [r for r in rows if r.get(key) is not None]
    have.sort(key=lambda r: r[key], reverse=not asc)
    out = []
    for r in (have + [r for r in rows if r.get(key) is None])[: max(1, n)]:
        o = {"symbol": r["symbol"], "mo3": r.get("mo3"), "n_minutes": r.get("n_minutes"), "trades_24h": r.get("trades_24h")}
        for c in FLOAT_COLS:
            v = r.get(c)
            o[c] = None if v is None else round(v, 4)
        for c in job.ROT_KEYS:
            if c not in ("tail", "cb_series", "cb_px"):
                o[c] = round(r[c], 4) if isinstance(r.get(c), float) else r.get(c)
        out.append(o)
    return {
        "date": str(d),
        "sort": sort,
        "page": "http://192.168.1.211:8899/etf_board.html",
        "rows": out,
        "rotation_track": under_track(s, d),
        "units": "chg_* fractions; mo1/mo2/price_vol % points; buy/sell $; iv decimal (Convex und); "
        "BSR = buy/sell if buy>=sell else -(sell/buy); rotation vs SPY: rs_ratio/rs_mom (100 = market), quadrant, "
        "legs flow/vol/skew/breadth (+1 in, -1 out; breadth = holdings: 50-day MA slope breadth "
        "cb_ma50_up / cb_ma50_chg + breakouts holding cb_bo_hold of cb_bo_n), rot_read (quiet buying / quiet "
        "selling = hidden rotation), "
        "skew_chg vol points over ~5 sessions",
    }


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    @mcp.tool()
    def get_etf_board(sort: str = "bsr", n: int = 48, day: str = "") -> dict[str, Any]:
        """Mithil's ETF board ("Alt ETF Selects", 48 ETFs) for a day (default latest): per ETF 1D / 5D change,
        Buying | Selling $ from 1-minute bars, BSR, Strength, Building, correlation vs QQQ (10 / 20 sessions),
        Stretch, Mo1-3, RelVol, option P/C ratio and IVs. ``sort`` one of bsr, chg_1d, chg_5d, strength,
        building, corr20, stretch, relvol, pc_ratio, iv, rot_score, rs_ratio, rs_mom, rel20 (prefix - = ascending).
        Each row also has the hidden-rotation read vs SPY (quadrant, flow / vol / skew legs, rot_read).
        Descriptor only, DB only.
        """
        with session_factory() as s:
            return etf_board(s, sort, n, day)
