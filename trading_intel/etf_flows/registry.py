"""Leveraged/inverse ETF reference data (leverage, issuer, underlying).

Static lookup used by the issuance descriptors to sign the daily factor ``k`` and
to bucket flow by issuer / underlying complex. Keyed to the ``LETF_SYMBOLS`` set
in ``config.py``. Reference data only — not persisted, not a vendor call.

``leverage`` is the SIGNED daily target (bull +, bear -). Index/sector factors
are stable and well established. Single-stock LETF factors have been re-struck by
their issuers (e.g. Direxion moved TSLL 1.5x->2x), so those carry ``verify=True``:
the issuance/dshares descriptors are unaffected, but confirm the factor against
the current issuer factsheet before trusting the *rebalance* estimate for them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LetfMeta:
    """Reference row for one leveraged/inverse ETF."""

    symbol: str
    leverage: float  # signed daily factor: +3 SOXL, -3 SOXS
    underlying: str  # complex key used for bucketing (e.g. "SOX", "NDX")
    issuer: str
    name: str = ""
    verify: bool = False  # True -> confirm `leverage` before trusting rebalance $


def _m(sym: str, lev: float, und: str, iss: str, name: str, verify: bool = False) -> LetfMeta:
    return LetfMeta(sym, lev, und, iss, name, verify)


# Ordered to mirror config.LETF_SYMBOLS. Bull/bear pairs share an underlying key.
_ROWS: tuple[LetfMeta, ...] = (
    _m("TQQQ", 3.0, "NDX", "ProShares", "UltraPro QQQ"),
    _m("SQQQ", -3.0, "NDX", "ProShares", "UltraPro Short QQQ"),
    _m("SOXL", 3.0, "SOX", "Direxion", "Daily Semiconductor Bull 3X"),
    _m("SOXS", -3.0, "SOX", "Direxion", "Daily Semiconductor Bear 3X"),
    _m("SPXL", 3.0, "SPX", "Direxion", "Daily S&P 500 Bull 3X"),
    _m("SPXU", -3.0, "SPX", "ProShares", "UltraPro Short S&P 500"),
    # 2026-11-19 close-flow card: the rest of the S&P 500 + Nasdaq-100 leveraged / inverse funds
    _m("UPRO", 3.0, "SPX", "ProShares", "UltraPro S&P 500"),
    _m("SSO", 2.0, "SPX", "ProShares", "Ultra S&P 500"),
    _m("SDS", -2.0, "SPX", "ProShares", "UltraShort S&P 500"),
    _m("SPXS", -3.0, "SPX", "Direxion", "Daily S&P 500 Bear 3X"),
    _m("SH", -1.0, "SPX", "ProShares", "Short S&P 500"),
    _m("SPDN", -1.0, "SPX", "Direxion", "Daily S&P 500 Bear 1X"),
    _m("QLD", 2.0, "NDX", "ProShares", "Ultra QQQ"),
    _m("QID", -2.0, "NDX", "ProShares", "UltraShort QQQ"),
    _m("PSQ", -1.0, "NDX", "ProShares", "Short QQQ"),
    _m("TNA", 3.0, "RUT", "Direxion", "Daily Small Cap Bull 3X"),
    _m("TZA", -3.0, "RUT", "Direxion", "Daily Small Cap Bear 3X"),
    _m("FAS", 3.0, "FIN", "Direxion", "Daily Financial Bull 3X"),
    _m("FAZ", -3.0, "FIN", "Direxion", "Daily Financial Bear 3X"),
    _m("LABU", 3.0, "BIOTECH", "Direxion", "Daily S&P Biotech Bull 3X"),
    _m("LABD", -3.0, "BIOTECH", "Direxion", "Daily S&P Biotech Bear 3X"),
    _m("NUGT", 2.0, "GOLDMINERS", "Direxion", "Daily Gold Miners Bull 2X"),
    _m("DUST", -2.0, "GOLDMINERS", "Direxion", "Daily Gold Miners Bear 2X"),
    _m("JNUG", 2.0, "JRGOLDMINERS", "Direxion", "Daily Junior Gold Miners Bull 2X"),
    _m("JDST", -2.0, "JRGOLDMINERS", "Direxion", "Daily Junior Gold Miners Bear 2X"),
    _m("BOIL", 2.0, "NATGAS", "ProShares", "Ultra Bloomberg Natural Gas"),
    _m("KOLD", -2.0, "NATGAS", "ProShares", "UltraShort Bloomberg Natural Gas"),
    _m("YINN", 3.0, "CHINA", "Direxion", "Daily FTSE China Bull 3X"),
    _m("YANG", -3.0, "CHINA", "Direxion", "Daily FTSE China Bear 3X"),
    _m("TSLL", 2.0, "TSLA", "Direxion", "Daily TSLA Bull 2X", verify=True),
    _m("TSLQ", -2.0, "TSLA", "Tradr", "2X Short TSLA Daily", verify=True),
    _m("NVDL", 2.0, "NVDA", "GraniteShares", "2x Long NVDA Daily", verify=True),
    _m("NVD", -2.0, "NVDA", "GraniteShares", "2x Short NVDA Daily", verify=True),
    # 2026-11-25 (monday1 #21, McElligott gap G1): the rest of Nomura's leveraged-ETF groups - semis, sector
    # tech, Mag7 + other single stocks, Russell / Dow, bitcoin, gold, silver and the VIX ETNs. Nomura's 11/23
    # rebalance was +$41.0B across these groups vs our SPX + NDX-only +$15.6B. Single-stock factors carry
    # verify=True (issuers re-strike them); confirm against the factsheet before trusting the rebalance $.
    _m("USD", 2.0, "SOX", "ProShares", "Ultra Semiconductors"),
    _m("SSG", -2.0, "SOX", "ProShares", "UltraShort Semiconductors"),
    _m("TECL", 3.0, "XLK", "Direxion", "Daily Technology Bull 3X"),
    _m("TECS", -3.0, "XLK", "Direxion", "Daily Technology Bear 3X"),
    _m("ROM", 2.0, "XLK", "ProShares", "Ultra Technology"),
    _m("REW", -2.0, "XLK", "ProShares", "UltraShort Technology"),
    _m("NVDU", 2.0, "NVDA", "Direxion", "Daily NVDA Bull 2X", verify=True),
    _m("NVDX", 2.0, "NVDA", "T-Rex", "2X Long NVIDIA Daily Target", verify=True),
    _m("TSLT", 2.0, "TSLA", "T-Rex", "2X Long Tesla Daily Target", verify=True),
    _m("AAPU", 2.0, "AAPL", "Direxion", "Daily AAPL Bull 2X", verify=True),
    _m("MSFU", 2.0, "MSFT", "Direxion", "Daily MSFT Bull 2X", verify=True),
    _m("AMZU", 2.0, "AMZN", "Direxion", "Daily AMZN Bull 2X", verify=True),
    _m("GGLL", 2.0, "GOOGL", "Direxion", "Daily GOOGL Bull 2X", verify=True),
    _m("METU", 2.0, "META", "Direxion", "Daily META Bull 2X", verify=True),
    _m("MSTU", 2.0, "MSTR", "T-Rex", "2X Long MSTR Daily Target", verify=True),
    _m("MSTX", 2.0, "MSTR", "Defiance", "Daily Target 2X Long MSTR", verify=True),
    _m("CONL", 2.0, "COIN", "GraniteShares", "2x Long COIN Daily", verify=True),
    _m("PLTU", 2.0, "PLTR", "Direxion", "Daily PLTR Bull 2X", verify=True),
    _m("AMDL", 2.0, "AMD", "GraniteShares", "2x Long AMD Daily", verify=True),
    _m("URTY", 3.0, "RUT", "ProShares", "UltraPro Russell2000"),
    _m("SRTY", -3.0, "RUT", "ProShares", "UltraPro Short Russell2000"),
    _m("UWM", 2.0, "RUT", "ProShares", "Ultra Russell2000"),
    _m("TWM", -2.0, "RUT", "ProShares", "UltraShort Russell2000"),
    _m("UDOW", 3.0, "DJI", "ProShares", "UltraPro Dow30"),
    _m("SDOW", -3.0, "DJI", "ProShares", "UltraPro Short Dow30"),
    _m("DDM", 2.0, "DJI", "ProShares", "Ultra Dow30"),
    _m("DXD", -2.0, "DJI", "ProShares", "UltraShort Dow30"),
    _m("BITX", 2.0, "BTC", "Volatility Shares", "2x Bitcoin Strategy", verify=True),
    _m("BITU", 2.0, "BTC", "ProShares", "Ultra Bitcoin"),
    _m("SBIT", -2.0, "BTC", "ProShares", "UltraShort Bitcoin"),
    _m("UGL", 2.0, "GOLD", "ProShares", "Ultra Gold"),
    _m("GLL", -2.0, "GOLD", "ProShares", "UltraShort Gold"),
    _m("AGQ", 2.0, "SILVER", "ProShares", "Ultra Silver"),
    _m("ZSL", -2.0, "SILVER", "ProShares", "UltraShort Silver"),
    # VIX ETPs (gap G4): they rebalance VIX FUTURES, not stocks - shown as their own group, never summed with
    # the equity groups. VXX / VIXY (1x) do not rebalance but carry vega (net / gross notional).
    _m("UVXY", 1.5, "VIXF", "ProShares", "Ultra VIX Short-Term Futures"),
    _m("UVIX", 2.0, "VIXF", "Volatility Shares", "2x Long VIX Futures"),
    _m("SVXY", -0.5, "VIXF", "ProShares", "Short VIX Short-Term Futures"),
    _m("SVIX", -1.0, "VIXF", "Volatility Shares", "-1x Short VIX Futures"),
    _m("VXX", 1.0, "VIXF", "iPath / Barclays", "Series B S&P 500 VIX Short-Term Futures ETN"),
    _m("VIXY", 1.0, "VIXF", "ProShares", "VIX Short-Term Futures"),
)

REGISTRY: dict[str, LetfMeta] = {m.symbol: m for m in _ROWS}


def meta_for(symbol: str) -> LetfMeta | None:
    """Reference row for ``symbol`` (case-insensitive); ``None`` if unregistered."""
    return REGISTRY.get(symbol.strip().upper())


def leverage_for(symbol: str) -> float | None:
    """Signed daily leverage factor for ``symbol``; ``None`` if unregistered."""
    m = meta_for(symbol)
    return m.leverage if m is not None else None
