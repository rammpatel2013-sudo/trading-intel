"""One evening Convex chain per name, shared by the four evening jobs (batch5 fix 3, 2026-12-01).

Before: chain_snapshot (40 expiries, +-30%), oi_chain_eod (40, +-20%), gex_rolling (40, +-20% + a spot call) and
greeks_snapshot (3 expiries, +-15% + a spot call) each pulled the same names from ConvexValue after the close -
four pulls (plus two spot calls) per name for ~576 names, ~3 hours of the 10-calls-a-minute budget.

Now: the FIRST of them to ask for a name pulls the widest chain once (40 expiries, +-30%, + spot) and parks it in
``reports/.chain_cache/<session day>/<SYMBOL>.pkl``; every later ask - in the same process or a later job that
evening - is cut out of that frame in memory:
  * ``chain_long(n, r)``   -> the first ``n`` expiries, strikes within +-``r`` of spot
  * ``chain(exps, r)``     -> the expiries at those 1-based positions (same order the vendor serves them)
  * ``_spot``              -> the spot taken with the wide pull
  * ``exposures(exps)``    -> the client's own maths run on the cut chain + cached spot
  * ``prefetch_spots(syms)`` (2026-12-02) -> one price call per SPOT_CHUNK names up front, so a fresh pull costs
    ONE Convex call (the chain) instead of two (chain + price). 12/01: greeks_snapshot made 662 pulls x 2 calls =
    1,324 calls at the 7/min cap = 188 min.
Anything wider than the parked frame, any other method, and every call during the session (before the close)
goes straight to the real client - so live / intraday callers never see a parked frame.

The parked files are same-evening only (keyed by the session day) and days older than KEEP_DAYS are deleted.
If the folder is not shared between containers the cache simply misses and the job pulls as before.
Descriptors only; no AI.
"""

from __future__ import annotations

import os
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import structlog

log = structlog.get_logger(__name__)

WIDE_EXPS = 40
WIDE_RANGE = 0.30
KEEP_DAYS = 3
SPOT_CHUNK = 50          # names per batched price call
_EPS = 1e-9


def cache_root() -> Path:
    env = os.environ.get("TI_CHAIN_CACHE")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "reports" / ".chain_cache"


def _after_close(now: datetime) -> date | None:
    """The session day when ``now`` is after that session's close, else None (pass-through)."""
    from trading_intel.etf_flows.close_flow import session_close
    from trading_intel.timeutils import is_trading_session

    n = now.replace(tzinfo=None)
    d = n.date()
    if not is_trading_session(d):
        return None
    return d if n >= datetime.combine(d, session_close(d)) else None


