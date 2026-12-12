"""od_chain_snap + sd_levels - the live chain every 15 min and the house-definition map numbers every minute (2026-12-12).
Hand-written - never autogenerate.

Mithil 12/12 14:17: "this new entire build with new uniform definition is key and database also key ... we are
collecting more data specifically OI chain, and detail greek". Until now od_near.py (live +-10% chain, every minute)
and sd_live.py (new-definition flip / zero / max gamma per book, every minute) only kept their latest file.
  od_chain_snap  the od_near chain every 15 minutes (inputs only: OI, volume, IV, mid, vendor gamma per side)
  sd_levels      sd_live's numbers per minute x symbol x book (decision 4: map numbers also saved to the DB)
Both derived, upsert-free (insert, skip a key that exists).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0109_od_chain_snap_sd_levels"
down_revision: str | None = "0108_pull_coverage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "od_chain_snap",
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("root", sa.String(16), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("fam", sa.String(4), nullable=True),
        sa.Column("spot", sa.Float(), nullable=True),
        *[sa.Column(f"{side}_{f}", sa.Float(), nullable=True)
          for f in ("oi", "vol", "iv", "mid", "gamma") for side in ("call", "put")],
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("ts", "symbol", "root", "expiry", "strike"),
    )
    op.create_index("ix_od_chain_snap_symbol_ts", "od_chain_snap", ["symbol", "ts"])
    op.create_table(
        "sd_levels",
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("book", sa.String(8), nullable=False),
        sa.Column("spot", sa.Float(), nullable=True),
        sa.Column("gamma_flip", sa.Float(), nullable=True),
        sa.Column("flip_edge", sa.Boolean(), nullable=True),
        sa.Column("flip_zone", sa.Boolean(), nullable=True),
        sa.Column("vanna_zero", sa.Float(), nullable=True),
        sa.Column("vanna_edge", sa.Boolean(), nullable=True),
        sa.Column("max_gamma", sa.Float(), nullable=True),
        sa.Column("gex_at_spot_bn", sa.Float(), nullable=True),
        sa.Column("gross_bn", sa.Float(), nullable=True),
        sa.Column("em", sa.Float(), nullable=True),
        sa.Column("iv_h", sa.Float(), nullable=True),
        sa.Column("sessions", sa.Float(), nullable=True),
        sa.Column("n_contracts", sa.Integer(), nullable=True),
        sa.Column("same_as", sa.String(8), nullable=True),
        sa.Column("note", sa.String(120), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("ts", "symbol", "book"),
    )


def downgrade() -> None:
    op.drop_table("sd_levels")
    op.drop_index("ix_od_chain_snap_symbol_ts", table_name="od_chain_snap")
    op.drop_table("od_chain_snap")
