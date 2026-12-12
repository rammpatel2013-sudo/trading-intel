"""wall_levels: official basis + the matched-OI view beside it (2026-12-12). Hand-written - never autogenerate.

Mithil 12/12 (Single Definition Plan v4 D7): the official call / put wall = raw OI + today's volume per contract;
the matched same-strike call/put OI version (the 12/11 rule) is kept BESIDE it as a sensitivity view, not proof
of boxes. Adds the matched-view walls and a basis label; matched_oi_removed now means "OI the matched view took
off" (the official walls take nothing off). Rows written before this migration hold the 12/11 rule in
call_wall / put_wall: wall_levels re-runs the last 10 days in the ship.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0107_wall_levels_views"
down_revision: str | None = "0106_wall_levels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("wall_levels", sa.Column("basis", sa.String(40), nullable=True))
    op.add_column("wall_levels", sa.Column("matched_call_wall", sa.Float(), nullable=True))
    op.add_column("wall_levels", sa.Column("matched_put_wall", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("wall_levels", "matched_put_wall")
    op.drop_column("wall_levels", "matched_call_wall")
    op.drop_column("wall_levels", "basis")
