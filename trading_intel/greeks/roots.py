"""roots.py - created 2026-12-10. Plain vs adjusted option roots of one stock (MOD vs MOD1).

After a corporate action the exchange lists the old contracts under a new root (MOD1, TECL1, FOXA1, BOIL2 ...)
with a different deliverable. On 2026-12-10 the CVForge bank held 205 names with such roots. Convex serves them
inside the same chain as the plain root, and the two tables keyed WITHOUT a root (oi_chain_eod) or with root ''
(greeks_chain source "convex") let whichever row came first win: MOD 190C Feb-19 read OI 3 (the MOD1 contract)
instead of 502.

Fix: rows of a non-plain root are written under their own ``source`` = ``ADJ_PREFIX + source`` ("adj_convex_eod",
"adj_convex"). No migration (``source`` is in both unique keys) and no reader change: every reader filters
``source = 'convex_eod'`` / ``LIKE 'convex%'``, which an ``adj_`` row never matches. The adjusted contracts are kept
(raw is never dropped), just out of the books.

Index roots (SPX / SPXW / SPXO, NDX / NDXP ...) are never tagged - their own rules stay where they are.
"""

from __future__ import annotations

import re

import pandas as pd

ADJ_PREFIX = "adj_"
# indexes: several standard roots on one underlying (AM / PM settled, weeklies, minis) - never "adjusted"
INDEX_SYMBOLS = frozenset({"SPX", "NDX", "RUT", "VIX", "XSP", "DJX", "OEX", "XEO", "MRUT", "XND", "NANOS"})
_ROOT_RE = re.compile(r"^\.?([A-Z][A-Z0-9]*?)\d{6}[CP]")


def base_root(symbol: str) -> str:
    """Plain option root of a stock / ETF: our symbol without punctuation (BRK-B / BRK.B / BRK/B -> BRKB)."""
    return re.sub(r"[^A-Z0-9]", "", (symbol or "").upper())


def contract_roots(contracts: pd.Series) -> pd.Series:
    """Root of each Convex contract symbol (".MOD1270219C190" -> "MOD1"); NaN where it does not parse."""
    return contracts.astype(str).str.upper().str.extract(_ROOT_RE, expand=False)


def adjusted_mask(contracts: pd.Series, symbol: str) -> pd.Series:
    """True where a contract's root is not the stock's plain root. All False for indexes, when the column has no
    parsable symbols, or when NO contract carries the plain root (a spelling we do not know - tagging the whole
    chain would hide it from every reader)."""
    false = pd.Series(False, index=contracts.index)
    if symbol.upper() in INDEX_SYMBOLS or contracts.empty:
        return false
    roots = contract_roots(contracts)
    base = base_root(symbol)
    if not (roots == base).any():
        return false
    return roots.notna() & (roots != base)


def tag_source(src: pd.Series, contracts: pd.Series | None, symbol: str) -> pd.Series:
    """``src`` with ``ADJ_PREFIX`` in front on the adjusted-root rows (``contracts`` None -> unchanged)."""
    if contracts is None:
        return src
    adj = adjusted_mask(contracts, symbol)
    return src.where(~adj, ADJ_PREFIX + src.astype(str))


def plain_only(g: pd.DataFrame, symbol: str, root_col: str = "root") -> pd.DataFrame:
    """Rows of the plain root only, for one name's chain that carries a root column (the CVForge bank).
    Unchanged for indexes, without the column, or when no row has the plain root."""
    if root_col not in g.columns or symbol.upper() in INDEX_SYMBOLS or g.empty:
        return g
    r = g[root_col].fillna("").astype(str).str.upper()
    base = base_root(symbol)
    if not (r == base).any():
        return g
    return g[(r == base) | (r == "")]


def plain_only_multi(df: pd.DataFrame, sym_col: str = "symbol", root_col: str = "root") -> pd.DataFrame:
    """``plain_only`` for a frame holding many names (one bulk query): per name, keep its plain-root rows (and
    root ''), except indexes and names with no plain-root row at all, which are kept whole."""
    if df.empty or root_col not in df.columns or sym_col not in df.columns:
        return df
    sym = df[sym_col].astype(str).str.upper()
    base = sym.map(base_root)
    r = df[root_col].fillna("").astype(str).str.upper()
    is_plain = (r == base) | (r == "")
    has_plain = (r == base).groupby(sym).transform("any")
    keep = is_plain | sym.isin(INDEX_SYMBOLS) | ~has_plain
    return df[keep]
