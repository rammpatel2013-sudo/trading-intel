"""compass_daily + cross-asset vol board columns (2026-12-10). Hand-written - never autogenerate.

Mithil 12/10 14:59 "yes, full build with simulation first": the Moontower-style Cross-Asset Volatility board on our
data (scripts/cross_asset_vol_report.py). One row per name per session stays the rule (CLAUDE.md hard rule 8), so
the board's per-name numbers go on compass_daily, written ONLY by that report for its ~19 ETFs:

  xv_iv30        1-month ATM implied vol (decimal) from the day's closing chain (chain-bank maths)
  xv_rv30        1-month realized vol (decimal): average of close-to-close and Yang-Zhang over 21 sessions
  xv_iv_pct      where today's 1-month IV sits in its past year (0-100)
  xv_iv_z        IV z-score against the past 2 years
  xv_spread_pct  where IV minus realized sits in its past year (0-100)
  xv_cone        where IV sits inside the past year of 1-month realized vol (0 = at the low, 100 = at the high)
  xv_term        6-month minus 1-month ATM IV (vol points; below 0 = inverted, near-term stress)
  xv_signal      Rich / Cheap / High IV, below RV / Low IV, above RV (empty when none) - descriptor, not a signal
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0104_cross_asset_vol"
down_revision: str | None = "0103_macro_series"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS = (
    ("xv_iv30", sa.Float()), ("xv_rv30", sa.Float()), ("xv_iv_pct", sa.Float()), ("xv_iv_z", sa.Float()),
    ("xv_spread_pct", sa.Float()), ("xv_cone", sa.Float()), ("xv_term", sa.Float()), ("xv_signal", sa.String(24)),
)


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for name, typ in COLS:
            b.add_column(sa.Column(name, typ, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for name, _ in reversed(COLS):
            b.drop_column(name)
