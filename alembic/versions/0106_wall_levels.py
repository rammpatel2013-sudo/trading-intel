"""wall_levels - THE owner table for call / put walls by DTE window (2026-12-11). Hand-written - never autogenerate.

Mithil 12/11: "Call wall n put wall should be based on DTE selected ... use one definition, all follow same."
The 12/11 audit found 13 wall calculations (fixed 60 / 45 DTE, box OI counted, call wall below spot). They now
all use trading_intel/greeks/wall_def.py; this table stores the result once per name x book day x book kind x
DTE window (0, 7, 30, 60) so the walls can be read for the DTE you pick. Derived, upsert on the key.
The old wall columns on oi_chain_daily / compass_daily / sector_snapshots are NOT dropped here (one release).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0106_wall_levels"
down_revision: str | None = "0105_futures_l1_1s"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "wall_levels",
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("ts", sa.Date(), nullable=False),
        sa.Column("book", sa.String(4), nullable=False),
        sa.Column("dte_max", sa.Integer(), nullable=False),
        sa.Column("call_wall", sa.Float(), nullable=True),
        sa.Column("call_wall_gxoi", sa.Float(), nullable=True),
        sa.Column("put_wall", sa.Float(), nullable=True),
        sa.Column("put_wall_gxoi", sa.Float(), nullable=True),
        sa.Column("magnet", sa.Float(), nullable=True),
        sa.Column("magnet_gxoi", sa.Float(), nullable=True),
        sa.Column("spot", sa.Float(), nullable=True),
        sa.Column("matched_oi_removed", sa.Float(), nullable=True),
        sa.Column("source", sa.String(24), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("symbol", "ts", "book", "dte_max"),
    )


def downgrade() -> None:
    op.drop_table("wall_levels")
