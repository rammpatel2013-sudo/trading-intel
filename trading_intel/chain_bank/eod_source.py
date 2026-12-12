"""Evening exposures from our own closing chain bank - no ConvexValue call (2026-12-02, Mithil "do both asap").

The chain bank's closing pass (16:05, ``greeks_chain`` source ``cvforge_bank``) already stores, per contract, the same
gxoi / dxoi / vanna / iv / oi the evening Convex pull returns (AAPL 12/04 350C: gxoi 368 vs 363, dxoi 4,254 vs 4,256).
This source serves that bank in the Convex chain shape, so ``ConvexClient.exposures`` - the locked maths - runs on it
unchanged: first 3 expiries after the session, strikes within +-15% of spot.

Units: Convex's charm is per year. Bank rows written before 2026-12-12 hold charm per DAY, rows after it per YEAR
(one unit everywhere); ``charm_per_year`` tells them apart with a Black-Scholes check and converts the old ones. Validated 12/01 on 572 names vs Convex's 20:07
run: GEX same sign 96% (median size x1.04), DEX 96% (x1.01), VEX 93%, CHEX 92% (Convex vs itself 2 h apart: 97-99%).
Reads only; descriptors, not signals (rule 4).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.greeks.roots import plain_only

SOURCE = "cvforge_bank"
_COLS = ["symbol", "expiration", "strike", "opt_kind", "oi", "volume", "delta", "gamma", "vanna", "charm", "iv",
         "gxoi", "dxoi", "vxoi", "spot"]


def closing_ts(session: Session, day: date) -> datetime | None:
    """The closing-pass timestamp of the bank for ``day`` (its last run that date, at/after 13:00). Read from the small
    ``greeks_snapshots`` table the bank writes with the same ts (a max() over the 30 GB ``greeks_chain`` times out);
    falls back to ``greeks_chain`` when the summary row is missing."""
    p = {"s": SOURCE, "a": datetime.combine(day, datetime.min.time()).replace(hour=13),
         "b": datetime.combine(day, datetime.max.time())}
    ts = None
    for table in ("greeks_snapshots", "greeks_chain"):
        ts = session.execute(text(f"SELECT max(ts) FROM {table} WHERE source = :s AND ts >= :a AND ts < :b"), p).scalar()  # noqa: S608
        if ts is not None:
            break
    return pd.Timestamp(ts).to_pydatetime() if isinstance(ts, str) else ts   # SQLite hands back text


def charm_per_year(df: pd.DataFrame, ref: date) -> pd.Series:
    """The bank's ``charm`` in per-YEAR units whatever day the rows were written.

    2026-12-12 unit fix: rows banked before it hold charm per DAY (x1/365), newer rows per YEAR. Compare the stored
    values with Black-Scholes per-year charm on the same rows: median |stored / bs| near 1/365 -> old rows, x365;
    near 1 -> already per year. Rows without a usable IV do not vote."""
    import numpy as np

    from trading_intel.greeks.black_scholes import bs_charm, years_to_expiry

    ch = pd.to_numeric(df["charm"], errors="coerce")
    try:
        t = np.asarray(years_to_expiry(pd.to_datetime(df["expiration"]), ref), dtype=float)
        S = pd.to_numeric(df["spot"], errors="coerce").to_numpy(float)
        K = pd.to_numeric(df["strike"], errors="coerce").to_numpy(float)
        iv = pd.to_numeric(df["iv"], errors="coerce").to_numpy(float)
        with np.errstate(all="ignore"):
            bs = bs_charm(S, K, iv, t)
            ratio = np.abs(ch.to_numpy(float) / bs)
        ok = np.isfinite(ratio) & (ratio > 0) & (iv > 0) & (iv < 5) & (t > 0)
        med = float(np.median(ratio[ok])) if ok.sum() >= 3 else None
    except Exception:
        med = None
    if med is None or med < 0.05:          # per day (1/365 = 0.0027) or no vote: the old rows
        return ch * 365.0
    return ch


class BankChainSource:
    """Duck-types the parts of ``ConvexClient`` the evening jobs use (``chain``, ``chain_long``, ``_spot``,
    ``exposures``) from one closing bank snapshot."""

    def __init__(self, session: Session, day: date, ts: datetime | None = None) -> None:
        self._s, self.day = session, day
        self.ts = ts or closing_ts(session, day)
        self._mem: tuple[str, pd.DataFrame] | None = None

    def frame(self, symbol: str) -> pd.DataFrame:
        sym = symbol.upper()
        if self._mem and self._mem[0] == sym:
            return self._mem[1]
        if self.ts is None:
            df = pd.DataFrame(columns=_COLS)
        else:
            rows = self._s.execute(text(
                "SELECT symbol, expiry, strike, cp, oi, volume, delta, gamma, vanna, charm, iv, gxoi, dxoi, vxoi, spot, "
                "root FROM greeks_chain WHERE source = :s AND symbol = :y AND ts >= :t AND ts < :t2 AND expiry > :d"),
                {"s": SOURCE, "y": sym, "t": self.ts, "t2": self.ts + timedelta(minutes=1), "d": self.day}).all()
            # 2026-12-10: plain root only - MOD1 next to MOD made drop_duplicates keep either contract at random
            df = plain_only(pd.DataFrame(rows, columns=[*_COLS, "root"]), sym).drop(columns="root")
            for c in _COLS[4:]:
                df[c] = pd.to_numeric(df[c], errors="coerce")
            df["charm"] = charm_per_year(df, self.day)         # old per-day rows -> per year; new rows already are
            df = df.drop_duplicates(["expiration", "strike", "opt_kind"])
            df["expiration"] = df["expiration"].astype(str)
            df["multiplier"] = 100.0
        self._mem = (sym, df)
        return df

    def _spot(self, symbol: str) -> float:
        s = self.frame(symbol)["spot"].dropna()
        if s.empty:
            from trading_intel.errors import DataSourceError

            raise DataSourceError(f"no bank spot for {symbol} on {self.day}")
        return float(s.median())

    def _cut(self, symbol: str, exps: list[str], strike_range: float) -> pd.DataFrame:
        df = self.frame(symbol)
        if df.empty:
            return df
        spot = self._spot(symbol)
        out = df[df["expiration"].isin(exps) & ((df["strike"] / spot - 1.0).abs() <= strike_range + 1e-9)]
        return out.reset_index(drop=True)

    def _expiries(self, symbol: str) -> list[str]:
        return sorted(self.frame(symbol)["expiration"].dropna().unique())

    def chain(self, symbol: str, *, exps: tuple[int, ...] = (1, 2, 3), strike_range: float = 0.15) -> pd.DataFrame:
        all_e = self._expiries(symbol)
        return self._cut(symbol, [all_e[p - 1] for p in exps if 1 <= p <= len(all_e)], strike_range)

    def chain_long(self, symbol: str, *, max_exps: int = 40, strike_range: float = 0.20) -> pd.DataFrame:
        return self._cut(symbol, self._expiries(symbol)[:max_exps], strike_range)

    def exposures(self, symbol: str, exps: tuple[int, ...] = (1, 2, 3)) -> dict:
        from trading_intel.clients.convex import ConvexClient

        return ConvexClient.exposures(self, symbol, exps)  # type: ignore[arg-type] - same maths, bank data