def _exp_key(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce")


def slice_chain(wide: pd.DataFrame, spot: float | None, *, first: int | None = None,
                positions: tuple[int, ...] | None = None, rng: float | None = None) -> pd.DataFrame:
    """Cut a narrower chain out of the parked wide one (expiries by count or 1-based position, strikes by range)."""
    if wide is None or wide.empty:
        return wide
    exps = sorted(wide["expiration"].dropna().unique(), key=lambda x: pd.Timestamp(x))
    if positions is not None:
        keep = {exps[p - 1] for p in positions if 1 <= p <= len(exps)}
    elif first is not None:
        keep = set(exps[:first])
    else:
        keep = set(exps)
    out = wide[wide["expiration"].isin(keep)]
    if rng is not None and spot and spot > 0:
        k = pd.to_numeric(out["strike"], errors="coerce")
        out = out[(k / spot - 1.0).abs() <= rng + _EPS]
    return out.reset_index(drop=True)


class SharedChainSource:
    """Wraps a ConvexClient; see the module doc. ``stats`` = {"hit", "pull", "pass"} for the job's done line."""

    def __init__(self, inner, *, now: datetime | None = None, root: Path | None = None,  # noqa: ANN001
                 wide_exps: int = WIDE_EXPS, wide_range: float = WIDE_RANGE) -> None:
        from trading_intel.timeutils import eastern_now

        self._inner = inner
        self._day = _after_close(now or eastern_now())
        self._root = Path(root) if root else cache_root()
        self._wide_exps, self._wide_range = wide_exps, wide_range
        self._mem: tuple[str, pd.DataFrame, float | None] | None = None
        self.stats = {"hit": 0, "pull": 0, "pass": 0}
        self._spots: dict[str, float] = {}
        if self._day is not None:
            self._prune()

    # everything we do not cut out of the parked frame goes to the real client
    def __getattr__(self, name: str):  # noqa: ANN204
        return getattr(self._inner, name)

    @property
    def active(self) -> bool:
        return self._day is not None

    def _dir(self) -> Path:
        return self._root / self._day.isoformat()

    def _prune(self) -> None:
        try:
            if not self._root.exists():
                return
            cutoff = self._day - timedelta(days=KEEP_DAYS)
            for p in self._root.iterdir():
                try:
                    if p.is_dir() and date.fromisoformat(p.name) < cutoff:
                        shutil.rmtree(p, ignore_errors=True)
                except ValueError:
                    continue
        except OSError:
            pass

    def _wide(self, symbol: str) -> tuple[pd.DataFrame, float | None] | None:
        if not self.active:
            return None
        if self._mem and self._mem[0] == symbol:
            self.stats["hit"] += 1
            return self._mem[1], self._mem[2]
        f = self._dir() / f"{symbol.replace('/', '_')}.pkl"
        if f.exists():
            try:
                frame, spot = pd.read_pickle(f)  # noqa: S301 - our own file, written below
                self._mem = (symbol, frame, spot)
                self.stats["hit"] += 1
                return frame, spot
            except Exception:  # noqa: BLE001 - a broken file is just a miss
                pass
        frame = self._inner.chain_long(symbol, max_exps=self._wide_exps, strike_range=self._wide_range)
        try:
            spot = self._spots.get(symbol.upper()) or float(self._inner._spot(symbol))  # noqa: SLF001
        except Exception:  # noqa: BLE001 - spot from the chain if the price call fails
            spot = None
            for c in ("spot", "underlying_price", "und_price"):
                if c in frame.columns and frame[c].notna().any():
                    spot = float(frame[c].dropna().iloc[0])
                    break
        self.stats["pull"] += 1
        self._mem = (symbol, frame, spot)
        try:
            self._dir().mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            pd.to_pickle((frame, spot), tmp)
            os.replace(tmp, f)
        except OSError as exc:
            log.warning("shared_chain.park_failed", symbol=symbol, error=str(exc)[:120])
        return frame, spot

    def prefetch_spots(self, symbols: list[str]) -> int:
        """Batch the evening price calls: ``SPOT_CHUNK`` names per Convex call (only after the close, only for names
        not parked yet). Returns how many prices were stored. Any failure just leaves the per-name call in place."""
        if not self.active or not hasattr(self._inner, "_get_und"):
            return 0
        todo = [s for s in dict.fromkeys(x.upper() for x in symbols)
                if s not in self._spots and not (self._dir() / f"{s.replace('/', '_')}.pkl").exists()]
        got = 0
        for i in range(0, len(todo), SPOT_CHUNK):
            part = todo[i:i + SPOT_CHUNK]
            try:
                und = self._inner._get_und(part, ["price"])  # noqa: SLF001
            except Exception as exc:  # noqa: BLE001
                log.warning("shared_chain.spot_batch_failed", n=len(part), error=str(exc)[:120])
                continue
            if und is None or und.empty or "symbol" not in und.columns or "price" not in und.columns:
                continue
            for sym, px in zip(und["symbol"], pd.to_numeric(und["price"], errors="coerce"), strict=False):
                if pd.notna(px) and px > 0:
                    self._spots[str(sym).upper()] = float(px)
                    got += 1
        self.stats["spot_batch"] = self.stats.get("spot_batch", 0) + -(-len(todo) // SPOT_CHUNK)
        return got

    def chain_long(self, symbol: str, *, max_exps: int = 40, strike_range: float = 0.20) -> pd.DataFrame:
        if not self.active or max_exps > self._wide_exps or strike_range > self._wide_range + _EPS:
            self.stats["pass"] += 1
            return self._inner.chain_long(symbol, max_exps=max_exps, strike_range=strike_range)
        frame, spot = self._wide(symbol)
        return slice_chain(frame, spot, first=max_exps, rng=strike_range)

    def chain(self, symbol: str, *, exps: tuple[int, ...] = (1, 2, 3), strike_range: float = 0.15) -> pd.DataFrame:
        if not self.active or max(exps, default=0) > self._wide_exps or strike_range > self._wide_range + _EPS:
            self.stats["pass"] += 1
            return self._inner.chain(symbol, exps=exps, strike_range=strike_range)
        frame, spot = self._wide(symbol)
        return slice_chain(frame, spot, positions=tuple(exps), rng=strike_range)

    def _spot(self, symbol: str) -> float:
        if self.active:
            got = self._wide(symbol)
            if got and got[1]:
                return got[1]
        return self._inner._spot(symbol)  # noqa: SLF001

    def exposures(self, symbol: str, exps: tuple[int, ...] = (1, 2, 3)) -> dict:
        if not self.active:
            return self._inner.exposures(symbol, exps)
        # the client's own maths, run on our cut chain + parked spot (self.chain / self._spot)
        return type(self._inner).exposures(self, symbol, exps)


def prefetch(source, symbols: list[str]) -> None:  # noqa: ANN001
    """Call ``prefetch_spots`` when the job's source is a SharedChainSource (no-op for plain clients / fakes)."""
    fn = getattr(type(source), "prefetch_spots", None)
    if fn is not None:
        fn(source, symbols)


def wrap(inner, **kw) -> SharedChainSource:  # noqa: ANN001
    return SharedChainSource(inner, **kw)
