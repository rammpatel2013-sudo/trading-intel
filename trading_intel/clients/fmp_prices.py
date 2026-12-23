"""Daily bars from FMP via the CVForge passthrough - the only price source since the Yahoo exit.

Step 1 (2026-11-13): FMP first, Yahoo as a logged fallback. Step 2 (2026-11-14, Mithil
"why we still use yahoo we have cvforge"): the fallback and Yahoo are gone; every job that
needs daily OHLCV uses ``fmp_price_source()`` (``FmpPriceSource`` on the CVForge key).
The 11/14 check (scripts run on the NAS): 665/746 stored symbols matched FMP within 0.2%;
the rest were stale stored rows, thin OTC/ADR names and corporate actions - none a blocker.
Rule 1: only ``clients/`` talks to vendors.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import structlog

from trading_intel.errors import DataSourceError
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)
_FMP_SYMBOL_MAP = {"SPX": "^GSPC", "TSX": "^GSPTSE", "VIX": "^VIX", "NDX": "^NDX", "RUT": "^RUT", "DJI": "^DJI", "IXIC": "^IXIC", "NYA": "^NYA"}
_COLUMNS = ("date", "open", "high", "low", "close", "volume")
_ET = ZoneInfo("America/New_York")
#: After this ET time the day's quote is the session's close for an index (cash indices stop at 16:00).
_CLOSE_DONE = time(16, 5)
_PERIOD_DAYS = {"5d": 10, "1mo": 35, "3mo": 100, "6mo": 190, "1y": 370, "2y": 735, "5y": 1830,
                "10y": 3660, "max": 36500}


class FmpPriceSource:
    """``PriceDataSource`` backed by FMP end-of-day bars (CVForge passthrough)."""

    def __init__(self, cvforge: object, *, symbol_map: dict[str, str] | None = None) -> None:
        self._cv = cvforge
        self._map = symbol_map or dict(_FMP_SYMBOL_MAP)

    def vendor_symbol(self, symbol: str) -> str:
        return self._map.get(symbol.upper(), symbol.upper())

    def daily_history(self, symbol: str, *, period: str = "5y") -> pd.DataFrame:
        start = eastern_today() - timedelta(days=_PERIOD_DAYS.get(period, 1830))
        try:
            data = self._cv.fmp("historical-price-eod/full",  # type: ignore[attr-defined]
                                {"symbol": self.vendor_symbol(symbol), "from": start.isoformat()})
        except Exception as exc:  # noqa: BLE001 - vendor boundary: re-raise as our error
            raise DataSourceError(f"FMP history failed for {symbol!r}: {exc}") from exc
        rows = data if isinstance(data, list) else (data or {}).get("historical") or []
        rows = [r for r in rows if isinstance(r, dict) and r.get("close") is not None]
        if not rows:
            return pd.DataFrame(columns=_COLUMNS)
        df = pd.DataFrame(rows)
        for c in _COLUMNS:
            if c not in df.columns:
                df[c] = 0 if c == "volume" else None
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
        out = df[list(_COLUMNS)].dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
        return self._with_today(symbol, _drop_partial_today(out))

    def _with_today(self, symbol: str, out: pd.DataFrame) -> pd.DataFrame:
        """2026-11-24: FMP's end-of-day history for a cash index (^GSPC) can lag the close - the 16:xx run
        on 11/23 got no 11/23 SPX bar at all, so every SPX read (brief tape, price board, map grade) sat on
        11/20 for a day. For a mapped index, after 16:05 ET, append today's bar from the FMP quote when the
        history does not have it yet. The next run rewrites the newest bars with the official row."""
        if symbol.upper() not in self._map:
            return out
        now = datetime.now(_ET)
        today = now.date()
        if now.time() < _CLOSE_DONE or (not out.empty and out["date"].iloc[-1].date() >= today):
            return out
        bar = self.today_bar(symbol, today)
        if bar is None:
            return out
        add = pd.DataFrame([bar])
        add["date"] = pd.to_datetime(add["date"]).dt.normalize()
        log.info("fmp_prices.today_from_quote", symbol=symbol, date=today.isoformat(), close=bar["close"])
        return pd.concat([out, add[list(_COLUMNS)]], ignore_index=True) if not out.empty else add[list(_COLUMNS)]


    def today_bar(self, symbol: str, day: object) -> dict | None:
        """One name's daily bar from the FMP quote, None when the call fails or the quote is not from ``day``."""
        try:
            data = self._cv.fmp("quote", {"symbol": self.vendor_symbol(symbol)})  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001 - the history still stands without today's bar
            log.warning("fmp_prices.quote_failed", symbol=symbol, error=str(exc)[:120])
            return None
        q = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
        return quote_bar(q, day) if isinstance(q, dict) else None


def _drop_partial_today(out: pd.DataFrame) -> pd.DataFrame:
    """2026-12-10: during the session FMP's end-of-day history already carries TODAY's row (the live, partial
    bar). A daytime run (backfill / seed / manual) filed it as a settled bar (NYA, SMH, IXIC 12/10 at ~13:40 ET).
    Before 16:05 ET today's row is dropped; after the close it is kept (the evening run files the real bar)."""
    now = datetime.now(_ET)
    if out.empty or now.time() >= _CLOSE_DONE:
        return out
    return out[out["date"].dt.date < now.date()].reset_index(drop=True)


def quote_bar(q: dict, day: object) -> dict | None:
    """A daily bar from an FMP quote row, only when the quote's own timestamp is ``day`` (never file a
    stale quote from an earlier session under today)."""
    price = q.get("price")
    ts = q.get("timestamp")
    if price in (None, 0) or ts is None:
        return None
    try:
        if datetime.fromtimestamp(float(ts), _ET).date() != day:
            return None
    except (TypeError, ValueError, OSError):
        return None
    o = q.get("open") or price
    hi = q.get("dayHigh") or max(float(o), float(price))
    lo = q.get("dayLow") or min(float(o), float(price))
    return {"date": day.isoformat(), "open": float(o), "high": float(hi), "low": float(lo),  # type: ignore[attr-defined]
            "close": float(price), "volume": float(q.get("volume") or 0)}


def fmp_price_source(settings: object | None = None, *, timeout: float = 30.0) -> FmpPriceSource:
    """The default ``PriceDataSource``: FMP bars on the CVForge key (composition helper)."""
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings

    return FmpPriceSource(CVForgeClient(settings or get_settings(), timeout=timeout))  # type: ignore[arg-type]
