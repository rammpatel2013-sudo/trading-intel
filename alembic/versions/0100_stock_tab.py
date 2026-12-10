"""compass_daily + Stock tab columns (2026-12-10). Hand-written - never autogenerate.

Mithil 12/10 ("i want everything visible on cockpit, able to filter and see ... lets say i want to see MU ... use AI
interpretation"): the cockpit Stock tab. One row per name per session stays the rule (CLAUDE.md hard rule 8), so the
flip-watch checks and the nightly local-AI read go on compass_daily, not a new table.

  fw_drop   price down 5%+ over the last 3 sessions
  fw_skew   30-day skew rank <= 0.40 today after >= 0.90 on one of the 3 sessions before (put skew let go)
  fw_calls  call open interest built >= 1.5x puts and >= the name's own 80th-percentile day (last 20 sessions)
  fw_n      how many of the three are on (0-3). Watch-only: the 12/10 test found no edge (claude/skewflip-test-20261210.md)
  ai_read   the night's local-Ollama read of the name (plain English, descriptors only - rule 4)
  ai_at     when it was written; ai_model = which local model wrote it
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0100_stock_tab"
down_revision: str | None = "0099_tas_unusual_contract"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS = (
    ("fw_drop", sa.Boolean()), ("fw_skew", sa.Boolean()), ("fw_calls", sa.Boolean()), ("fw_n", sa.Integer()),
    ("ai_read", sa.Text()), ("ai_at", sa.DateTime()), ("ai_model", sa.String(40)),
)


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for name, typ in COLS:
            b.add_column(sa.Column(name, typ, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for name, _ in reversed(COLS):
            b.drop_column(name)
