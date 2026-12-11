"""optionsdata.ai REST client (batch5, 2026-12-01) - the small slice the wall read + minute-series save need.

Same ConvexValue backend (OI matched Convex 40/40 strikes, 11/05), plus bid / ask and buy / sell volume per contract.
Probed 12/01 with Mithil's key:
  GET /underlyings/{sym}                     -> term rows (record=term) list every listed expiration
  GET /chains/{sym}?expiration=&strike_min=&strike_max=
        -> stacked CSV, one ``record`` per row, joined on ``iid``:
           contract (strike, right, expiration, OCC symbol), option_analytics (iv, mid, delta, gamma),
           quote (bid, ask), trade (vendor_day_volume), oi (open_interest);
           exposure rows (level=strike, gamma_dollar_oi per strike) come back for EVERY strike of the expiry even
           with the strike filter - so one narrow call also gives the whole expiry's wall map.
  GET /option_analytics/{iid}/series?underlying=&start=&end=&fields=bucket_end,iv,mid,delta   (minute buckets)
  GET /quote/{iid}/series?underlying=&start=&end=&fields=bucket_end,bid,ask
        bucket_end = epoch ns; history from ~10/20/2026; one trade date per request; retention not promised.
Limits measured 11/30: ~520-590 req/min sustained with <= 6 in flight (12 in flight -> 429).
Key: settings.OPTIONSDATA_API_KEY (or env OPTIONSDATA_API_KEY). Rule 1: every optionsdata.ai call goes through here
(scripts/od_nightly.py predates this and stays standard-library on purpose).
"""

from __future__ import annotations

import csv
import io
import os
import threading
import time
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import httpx

BASE = "https://api.optionsdata.ai/v1"
ET = ZoneInfo("America/New_York")
MAX_IN_FLIGHT = 6


class OptionsDataError(RuntimeError):
    pass


class OptionsDataClient:
    def __init__(self, settings=None, *, key: str | None = None, timeout: float = 30.0) -> None:  # noqa: ANN001
        k = key
        if k is None and settings is not None:
            v = getattr(settings, "OPTIONSDATA_API_KEY", None)
            k = v.get_secret_value() if hasattr(v, "get_secret_value") else v
        k = k or os.environ.get("OPTIONSDATA_API_KEY", "")
        if not k:
            raise OptionsDataError("OPTIONSDATA_API_KEY missing")
        self._http = httpx.Client(base_url=BASE, timeout=timeout,
                                  headers={"Authorization": f"Bearer {k}", "Accept": "text/csv"})
        self._sem = threading.BoundedSemaphore(MAX_IN_FLIGHT)
        self.calls = 0

    def rows(self, path: str, **query) -> list[dict]:
        q = {k: v for k, v in query.items() if v is not None}
        last = None
        for attempt in range(4):
            with self._sem:
                try:
                    r = self._http.get(path, params=q)
                    self.calls += 1
                except httpx.HTTPError as exc:
                    last = exc
                    r = None
            if r is not None and r.status_code == 200:
                text = r.text
                if text.startswith("{"):
                    raise OptionsDataError(text[:200])
                return list(csv.DictReader(io.StringIO(text)))
            if r is not None and r.status_code not in (429, 500, 502, 503, 504):
                raise OptionsDataError(f"{r.status_code} {r.text[:200]}")
            last = last or OptionsDataError(f"{r.status_code if r is not None else 'net'}")
            time.sleep(1.5 * (attempt + 1))
        raise OptionsDataError(f"gave up on {path}: {last}")

    # ── endpoints ──
    def expirations(self, symbol: str) -> list[date]:
        rows = self.rows(f"/underlyings/{symbol}")
        return sorted({date.fromisoformat(r["expiration"]) for r in rows
                       if r.get("record") == "term" and r.get("expiration")})

    def chain(self, symbol: str, expiration: date, strike_min: float | None = None,
              strike_max: float | None = None) -> list[dict]:
        return self.rows(f"/chains/{symbol}", expiration=expiration.isoformat(),
                         strike_min=None if strike_min is None else f"{strike_min:g}",
                         strike_max=None if strike_max is None else f"{strike_max:g}")

    def series(self, iid: int, underlying: str, start: datetime, end: datetime, kind: str = "option_analytics",
               fields: str | None = None) -> list[dict]:
        fields = fields or ("bucket_end,iv,mid,delta" if kind == "option_analytics" else "bucket_end,bid,ask")
        return self.rows(f"/{kind}/{iid}/series", underlying=underlying, start=_iso_utc(start), end=_iso_utc(end),
                         fields=fields)


def _iso_utc(t: datetime) -> str:
    if t.tzinfo is None:
        t = t.replace(tzinfo=ET)
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ns_to_et(ns: str | int) -> datetime:
    """bucket_end / calc_time (epoch ns) -> naive Eastern minute."""
    t = datetime.fromtimestamp(int(ns) / 1e9, tz=timezone.utc).astimezone(ET)
    return t.replace(tzinfo=None, second=0, microsecond=0)


def _f(x) -> float | None:  # noqa: ANN001
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def contracts(rows: list[dict]) -> dict[int, dict]:
    """Join the stacked records into one dict per contract iid: strike, right, iv, mid, delta, bid, ask, volume, oi."""
    out: dict[int, dict] = {}
    for r in rows:
        rec = r.get("record")
        try:
            iid = int(r.get("iid") or 0)
        except ValueError:
            continue
        if rec == "contract":
            out.setdefault(iid, {})
            out[iid].update(iid=iid, strike=_f(r.get("strike")), right=(r.get("right") or "")[:1].upper(),
                            expiration=r.get("expiration"), occ=r.get("symbol"), root=r.get("root") or "")
        elif rec == "option_analytics":
            # 2026-12-10 (Auction tab NDX levels): + gamma and minutes to expiry
            out.setdefault(iid, {}).update(iv=_f(r.get("iv")), mid=_f(r.get("mid")), delta=_f(r.get("delta")),
                                           fwd=_f(r.get("forward")), gamma=_f(r.get("gamma")),
                                           tau_min=_f(r.get("tau_minutes")))
        elif rec == "quote":
            # 2026-12-10: + the quote's own time (epoch ns) - how fresh the vendor's book is
            qt = max((_f(r.get(k)) or 0.0) for k in ("bid_time", "ask_time", "event_time"))
            out.setdefault(iid, {}).update(bid=_f(r.get("bid")), ask=_f(r.get("ask")), quote_ns=qt or None)
        elif rec == "trade":
            out.setdefault(iid, {}).update(volume=_f(r.get("vendor_day_volume")))
        elif rec == "oi":
            out.setdefault(iid, {}).update(oi=_f(r.get("open_interest")))
    return {k: v for k, v in out.items() if v.get("strike") is not None}


def strike_gamma(rows: list[dict]) -> dict[tuple[float, str], float]:
    """{(strike, 'C'|'P'): gamma $ OI} from the exposure rows (level=strike, basis=oi)."""
    out: dict[tuple[float, str], float] = {}
    for r in rows:
        if r.get("record") != "exposure" or r.get("level") != "strike" or (r.get("basis") or "oi") != "oi":
            continue
        k, g = _f(r.get("strike")), _f(r.get("gamma_dollar_oi"))
        if k is None or g is None:
            continue
        out[(k, (r.get("right") or "")[:1].upper())] = g
    return out
