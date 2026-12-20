"""SPX vanna regime numbers on sd_levels (2026-12-20). Hand-written - never autogenerate. Follows 0115_flow_alert (ship_20261220_flowalerts).

Mithil 12/20 05:12: "yes to all recommondation and fixing data gap as long as u follow rules of how we collect and
store and pull data". The vanna-regime view (near / total vanna, charm, call / put gamma, near / total OI, 7- and
30-day ATM IV) is worked out ONCE by trading_intel/greeks/vanna_regime.py and stored here, on the existing per-minute
house-levels table (market-level, not per name - hard rule 8: no new table):
  book 'all'   sd_live.py fills these columns on its minute row (OI-weighted, every expiry it holds)
  book 'am835' one row per session from the 08:35 SPX book (index_walls_am step vanna_regime_am), back-filled 7/28
Pages read them back from sd_levels only. Additive and nullable (catalog-only ADD COLUMN in Postgres).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0116_vanna_regime"
down_revision: str | None = "0115_flow_alert"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS = (
    "vex_near_bn", "vex_all_bn", "vex_near_oi",
    "vex_c_near_bn", "vex_p_near_bn", "vex_c_all_bn", "vex_p_all_bn",
    "chex_near_bn", "chex_all_bn", "chex_near_oi",
    "chex_c_near_bn", "chex_p_near_bn", "chex_c_all_bn", "chex_p_all_bn",
    "gex_calls_bn", "gex_puts_bn", "oi_near", "oi_all", "iv_7d", "iv_30d",
)


def upgrade() -> None:
    for c in COLS:
        op.add_column("sd_levels", sa.Column(c, sa.Float(), nullable=True))


def downgrade() -> None:
    for c in reversed(COLS):
        op.drop_column("sd_levels", c)
