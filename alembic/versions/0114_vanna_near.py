"""Near-dated vanna per name per session on compass_daily (2026-12-19). Hand-written - never autogenerate.

Mithil 12/19 04:10 ("yes" - add the low-vanna-near visual for index and stock, labelled "room to move, either way").
Test behind the label: project doc claude/nve-near-test-20261219.md (not an up signal on our data). One row per name
per session = compass_daily (hard rule 8): four new columns, written ONLY by trading_intel/greeks/vanna_near.py.
  vn_near     $bn of dealer delta per +1 IV point from contracts 1-8 days out (house VEX, naive sign, OI)
  vn_near_oi  the same in $ per near contract (comparable across names)
  vn_z        vn_near_oi vs the name's own prior 15 sessions (z, needs 8)
  vn_room     vn_z <= -0.85 (about the lowest fifth): little near-dated positioning holding the price - room to move
Additive and nullable; ADD COLUMN with no default is a catalog-only change in Postgres.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0114_vanna_near"
down_revision: str | None = "0113_pos_structures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS = ("vn_near", "vn_near_oi", "vn_z")


def upgrade() -> None:
    for c in COLS:
        op.add_column("compass_daily", sa.Column(c, sa.Float(), nullable=True))
    op.add_column("compass_daily", sa.Column("vn_room", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("compass_daily", "vn_room")
    for c in reversed(COLS):
        op.drop_column("compass_daily", c)
