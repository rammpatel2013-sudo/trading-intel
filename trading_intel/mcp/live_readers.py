"""Live readers for three MCP tools whose database tables stopped being fed (2026-12-10).

``get_live_gex``, ``get_intraday_flow`` and ``get_vol_drift`` used to read the ``live_gex`` and
``intraday_flow`` tables. The DSM jobs that filled them (live_gex, trading-intel intraday) are
switched off on purpose - the cockpit's own files replaced them - so the tools came back empty.
They now read the SAME file the cockpit reads (``live.json``, rewritten every minute by the cvxmap
containers), so Claude sees what Mithil sees:

* ``live_gex_from``      - dealer gamma by strike, walls, total (0DTE book, naive sign).
* ``intraday_flow_from`` - one point a minute for the last 2 hours (gamma, delta, vanna, charm,
  calls / puts traded, straddle) + today's volume by strike.
* ``vol_drift_from``     - how much price really moved today (1-minute bars, FMP via CVForge, one
  call) against what the 0DTE options price (the cockpit's live ATM IV).

Pure functions take the parsed file / bars so tests need no network. No database, no Convex call.
Descriptive, never a signal (rule 4).
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from trading_intel.mcp.cockpit_live import _num, fetch_json

LIVE_SYMBOLS = ("SPX", "SPY", "QQQ")
BOOK = "0DTE, strikes within +-20 steps of spot; naive sign (dealers long calls, short puts) = cockpit OI basis"
SOURCE = "cockpit live.json (rewritten every minute)"
UNITS = "$bn of dealer delta per 1% move (gamma), $bn of delta (delta), $bn per 1 vol pt (vanna), $bn per day (charm)"
FMP_SYM = {"SPX": "^GSPC"}   # FMP name for the cash index; SPY / QQQ go as-is
RTH_MIN = 390                # minutes in a regular session
HOT = 0.02                   # 2 vol pts either way = "hotter" / "cooler" than priced


# ============================================================ helpers
def _block(live: dict | None, sym: str) -> tuple[dict | None, str | None]:
    d = (live or {}).get(sym) or {}
    if not d.get("rows") or not _num(d.get("spot")):
        if sym not in LIVE_SYMBOLS:
            return None, f"{sym} is not on the live map - it covers {', '.join(LIVE_SYMBOLS)} only"
        return None, f"no live rows for {sym} yet (the cockpit fills from 09:30 ET)"
    return d, None


def _ser_val(row: list, i: int) -> float | None:
    return round(_num(row[i]), 4) if len(row) > i and _num(row[i]) is not None else None


# ============================================================ gamma by strike
def live_gex_from(live: dict | None, symbol: str) -> dict[str, Any]:
    """Dealer gamma by strike from the cockpit's live 0DTE book. ``net_gex`` > 0 = dealers long
    gamma at that strike (they damp moves there), < 0 = short (moves can run)."""
    sym = symbol.strip().upper()
    d, why = _block(live, sym)
    if d is None:
        return {"symbol": sym, "found": False, "by_strike": [], "count": 0, "reason": why}
    rows = sorted(d["rows"], key=lambda r: _num(r.get("k")) or 0)
    by_strike = [{"strike": _num(r.get("k")), "net_gex": round(_num(r.get("gex")) or 0, 4),
                  "call_gex": round(_num(r.get("cGEX")) or 0, 4), "put_gex": round(-(_num(r.get("pGEX")) or 0), 4)}
                 for r in rows if _num(r.get("k"))]
    cw = max(rows, key=lambda r: _num(r.get("cGEX")) or 0)
    pw = max(rows, key=lambda r: _num(r.get("pGEX")) or 0)
    return {"symbol": sym, "found": True, "as_of": live.get("ts"), "spot": _num(d.get("spot")),
            "expiry": d.get("exp"), "net_gex_total": round(sum(x["net_gex"] for x in by_strike), 3),
            "call_wall": _num(cw.get("k")), "put_wall": _num(pw.get("k")),
            "by_strike": by_strike, "count": len(by_strike),
            "book": BOOK, "units": "net_gex = $bn of dealer delta per 1% move", "source": SOURCE}


# ============================================================ intraday build
def intraday_flow_from(live: dict | None, symbol: str) -> dict[str, Any]:
    """How the 0DTE book built over the last 2 hours (one point a minute) and where today's
    volume traded by strike."""
    sym = symbol.strip().upper()
    d, why = _block(live, sym)
    if d is None:
        return {"symbol": sym, "found": False, "by_strike": [], "series": [], "reason": why}
    spot_at = {x[0]: _num(x[1]) for x in (d.get("tl") or []) if isinstance(x, list) and len(x) > 1}
    series = []
    for x in d.get("ser") or []:
        if not isinstance(x, list) or not x:
            continue
        series.append({"ts": x[0], "spot": spot_at.get(x[0]),
                       "net_gex_bn": _ser_val(x, 1), "net_dex_bn": _ser_val(x, 2),
                       "vanna_bn": _ser_val(x, 3), "charm_bn": _ser_val(x, 4),
                       "calls_traded": _ser_val(x, 6), "puts_traded": _ser_val(x, 7), "straddle": _ser_val(x, 8)})
    rows = sorted(d["rows"], key=lambda r: _num(r.get("k")) or 0)
    by_strike = []
    for r in rows:
        k = _num(r.get("k"))
        if not k:
            continue
        cv, pv = _num(r.get("cV")) or 0, _num(r.get("pV")) or 0
        by_strike.append({"strike": k, "volume": cv + pv, "call_volume": cv, "put_volume": pv,
                          "gamma_vol": round(_num(r.get("gexV")) or 0, 4), "net_gex": round(_num(r.get("gex")) or 0, 4)})
    return {"symbol": sym, "found": True, "as_of": live.get("ts"), "spot": _num(d.get("spot")),
            "window": f"{series[0]['ts']}-{series[-1]['ts']}" if series else None,
            "series": series, "by_strike": by_strike, "count": len(by_strike),
            "book": BOOK, "units": UNITS + "; gamma_vol = gamma weighted by today's volume (calls - puts)",
            "note": "series = last 2 hours, one point a minute (the cockpit keeps no more); by_strike = whole session",
            "source": SOURCE}


# ============================================================ real moves vs priced
def _rth_closes(bars: list[dict], day: date) -> list[float]:
    d = day.isoformat()
    out = []
    for b in bars or []:
        t = str(b.get("t") or "")
        if t[:10] == d and "09:30" <= t[11:16] < "16:00" and _num(b.get("c")):
            out.append(float(b["c"]))
    return out


def _rv(closes: list[float]) -> float | None:
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 2:
        return None
    m = sum(rets) / len(rets)
    var = sum((r - m) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(252 * RTH_MIN)


def vol_drift_from(live: dict | None, symbol: str, bars: list[dict] | None, day: date) -> dict[str, Any]:
    """Today's real movement (annualized, from 1-minute closes) against the 0DTE ATM IV the cockpit
    shows. Falls back to the cockpit's own last-2-hours price path when the bars are missing."""
    sym = symbol.strip().upper()
    d, why = _block(live, sym)
    if d is None:
        return {"symbol": sym, "found": False, "reason": why}
    closes, src, window = _rth_closes(bars or [], day), "1-minute bars since the open (FMP via CVForge)", "session"
    if len(closes) < 10:
        tl = [x for x in (d.get("tl") or []) if isinstance(x, list) and len(x) > 1 and _num(x[1])]
        closes = [float(x[1]) for x in tl]
        src, window = "cockpit price path (last 2 hours only - bars unavailable)", (f"{tl[0][0]}-{tl[-1][0]}" if tl else None)
    if len(closes) < 10:
        return {"symbol": sym, "found": False, "reason": "fewer than 10 prices today (pre-open, or bars and cockpit both empty)"}
    rv, iv = _rv(closes), _num(d.get("iv"))
    drift = round(rv - iv, 4) if rv is not None and iv else None
    label = None if drift is None else ("tape hotter than priced" if drift > HOT
                                        else "tape cooler than priced" if drift < -HOT else "in line")
    return {"symbol": sym, "found": True, "as_of": live.get("ts"), "day": day.isoformat(), "window": window,
            "n_ticks": len(closes) - 1, "intraday_rv_annualized": round(rv, 4) if rv is not None else None,
            "atm_iv_0dte": round(iv, 4) if iv else None, "vol_drift": drift, "drift_label": label,
            "plain": (f"price moved like {rv * 100:.0f}% vol; 0DTE options price {iv * 100:.0f}%" if rv is not None and iv else None),
            "units": "annualized vol (decimal)", "rv_source": src, "iv_source": SOURCE}


# ============================================================ fetch (used by the tool wrappers)
def load_live(settings: Any = None) -> tuple[dict | None, str | None]:
    if settings is None:
        from trading_intel.config import get_settings
        settings = get_settings()
    return fetch_json(settings, "live.json")


def load_bars(symbol: str, settings: Any = None) -> list[dict]:
    """Today's 1-minute bars (one CVForge call). Empty list on any failure - the caller falls back."""
    from trading_intel.mcp.bars_tools import _cv, bars
    if settings is None:
        from trading_intel.config import get_settings
        settings = get_settings()
    sym = symbol.strip().upper()
    try:
        out = bars(_cv(settings), FMP_SYM.get(sym, sym), "1min", days=1)
    except Exception:  # vendor trouble must not break the tool
        return []
    return out.get("bars") or []
