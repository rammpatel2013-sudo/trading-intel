"""post_channels + post_routes + dsm_tasks - one place that says what we send and where (2026-12-20). Hand-written.

Mithil 12/20 21:07: "create a table or listing of what we are creating for discord, which part of code do this, which
channel its posting ... if in future I want to change this posting to telegram or different discord channel then its
one area we switch and its applied everywhere ... same for telegram post and all of our DSM task ... one source one
truth". Before this the channel was written into eight files, the Telegram on / off list into a ninth, and the DSM
list lived in notes. No other table holds any of it.

The rows are filled by ``python -m trading_intel.scheduler.jobs.posts --sync`` (new posts only; it never changes a
switch) and by the NAS scheduler copy (scripts/nas/dsm_sync.sh).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0117_post_routes"
down_revision: str | None = "0116_vanna_regime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "post_channels",
        sa.Column("name", sa.String(32), primary_key=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("secret_name", sa.String(64), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("ingested_at", sa.DateTime()),
    )
    op.create_table(
        "post_routes",
        sa.Column("post", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(80), nullable=False),
        sa.Column("what", sa.Text()),
        sa.Column("send_to", sa.String(160), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("code", sa.String(160)),
        sa.Column("runs_in", sa.String(200)),
        sa.Column("fixed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("changed_at", sa.DateTime()),
        sa.Column("last_sent_at", sa.DateTime()),
        sa.Column("last_sent_to", sa.String(160)),
        sa.Column("last_ok", sa.Boolean()),
        sa.Column("ingested_at", sa.DateTime()),
    )
    op.create_table(
        "dsm_tasks",
        sa.Column("task_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("enabled", sa.Boolean()),
        sa.Column("owner", sa.String(32)),
        sa.Column("kind", sa.String(40)),
        sa.Column("days", sa.String(80)),
        sa.Column("run_time", sa.String(16)),
        sa.Column("command", sa.Text()),
        sa.Column("last_run", sa.String(40)),
        sa.Column("last_status", sa.String(80)),
        sa.Column("removed_at", sa.DateTime()),
        sa.Column("ingested_at", sa.DateTime()),
    )


def downgrade() -> None:
    op.drop_table("dsm_tasks")
    op.drop_table("post_routes")
    op.drop_table("post_channels")
