"""blank settled same-day greeks in the SPX after-close books (2026-12-05) - DATA ONLY, no schema change

The nightly SPX full pull (oi_chain_eod job, source cvx_full / cvx_full_set, stamped 00:00 of the session) runs
after the close, so its same-day expiry has settled and Convex returns junk quotes/greeks for it (12/04 7300P IV
19.07 vs the morning book's 0.171; 98% of 6,598 same-day rows since 11/23 had IV > 2). The same rows were copied
into the 16:00 closing book (convex_eod / convex_eod_set). Readers that take a whole SPX book (clean_iv calibration,
tenor_data.load_book, _straddle_from_oi with no floor) could pick them up.

The job is fixed in the same change (oi_chain_eod._null_settled_greeks + _closing_book skips dte 0). This migration
cleans the history: cvx_full* same-day rows keep oi / volume / signed volume (pos_ledger_full reads only those) and
lose quotes + greeks; the SPX 16:00 closing-book same-day rows are deleted (a closing book holds no settled
contracts). Rule 12: every touched row is first copied to oi_chain_eod_settled_bak_0094 (+ backed_up_at), and
downgrade() puts them back exactly, then drops the copy. Hand-written - never autogenerate.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0094_blank_settled_greeks"
down_revision: str | None = "0093_pos_full_ledger"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLS = ("iv", "delta", "gamma", "gxoi", "dxoi", "vxoi", "bid_price", "ask_price",
         "gammas_buy", "gammas_sell", "deltas_buy", "deltas_sell")


_WHERE_FULL = ("symbol = 'SPX' AND source IN ('cvx_full', 'cvx_full_set') AND expiry <= CAST(ts AS date)")
_WHERE_BOOK = ("symbol = 'SPX' AND source IN ('convex_eod', 'convex_eod_set') "
               "AND EXTRACT(HOUR FROM ts) = 16 AND expiry <= CAST(ts AS date)")
_BAK = "oi_chain_eod_settled_bak_0094"


def upgrade() -> None:
    op.execute(
        f"CREATE TABLE {_BAK} AS SELECT o.*, now() AS backed_up_at FROM oi_chain_eod o "
        f"WHERE ({_WHERE_FULL}) OR ({_WHERE_BOOK})"
    )
    sets = ", ".join(f"{c} = NULL" for c in _COLS)
    op.execute(f"UPDATE oi_chain_eod SET {sets} WHERE {_WHERE_FULL}")
    op.execute(f"DELETE FROM oi_chain_eod WHERE {_WHERE_BOOK}")


def downgrade() -> None:
    restore = ", ".join(f"{c} = b.{c}" for c in _COLS)
    op.execute(
        f"UPDATE oi_chain_eod o SET {restore} FROM {_BAK} b "
        "WHERE o.id = b.id AND b.source IN ('cvx_full', 'cvx_full_set')"
    )
    cols = ("id, symbol, ts, source, expiry, strike, cp, dte, oi, oi_change, volume, "
            "vol_buy, vol_sell, val_buy, val_sell, " + ", ".join(_COLS))
    op.execute(
        f"INSERT INTO oi_chain_eod ({cols}) SELECT {cols} FROM {_BAK} "
        "WHERE source IN ('convex_eod', 'convex_eod_set') ON CONFLICT DO NOTHING"
    )
    op.execute(f"DROP TABLE {_BAK}")
