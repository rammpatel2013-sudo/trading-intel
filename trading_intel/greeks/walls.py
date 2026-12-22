"""Call-wall / put-wall detection from the per-strike gamma-OI chain.

The *call wall* is the strike carrying the most call-side gamma-OI (``gxoi``) —
the level dealers defend, acting as resistance / a pin. The *put wall* is the
analogous put-side level (support). Tracking the call wall drifting up over days
reads dealer positioning loosening to the upside. Regime descriptor only — emits
no signals (FlashAlpha rule 4).

Raw ``gxoi`` is unsigned gamma*OI (both calls and puts positive; the call/put
sign is applied elsewhere for net GEX), so the wall on each side is just the
strike that maximizes summed ``gxoi`` for that side.
"""

from __future__ import annotations

import pandas as pd

from trading_intel.errors import ComputationError
from trading_intel.greeks import wall_def

_REQUIRED = ("strike", "opt_kind", "gxoi")


def compute_walls(chain: pd.DataFrame, *, spot: float | None = None, dte_max: int | None = None,
                  as_of=None, drop_matched: bool | None = None) -> dict:
    """Call & put wall for one snapshot of one symbol - a thin wrapper on THE definition (``wall_def``).

    ``chain`` needs ``strike``, ``opt_kind`` (call/put), ``gxoi``. When it also carries ``expiry`` (or
    ``expiration``) and ``oi`` the full rules apply: matched call/put OI at the same strike + expiry is taken
    off (box / conversion), and ``dte_max`` (with ``as_of`` = the snapshot date) limits the expiries. With
    ``spot`` the call wall must sit at or above spot and the put wall at or below it. Without those columns /
    arguments the old behaviour holds (``matched_removed`` False says so). Returns
    ``{"call_wall", "put_wall", "call_wall_gxoi", "put_wall_gxoi", ...}`` (wall = None when a side has none).
    """
    if chain is None or chain.empty:
        raise ComputationError("Empty chain: cannot compute walls")
    missing = [c for c in _REQUIRED if c not in chain.columns]
    if missing:
        raise ComputationError(f"Wall chain missing columns: {missing}")

    df = chain.copy()
    df["gxoi"] = pd.to_numeric(df["gxoi"], errors="coerce").fillna(0.0)
    df["strike"] = pd.to_numeric(df["strike"], errors="coerce")
    df = df[df["strike"].notna()]
    exp_col = "expiry" if "expiry" in df.columns else ("expiration" if "expiration" in df.columns else None)
    has_oi = "oi" in df.columns and exp_col is not None
    if exp_col is not None and dte_max is not None and as_of is not None:
        exp = pd.to_datetime(df[exp_col], errors="coerce")
        dte = (exp - pd.Timestamp(as_of)).dt.days
        df = df[(dte >= 0) & (dte <= int(dte_max))]
    raw = [
        wall_def.Raw(r[exp_col] if exp_col else None, r["strike"],
                     "C" if str(r["opt_kind"]).upper().startswith("C") else "P",
                     r["gxoi"], (r["oi"] if has_oi else 0.0),
                     (r.get("volume") or 0.0) if has_oi else 0.0, r.get("gamma"))
        for r in df.to_dict("records")
    ]
    # 2026-12-12: official = raw OI (12/21: no volume); matched-OI view beside it (needs OI + expiry to apply)
    res = wall_def.walls_from_rows(raw, spot=spot, drop_matched=(drop_matched if has_oi else False))
    return {
        "call_wall": res["call_wall"], "put_wall": res["put_wall"],
        "call_wall_gxoi": res["call_wall_gxoi"] or 0.0, "put_wall_gxoi": res["put_wall_gxoi"] or 0.0,
        "magnet": res.get("magnet"), "matched_removed": res["matched_removed"],
        "matched_oi_removed": res["matched_oi_removed"], "spot_side_rule": res["spot_side_rule"],
        "basis": res["basis"], "matched_view": res.get("matched_view") if has_oi else None,
    }
