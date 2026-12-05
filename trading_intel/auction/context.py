"""Context loaders for the auction read - created 2026-12-05. Every loader fails soft (a missing source shows as
"no data"; the rest of the page still builds) and names what failed in ``gaps``.

  bars        bars_15m (ES / NQ / SPX / NDX, job futures_bars)
  vol         Cboe daily history (VIX1D VIX9D VIX VIX3M VIX6M VVIX SKEW VXN COR1M DSPX) + FMP ^MOVE; live ^VIX quote
  world       FMP via CVForge: last 30 closes + live quote per market (indices, energy, metals, ags, yields, FX, BTC)
  calendar    ConvexValue economic calendar (US, high / medium impact, with consensus) + scripts/cvxmap/events.json
  rr history  iv_tenor_snapshots 30-day 25-delta risk reversal (percentile of today's chain value)
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import structlog

log = structlog.get_logger(__name__)
ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[2]
EVENTS_JSON = ROOT / "scripts" / "cvxmap" / "events.json"

VOL_NAMES = ("VIX1D", "VIX9D", "VIX", "VIX3M", "VIX6M", "VVIX", "SKEW", "VXN", "COR1M", "DSPX")

# group -> [(label, [FMP symbols to try in order], kind)]  kind: idx / px / yld (move in bp)
WORLD: dict[str, list[tuple[str, list[str], str]]] = {
    "United States": [("S&P 500", ["^GSPC"], "idx"), ("Nasdaq 100", ["^NDX"], "idx"), ("Dow Jones", ["^DJI"], "idx"),
                      ("Russell 2000", ["^RUT"], "idx"), ("Semis (SOX)", ["^SOX"], "idx"),
                      ("ES futures", ["ESUSD"], "px"), ("NQ futures", ["NQUSD"], "px")],
    "Asia-Pacific": [("Nikkei 225", ["^N225"], "idx"), ("KOSPI", ["^KS11"], "idx"), ("Taiwan TAIEX", ["^TWII"], "idx"),
                     ("Hang Seng", ["^HSI"], "idx"), ("Shanghai Comp", ["000001.SS"], "idx"),
                     ("ASX 200", ["^AXJO"], "idx"), ("Nifty 50", ["^NSEI"], "idx")],
    "Europe": [("DAX", ["^GDAXI"], "idx"), ("Euro Stoxx 50", ["^STOXX50E"], "idx"), ("FTSE 100", ["^FTSE"], "idx"),
               ("CAC 40", ["^FCHI"], "idx"), ("SMI", ["^SSMI"], "idx"), ("IBEX 35", ["^IBEX"], "idx")],
    "Energy": [("WTI crude", ["CLUSD"], "px"), ("Brent crude", ["BZUSD"], "px"), ("Gasoline", ["RBUSD"], "px"),
               ("Heating oil", ["HOUSD"], "px"), ("Natural gas", ["NGUSD"], "px")],
    "Metals": [("Gold", ["GCUSD"], "px"), ("Silver", ["SIUSD"], "px"), ("Platinum", ["PLUSD"], "px"),
               ("Palladium", ["PAUSD"], "px"), ("Copper", ["HGUSD"], "px")],
    "Agriculture": [("Corn", ["ZCUSX"], "px"), ("Wheat", ["ZWUSX", "KEUSX"], "px"), ("Soybeans", ["ZSUSX"], "px"),
                    ("Coffee", ["KCUSX"], "px"), ("Sugar", ["SBUSX"], "px"), ("Cocoa", ["CCUSD"], "px")],
    "Government yields": [("US 10-year", ["^TNX"], "yld"), ("US 30-year", ["^TYX"], "yld"),
                          ("US 5-year", ["^FVX"], "yld"), ("US 3-month", ["^IRX"], "yld")],
    "Dollar, FX, crypto, credit": [("Dollar index", ["DX-Y.NYB", "DXUSD"], "px"), ("EUR/USD", ["EURUSD"], "px"),
                                   ("USD/JPY", ["USDJPY"], "px"), ("USD/CHF", ["USDCHF"], "px"),
                                   ("Bitcoin", ["BTCUSD"], "px"), ("High yield (HYG)", ["HYG"], "px")],
}


def _f(v: Any) -> float | None:  # noqa: ANN401
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def load_bars(session: Any, symbol: str, since: datetime) -> list[dict]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models_flow import Bars15m as B

    q = select(B.ts, B.open, B.high, B.low, B.close, B.volume).where(
        B.symbol == symbol, B.source == "fmp", B.ts >= since).order_by(B.ts)
    return [{"ts": t, "open": o, "high": h, "low": lo, "close": c, "volume": v or 0.0}
            for t, o, h, lo, c, v in session.execute(q).all() if h is not None and lo is not None]


def series_stats(hist: Sequence[tuple[date, float]], live: float | None = None) -> dict | None:
    """last / 1-day change / 20-day change / where the last sits in its 20-day range (0-100) + 30 values."""
    vals = [v for _, v in hist]
    if live is not None:
        vals = vals + [live]
    if len(vals) < 2:
        return None
    last, w = vals[-1], vals[-21:]
    lo, hi = min(w), max(w)
    return {"last": round(last, 2), "chg1": round(last - vals[-2], 2),
            "chg1_pct": round(100 * (last / vals[-2] - 1), 1) if vals[-2] else None,
            "chg20_pct": round(100 * (last / vals[-21] - 1), 1) if len(vals) > 20 and vals[-21] else None,
            "pct20": round(100 * (last - lo) / (hi - lo)) if hi > lo else 50, "spark": [round(x, 2) for x in vals[-30:]],
            "date": (hist[-1][0].isoformat() if hist else None), "live": live is not None}


def vol_complex(cboe: Any, cv: Any, gaps: list[str]) -> dict[str, dict]:  # noqa: ANN401
    out: dict[str, dict] = {}
    for name in VOL_NAMES:
        try:
            h = cboe.index_history(name)[-40:] if cboe else []
            s = series_stats(h)
            if s:
                out[name] = s
            else:
                gaps.append(f"Cboe {name}")
        except Exception as exc:  # noqa: BLE001 - one index never sinks the page
            log.warning("auction.vol_failed", name=name, error=str(exc)[:100])
            gaps.append(f"Cboe {name}")
    if cv is not None:
        try:
            raw = cv.fmp("historical-price-eod/light", {"symbol": "^MOVE"}) or []
            h = sorted((date.fromisoformat(str(r["date"])[:10]), float(r["price"])) for r in raw if r.get("price"))[-40:]
            s = series_stats(h)
            if s:
                out["MOVE"] = s
        except Exception as exc:  # noqa: BLE001
            log.warning("auction.move_failed", error=str(exc)[:100])
            gaps.append("MOVE")
        try:
            q = (cv.fmp("quote", {"symbol": "^VIX"}) or [{}])[0]
            px = _f(q.get("price"))
            if px and "VIX" in out:
                prev = out["VIX"]["last"]
                out["VIX"] = {**out["VIX"], "live_px": px, "live_chg_pct": round(100 * (px / prev - 1), 1)}
        except Exception as exc:  # noqa: BLE001
            log.warning("auction.vix_live_failed", error=str(exc)[:100])
    return out


def _closes(cv: Any, sym: str, since: date) -> list[tuple[date, float]]:  # noqa: ANN401
    raw = cv.fmp("historical-price-eod/light", {"symbol": sym, "from": since.isoformat()}) or []
    return sorted((date.fromisoformat(str(r["date"])[:10]), float(r["price"])) for r in raw if _f(r.get("price")))


def _last_trade(cv: Any, sym: str, now: datetime) -> tuple[float, datetime] | None:  # noqa: ANN401
    """Last hourly bar (FMP historical-chart answers for futures, FX and commodities, where ``quote`` does not)."""
    raw = cv.fmp("historical-chart/1hour", {"symbol": sym, "from": (now.date() - timedelta(days=5)).isoformat(),
                                            "to": now.date().isoformat()}) or []
    bars = sorted((str(r["date"])[:19], _f(r.get("close"))) for r in raw if _f(r.get("close")) is not None)
    bars = [(t, c) for t, c in bars if datetime.fromisoformat(t) <= now]
    if not bars:
        return None
    return bars[-1][1], datetime.fromisoformat(bars[-1][0])


def world(cv: Any, now: datetime, gaps: list[str]) -> dict[str, list[dict]]:  # noqa: ANN401
    """Per market: last, move vs the previous session close, 20-day range position, 30 closes. ``open`` False = no
    trade yet today (its last hourly bar is from an earlier day): the page shows "not open" instead of a move bar.
    Built from hourly bars + daily closes (FMP's ``quote`` does not answer for futures / FX / commodities)."""
    out: dict[str, list[dict]] = {}
    if cv is None:
        gaps.append("world tape (CVForge)")
        return out
    for grp, items in WORLD.items():
        rows = []
        for label, syms, kind in items:
            got = None
            for sym in syms:
                try:
                    lt = _last_trade(cv, sym, now)
                    if lt is None:
                        continue
                    px, t_last = lt
                    hist = [h for h in _closes(cv, sym, now.date() - timedelta(days=60)) if h[0] < t_last.date()]
                    prev = hist[-1][1] if hist else None
                    move = ((px - prev) * 100 if kind == "yld" else 100 * (px / prev - 1)) if prev else None
                    st = series_stats(hist[-30:], px) or {}
                    got = {"label": label, "symbol": sym, "kind": kind, "last": px, "move": move,
                           "open": t_last.date() >= now.date(), "pct20": st.get("pct20"), "spark": st.get("spark") or []}
                    break
                except Exception as exc:  # noqa: BLE001
                    log.warning("auction.world_failed", symbol=sym, error=str(exc)[:80])
            if got:
                rows.append(got)
        if rows:
            out[grp] = rows
        else:
            gaps.append(f"world tape {grp}")
    return out


def calendar(app: Any, today: date, gaps: list[str], days: int = 14) -> list[dict]:  # noqa: ANN401
    """US high / medium-impact releases (with consensus where the vendor has it) + our own events.json."""
    out: list[dict] = []
    if app is not None:
        try:
            if not getattr(app, "_logged_in", True):
                app.login()
            data = app.economic_calendar(days=days)
            block = data.get("data") if isinstance(data, dict) else None
            rows = block[1] if isinstance(block, list) and len(block) > 1 and isinstance(block[1], list) else (
                block if isinstance(block, list) else [])
            for r in rows:
                if not isinstance(r, list) or len(r) < 9:
                    continue
                ctry, imp, name = str(r[1]), str(r[8]), str(r[2])
                if ctry.upper() not in ("US", "USA", "UNITED STATES") or imp not in ("High", "Medium"):
                    continue
                if any(w in name.lower() for w in SKIP_EVENTS):
                    continue
                out.append({"when": utc_to_et(str(r[0])), "event": name[:60], "est": r[5], "prev": r[4],
                            "impact": imp, "src": "convex"})
        except Exception as exc:  # noqa: BLE001
            log.warning("auction.econ_failed", error=str(exc)[:100])
            gaps.append("ConvexValue economic calendar")
    try:
        ev = json.loads(EVENTS_JSON.read_text(encoding="utf-8")).get("events") or []
        for e in ev:
            d = str(e.get("date") or "")[:10]
            if d and today.isoformat() <= d <= (today + timedelta(days=days)).isoformat():
                out.append({"when": d + (" " + str(e["time"]) if e.get("time") else ""),
                            "event": str(e.get("name") or e.get("label") or e.get("event") or "")[:60],
                            "est": None, "prev": None, "impact": "High", "src": "events.json"})
    except (OSError, ValueError):
        gaps.append("events.json")
    seen, keep = set(), []
    for x in sorted(out, key=lambda x: x["when"]):
        k = (x["when"][:10], x["event"].lower()[:18])
        if k not in seen:
            seen.add(k)
            keep.append(x)
    return keep


SKIP_EVENTS = ("cftc", "speculative net", "api weekly", "baker hughes", "redbook")


def utc_to_et(when: str) -> str:
    """ConvexValue's calendar time is UTC ('2026-12-08T13:30' = 08:30 ET) -> 'YYYY-MM-DD HH:MM' Eastern."""
    try:
        t = datetime.fromisoformat(when[:16].replace(" ", "T")).replace(tzinfo=ZoneInfo("UTC"))
    except ValueError:
        return when[:16]
    return t.astimezone(ET).strftime("%Y-%m-%d %H:%M")


def rr_history(session: Any, symbol: str) -> list[float]:  # noqa: ANN401
    """Last 60 sessions of the 30-day 25-delta risk reversal in vol points (iv_tenor_snapshots)."""
    try:
        from trading_intel.mcp import extra_tools as et

        rows = (et.get_iv_tenor(session, symbols=[symbol], tenor_dte=30, days=90) or {}).get("rows") or []
        return [100 * float(r["rr_25d"]) for r in rows if _f(r.get("rr_25d")) is not None][-60:]
    except Exception as exc:  # noqa: BLE001
        log.warning("auction.rr_hist_failed", error=str(exc)[:100])
        return []


def cross_evidence(w: dict[str, list[dict]]) -> list[dict]:
    """Cross-asset bullets from the world tape (same up / down / both weighing as read.evidence)."""
    def avg(grp: str, names: Sequence[str]) -> float | None:
        xs = [r["move"] for r in w.get(grp, []) if r["label"] in names and r.get("move") is not None]
        return sum(xs) / len(xs) if xs else None

    out: list[dict] = []
    asia = avg("Asia-Pacific", ("Nikkei 225", "KOSPI", "Taiwan TAIEX"))
    if asia is not None and abs(asia) >= 0.5:
        out.append({"dir": "down" if asia < 0 else "up",
                    "head": f"Asia {'sold' if asia < 0 else 'bought'} tech-heavy markets.",
                    "text": ", ".join(f"{r['label']} {r['move']:+.1f}%" for r in w.get("Asia-Pacific", [])[:4]
                                      if r.get("move") is not None) + "."})
    eu = avg("Europe", ("DAX", "Euro Stoxx 50", "FTSE 100", "CAC 40"))
    if eu is not None:
        out.append({"dir": "up" if eu > 0.1 else "down" if eu < -0.1 else "both",
                    "head": "Europe " + ("is green." if eu > 0.1 else "is red." if eu < -0.1 else "is flat."),
                    "text": ", ".join(f"{r['label']} {r['move']:+.2f}%" for r in w.get("Europe", [])[:4]
                                      if r.get("move") is not None) + "."})
    liq = [r for g in ("Metals", "Dollar, FX, crypto, credit") for r in w.get(g, [])
           if r["label"] in ("Gold", "Silver", "Bitcoin") and r.get("move") is not None]
    if liq and sum(r["move"] for r in liq) / len(liq) <= -1:
        out.append({"dir": "down", "head": "Liquid assets are being sold.",
                    "text": ", ".join(f"{r['label']} {r['move']:+.1f}%" for r in liq) + "."})
    hi = [r for g in ("Government yields", "Dollar, FX, crypto, credit") for r in w.get(g, [])
          if r["label"] in ("US 10-year", "Dollar index") and (r.get("pct20") or 0) >= 90]
    if hi:
        out.append({"dir": "down", "head": "Yields / the dollar are at their 20-day highs.",
                    "text": ", ".join(f"{r['label']} {r['last']:.2f} ({r['pct20']}% of its range)" for r in hi) + "."})
    return out
