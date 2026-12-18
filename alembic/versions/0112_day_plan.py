"""Day plan rows on newsletter_scenarios (2026-12-17). Hand-written - never autogenerate.

Mithil 12/17: our SPX plan beside Doc's inside the 0DTE card, plus a 12:00 / 14:00 text post. Our plan (source
OUR_PLAN) and Doc's (source DOC_PLAN) are IF/THEN scenarios like every other newsletter scenario, so they live here
(one table: add columns, never a parallel table). One 'meta' row, one 'level' row per role (lid, gate, anchor, chop,
A, B, up ...), one 'if' row per scenario. Additive, nullable; the LLM rows of letters_fetch leave them empty.
(Replaces the unshipped 0112_plan_grades - no grading, Mithil 12/17.)
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0112_day_plan"
down_revision: str | None = "0111_auction_all"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS = (("kind", sa.String(8)), ("role", sa.String(12)), ("level", sa.Float()), ("level_hi", sa.Float()),
        ("labels", sa.String(200)))


def upgrade() -> None:
    for name, typ in COLS:
        op.add_column("newsletter_scenarios", sa.Column(name, typ, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(COLS):
        op.drop_column("newsletter_scenarios", name)
