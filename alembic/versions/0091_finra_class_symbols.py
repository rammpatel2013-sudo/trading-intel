"""finra_short_volume class-share spelling (2026-12-03): BRK/B -> BRK-B

FINRA's daily file writes class shares with a slash (BRK/B, BF/B); our universe uses a dash (BRK-B), so those
names never got a dark ratio. desk/store.save_finra now normalizes on write; this renames the rows already stored.
A row whose dashed spelling already exists for that date is left alone (no clash). Data only - no schema change.
Hand-written - never autogenerate.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0091_finra_class_symbols"
down_revision: str | None = "0090_jaguar_trades"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        r"""
        UPDATE finra_short_volume f
           SET symbol = regexp_replace(f.symbol, '^([A-Z]{1,6})/([A-Z])$', '\1-\2')
         WHERE f.symbol ~ '^[A-Z]{1,6}/[A-Z]$'
           AND NOT EXISTS (
               SELECT 1 FROM finra_short_volume g
                WHERE g.date = f.date
                  AND g.symbol = regexp_replace(f.symbol, '^([A-Z]{1,6})/([A-Z])$', '\1-\2'))
        """
    )


def downgrade() -> None:
    pass  # spelling fix only; nothing to undo
