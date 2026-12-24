"""Per-symbol skew + walls + near-money strike-IV grid from an options chain.

Pure transforms over a normalized chain frame (as ``CVForgeClient.chain`` /
``ConvexClient.chain`` produce): 25Δ risk-reversal, the call/put gamma walls, and
the near-money per-strike IV grid that a day-over-day diff turns into the
fixed-strike "offered vs bid" footprint (the "a wall is not a wall" read). No
vendor/DB dependency → unit-testable. Descriptor only (FlashAlpha rule 4).

Chain columns used (all optional/None-safe): ``opt_kind, strike, expiration,
delta, iv, gxoi``.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from trading_intel.timeutils import eastern_today


def _prep(chain: pd.DataFrame, ref: date | None) -> pd.DataFrame:
    df = chain.copy()
    df["_side"] = df["opt_kind"].astype(str).str.upper().str[0]
    df["_strike"] = pd.to_numeric(df.get("strike"), errors="coerce")
    df["_iv"] = pd.to_numeric(df.get("iv"), errors="coerce")
    df["_delta"] = pd.to_numeric(df.get("delta"), errors="coerce")
    df["_gxoi"] = pd.to_numeric(df.get("gxoi"), errors="coerce")
    exp = pd.to_datetime(df.get("expiration"), errors="coerce")
    ref_ts = pd.Timestamp(ref or eastern_today())
    df["_dte"] = (exp - ref_ts).dt.days
    return df


def _target_expiry(df: pd.DataFrame, target_dte: int) -> float | None:
    """The available DTE closest to ``target_dte`` among still-live expiries."""
    live = df.loc[df["_dte"].notna() & (df["_dte"] >= 1), "_dte"]
    if live.empty:
        return None
    dtes = np.unique(live.to_numpy())
    return float(dtes[np.argmin(np.abs(dtes - target_dte))])


def gamma_walls(df: pd.DataFrame, wall_dte_max: int, spot: float | None = None) -> tuple[float | None, float | None]:
    """Call/put gamma walls (<= dte cap) - THE shared definition (greeks/wall_def.py): matched call/put OI at the
    same strike + expiry out (needs ``expiration`` and ``oi`` on the frame; else unchanged), call wall at or above
    ``spot`` and put wall at or below it when ``spot`` is given."""
    from trading_intel.greeks import wall_def

    near = df[
        df["_dte"].notna()
        & (df["_dte"] >= 0)
        & (df["_dte"] <= wall_dte_max)
        & df["_gxoi"].notna()
        & df["_strike"].notna()
    ]
    if near.empty:
        return None, None
    has = "oi" in near.columns and "expiration" in near.columns
    raw = [wall_def.Raw(r["expiration"] if has else None, r["_strike"], r["_side"], r["_gxoi"],
                        (r["oi"] if has else 0.0), (r.get("volume") or 0.0) if has else 0.0, r.get("gamma"))
           for r in near.to_dict("records")]
    res = wall_def.walls_from_rows(raw, spot=spot, drop_matched=None if has else False)
    cw, pw = res["call_wall"], res["put_wall"]
    if (res["call_wall_gxoi"] or 0) <= 0:
        cw = None
    if (res["put_wall_gxoi"] or 0) <= 0:
        pw = None
    return cw, pw


def near_money_strike_iv(
    df: pd.DataFrame, spot: float, target_dte: int, *, band: float = 0.12
) -> dict | None:
    """Per-strike mean IV within ``band`` of spot at the ~``target_dte`` expiry.

    Keyed by strike (string) so it round-trips through JSON; a later day's diff
    of this grid at the SAME strikes IS the fixed-strike footprint.
    """
    tgt = _target_expiry(df, target_dte)
    if tgt is None or not spot:
        return None
    exp_df = df[
        (df["_dte"] == tgt)
        & df["_strike"].notna()
        & df["_iv"].notna()
        & ((df["_strike"] - spot).abs() <= band * spot)
    ]
    if exp_df.empty:
        return None
    grid = exp_df.groupby("_strike")["_iv"].mean()
    return {f"{float(k):g}": round(float(v), 5) for k, v in grid.items()}


def strike_iv_grid(chain: pd.DataFrame, spot: float, *, ref: date | None = None, target_dte: int = 30,
                   band: float = 0.12) -> dict | None:
    """The near-money strike-IV grid of one chain (skew and walls come from compass_daily)."""
    if chain is None or getattr(chain, "empty", True):
        return None
    return near_money_strike_iv(_prep(chain, ref), spot, target_dte, band=band)


def fixed_strike_footprint(today: dict | None, prior: dict | None, *, tol: float = 0.0005) -> dict:
    """Day-over-day fixed-strike vol read: at each shared strike, is IV bid or offered?

    OFFERED (IV falling) at/around a wall → the level tends to HOLD (dealers
    selling vol into it); BID (IV rising) → the level tends to BREAK (crash bid /
    short-gamma). Returns counts + a net read so the report can label wall
    conviction. ``pending`` until two days of ``strike_iv`` grids exist.
    """
    if not today or not prior:
        return {"pending": True, "offered": 0, "bid": 0, "flat": 0, "read": None}
    offered = bid = flat = 0
    for k, iv_now in today.items():
        iv_prev = prior.get(k)
        if iv_prev is None:
            continue
        d = iv_now - iv_prev
        if d < -tol:
            offered += 1
        elif d > tol:
            bid += 1
        else:
            flat += 1
    n = offered + bid + flat
    if n == 0:
        return {"pending": True, "offered": 0, "bid": 0, "flat": 0, "read": None}
    read = "offered — levels tend to HOLD" if offered > bid else "bid — levels tend to BREAK" if bid > offered else "mixed"
    return {"pending": False, "offered": offered, "bid": bid, "flat": flat, "read": read}
