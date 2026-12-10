"""FRED macro client — VIX and credit spreads.

The only module that talks to FRED (CLAUDE.md rule 1: vendor calls live in
``clients/``). Wraps ``fredapi`` so the rest of the system consumes plain
floats / pandas Series and never imports the vendor SDK directly.

Series used (all free, daily):
- ``VIXCLS``      — CBOE VIX close
- ``BAMLH0A0HYM2`` — ICE BofA US High-Yield OAS (credit stress)
- ``BAMLC0A0CM``  — ICE BofA US Corporate (IG) OAS

NOTE: MOVE (Treasury vol) is **not** freely available on FRED — it is left as
``None`` here; wire a dedicated source later if wanted. Descriptive macro inputs
only (FlashAlpha rule 4).
"""

from __future__ import annotations

import pandas as pd
import structlog

from trading_intel.config import Settings

log = structlog.get_logger(__name__)

VIX_SERIES = "VIXCLS"
HY_OAS_SERIES = "BAMLH0A0HYM2"
IG_OAS_SERIES = "BAMLC0A0CM"


class FredClient:
    """Thin wrapper over ``fredapi.Fred``. Inject ``fred`` in tests to avoid HTTP."""

    def __init__(self, settings: Settings, *, fred: object | None = None) -> None:
        if fred is not None:
            self._fred = fred
        else:
            from fredapi import Fred  # lazy: tests inject a fake and skip the SDK

            self._fred = Fred(api_key=settings.FRED_API_KEY.get_secret_value())

    def series(self, series_id: str) -> pd.Series:
        """Full daily series for ``series_id`` (NaNs dropped), oldest first."""
        s = self._fred.get_series(series_id)
        return pd.Series(dtype="float64") if s is None else pd.Series(s).dropna()

    def observations(self, series_id: str, start: str = "1985-01-01") -> list[dict]:
        """2026-12-10 (macro_series job): every observation of ``series_id`` from ``start`` as
        ``{"date", "value", "available_date"}`` (available_date = FRED realtime_start of the value, no look-ahead).
        Missing values ('.') are skipped. One plain GET (fredapi drops realtime_start). Raises DataSourceError."""
        import datetime as _dt

        import httpx

        from trading_intel.errors import DataSourceError

        key = getattr(self._fred, "api_key", None)
        if not key:
            raise DataSourceError("FRED api key missing")
        try:
            r = httpx.get(
                "https://api.stlouisfed.org/fred/series/observations",
                params={"series_id": series_id, "api_key": key, "file_type": "json",
                        "observation_start": start, "limit": 100000},
                timeout=60.0,
            )
            r.raise_for_status()
            rows = r.json().get("observations") or []
        except Exception as exc:  # noqa: BLE001 - boundary: re-raised as our error
            raise DataSourceError(f"FRED {series_id}: {str(exc)[:160]}") from exc
        out = []
        for o in rows:
            try:
                v = float(o["value"])
                out.append({"date": _dt.date.fromisoformat(o["date"]), "value": v,
                            "available_date": _dt.date.fromisoformat(o["realtime_start"])
                            if o.get("realtime_start") else None})
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def release_dates(self, release_id: int) -> list:
        """Every date a FRED release was published (e.g. 10 = CPI), oldest first. Used by the
        event-day tool (2026-11-10). ``fredapi`` has no wrapper for this endpoint, so it is one
        plain GET with the same key; returns [] on any failure (logged)."""
        import datetime as _dt

        import httpx

        key = getattr(self._fred, "api_key", None)
        if not key:
            return []
        try:
            r = httpx.get(
                "https://api.stlouisfed.org/fred/release/dates",
                params={"release_id": release_id, "api_key": key, "file_type": "json",
                        "include_release_dates_with_no_data": "false", "limit": 10000},
                timeout=30.0,
            )
            r.raise_for_status()
            rows = r.json().get("release_dates") or []
        except Exception as exc:  # noqa: BLE001 - reported, caller sees an empty list
            log.warning("fred.release_dates_failed", release_id=release_id, error=str(exc)[:200])
            return []
        return sorted({_dt.date.fromisoformat(x["date"]) for x in rows if x.get("date")})

    def latest(self, series_id: str) -> float | None:
        s = self.series(series_id)
        return float(s.iloc[-1]) if not s.empty else None

    def vix_with_sd20(self) -> tuple[float | None, float | None]:
        """Latest VIX close + its trailing 20-observation standard deviation."""
        s = self.series(VIX_SERIES)
        if s.empty:
            return None, None
        last = float(s.iloc[-1])
        sd20 = float(s.tail(20).std(ddof=0)) if len(s) >= 2 else None
        return last, sd20

    def credit_spreads(self) -> tuple[float | None, float | None]:
        """Latest (HY OAS, IG OAS)."""
        return self.latest(HY_OAS_SERIES), self.latest(IG_OAS_SERIES)
