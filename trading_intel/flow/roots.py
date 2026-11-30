"""Option-root families for the tape (created 2026-11-23).

One index trades under several roots: SPX (monthly, AM-settled) and SPXW (weekly / 0DTE, PM-settled),
plus SPXO; NDX / NDXP; RUT / RUTW. ``tas_prints`` / ``tas_daily_flow`` / ``tas_daily_contract`` keep the
raw root, so a read for "SPX" must ask for the whole family - before this, every SPX flow read left out
SPXW, i.e. all 0DTE and weekly prints (11/23: the "<7 days" bucket read $0). Pure; no I/O.
"""

from __future__ import annotations

_FAMILIES: dict[str, tuple[str, ...]] = {
    "SPX": ("SPX", "SPXW", "SPXO"),
    "NDX": ("NDX", "NDXP"),
    "RUT": ("RUT", "RUTW"),
}


def root_family(symbol: str) -> tuple[str, ...]:
    """Every tape root that belongs to ``symbol`` (the symbol itself when it has no family)."""
    s = (symbol or "").upper()
    return _FAMILIES.get(s, (s,))
