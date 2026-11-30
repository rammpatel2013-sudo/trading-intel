"""compass_daily absorbs auction_daily (2026-11-22, CLAUDE.md hard rule 8: ONE derived row per symbol per session)

auction_daily (0068) held the bars_1m auction read per name per session in a second per-name daily table. Its
columns move onto compass_daily (same symbol + date key); rows are copied over (ON CONFLICT: only the auction
columns are set, the Compass read on the same row is kept), then auction_daily is dropped. The compass job's
"auction" step now writes these columns directly. Downgrade recreates auction_daily from the columns.
open/high/low/close are named auc_* (compass_daily.close is the daily bar close). Hand-written (never autogenerate).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0076_fold_auction"
down_revision: str | None = "0075_compass_levels_tas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# auction_daily column -> compass_daily column
FLOATS = {"open": "auc_open", "high": "auc_high", "low": "auc_low", "close": "auc_close", "vwap": "vwap",
          "vwap_sd": "vwap_sd", "poc": "poc", "vah": "vah", "val": "val", "ib_high": "ib_high", "ib_low": "ib_low"}
TEXT = {"day_type": sa.String(12), "open_vs_value": sa.String(8), "close_vs_value": sa.String(8),
        "poor_high": sa.Boolean(), "poor_low": sa.Boolean()}


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for c in FLOATS.values():
            b.add_column(sa.Column(c, sa.Float(), nullable=True))
        for c, t in TEXT.items():
            b.add_column(sa.Column(c, t, nullable=True))
        b.add_column(sa.Column("auc_minutes", sa.Integer(), nullable=True))
    src = ["symbol", "date", *FLOATS, *TEXT, "n_minutes"]
    dst = ["symbol", "date", *FLOATS.values(), *TEXT, "auc_minutes"]
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in dst[2:])
    op.execute(f"INSERT INTO compass_daily ({', '.join(dst)}) SELECT {', '.join(src)} FROM auction_daily "
               f"ON CONFLICT (symbol, date) DO UPDATE SET {sets}")
    op.drop_table("auction_daily")


def downgrade() -> None:
    op.create_table(
        "auction_daily",
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("date", sa.Date(), primary_key=True),
        *[sa.Column(c, t) for c, t in TEXT.items()],
        sa.Column("n_minutes", sa.Integer()),
        sa.Column("source", sa.String(16), nullable=False, server_default="bars_1m"),
        sa.Column("computed_at", sa.DateTime()),
        *[sa.Column(c, sa.Float()) for c in FLOATS],
    )
    src = ["symbol", "date", *FLOATS.values(), *TEXT, "auc_minutes"]
    dst = ["symbol", "date", *FLOATS, *TEXT, "n_minutes"]
    op.execute(f"INSERT INTO auction_daily ({', '.join(dst)}) SELECT {', '.join(src)} FROM compass_daily "
               "WHERE poc IS NOT NULL")
    with op.batch_alter_table("compass_daily") as b:
        for c in ("auc_minutes", *reversed(list(TEXT)), *reversed(list(FLOATS.values()))):
            b.drop_column(c)
