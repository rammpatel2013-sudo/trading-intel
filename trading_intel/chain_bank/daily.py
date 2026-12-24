"""A stock's day in one row and its walls per DTE window, from its full closing chain (2026-12-23).

Mithil 12/23 16:11 "same rule as index", 16:12 "also DTE selection affects". Before, both came from the evening Convex pull,
which holds only strikes near the price (a median 42% of a stock's open interest) and some broken vendor IVs: NVDA 12/22
call wall 135, because the January 135 call was stored at 20% IV instead of 50%; the full chain says 140.
Used by jobs/wall_levels.py (owner of the walls) and written onto the stock's ``oi_chain_daily`` row. Pure except ``load``."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE
from trading_intel.greeks.roots import base_root
from trading_intel.memory.models import GreeksChain, GreeksSnapshot

VXOI_UNIT = 100.0       # the bank's vxoi is per vol point, the stored daily column per 1.00 of vol


@dataclass(frozen=True)
class C:
    """One contract of one closing pull."""

    expiry: date
    strike: float
    cp: str
    oi: float
    volume: float
    gxoi: float
    dxoi: float
    vxoi: float
    gamma: float | None

    @property
    def key(self) -> tuple[date, float, str]:
        return (self.expiry, self.strike, self.cp)


def load(session: Session, symbols: list[str], ts: datetime) -> dict[str, list[C]]:
    """Plain contracts still alive after that day's close, per name."""
    g, out = GreeksChain, defaultdict(list)
    for s, root, *v in session.execute(select(g.symbol, g.root, g.expiry, g.strike, g.cp, g.oi, g.volume, g.gxoi, g.dxoi,
                                              g.vxoi, g.gamma).where(
            g.symbol.in_(symbols), g.ts == ts, g.source == BANK_SOURCE, g.expiry > ts.date())):
        if (root or base_root(s)) == base_root(s):
            out[s].append(C(v[0], float(v[1]), str(v[2])[0].upper(), *(float(x or 0) for x in v[3:8]), v[8]))
    return dict(out)


def volumes(session: Session, ts: datetime) -> dict[str, tuple[float | None, float | None, float, float | None]]:
    """{symbol: (call volume, put volume, open interest, price at the pull)}, contracts that expired that day included."""
    s = GreeksSnapshot
    return {r[0]: (r[1], r[2], float((r[3] or 0) + (r[4] or 0)), r[5]) for r in session.execute(select(
        s.symbol, s.call_volume, s.put_volume, s.call_oi, s.put_oi, s.spot).where(s.source == BANK_SOURCE, s.ts == ts))}


def totals(now: Iterable[C], before: Iterable[C] | None) -> dict[str, Any]:
    """The day's row. Change in open interest = every contract still alive now against the session before (a new contract
    counts from zero; one that expired is not a closing). None when the session before is not stored."""
    out: dict[str, float] = defaultdict(float)
    old = {c.key: c.oi for c in before} if before is not None else None
    n = 0
    for c in now:
        side = "call" if c.cp == "C" else "put"
        n += 1
        out[f"{side}_oi"] += c.oi
        out[f"{side}_gxoi"] += c.gxoi
        out["net_dxoi"] += c.dxoi
        out["net_vxoi"] += c.vxoi * VXOI_UNIT
        if old is not None:
            out[f"{side}_oi_change"] += c.oi - old.get(c.key, 0.0)
    row: dict[str, Any] = {k: out.get(k, 0.0) for k in ("call_oi", "put_oi", "call_gxoi", "put_gxoi", "net_dxoi", "net_vxoi")}
    row["net_gxoi"] = row["call_gxoi"] - row["put_gxoi"]
    row["n_contracts"] = n
    for k in ("call_oi_change", "put_oi_change"):
        row[k] = out.get(k, 0.0) if old is not None else None
    return row


def walls(now: Iterable[C], day: date, spot: float | None, windows: Iterable[int]) -> dict[int, dict[str, Any]]:
    """{days to expiry: walls} from THE one definition. A window without an expiry is left out, never made up."""
    from trading_intel.greeks import wall_def

    raw = [wall_def.Raw(c.expiry, c.strike, c.cp, c.gxoi, c.oi, c.volume, c.gamma) for c in now]
    out = {}
    for w in windows:
        near = [r for r in raw if r.expiry <= day + timedelta(days=w)]
        if near:
            out[w] = wall_def.walls_from_rows(near, spot=spot)
    return out
