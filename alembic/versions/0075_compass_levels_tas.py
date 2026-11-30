"""compass_daily: + volume shelves, dollar-volume rank, signed option tape; drop equity_convex_picks (2026-11-22)

Single source of truth (Mithil 11/22 17:57: "single database and source of trust ... all data should be one
table"): compass_daily stays THE one per-name daily table. This revision adds to it
  vp_poc_3m / vp_val_3m / vp_vah_3m / vp_poc_1y / vp_val_1y / vp_vah_1y  volume-at-price from daily bars
  dv_usd / dv_x20 / dv_rank / dv_days / dv_last_comp                    dollar volume and its rank
  tas_prem_usd / tas_buy_pct / tas_net_delta_usd / tas_net_cp_usd       from tas_daily_flow (signed option tape)
and drops equity_convex_picks (0074), which copied compass numbers: the convexity lists are now Compass scanner
flags (cx_up / cx_down / cx_rich / cx_avoid) in compass_daily.flags. Its few rows (from 11/20) are not carried
over - the 11/20 flags are rebuilt by re-running compass for that day. Hand-written (never autogenerate).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0075_compass_levels_tas"
down_revision: str | None = "0074_equity_stages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FLOATS = ("vp_poc_3m", "vp_val_3m", "vp_vah_3m", "vp_poc_1y", "vp_val_1y", "vp_vah_1y", "dv_usd", "dv_x20",
          "tas_prem_usd", "tas_buy_pct", "tas_net_delta_usd", "tas_net_cp_usd")


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for c in FLOATS:
            b.add_column(sa.Column(c, sa.Float(), nullable=True))
        b.add_column(sa.Column("dv_rank", sa.Integer(), nullable=True))
        b.add_column(sa.Column("dv_days", sa.Integer(), nullable=True))
        b.add_column(sa.Column("dv_last_comp", sa.Date(), nullable=True))
    op.drop_index("ix_equity_convex_picks_bucket_date", table_name="equity_convex_picks")
    op.drop_table("equity_convex_picks")


def downgrade() -> None:
    op.create_table(
        "equity_convex_picks",
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("bucket", sa.String(12), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("spot", sa.Float(), nullable=True),
        sa.Column("iv30", sa.Float(), nullable=True),
        sa.Column("iv_rank", sa.Float(), nullable=True),
        sa.Column("hv10", sa.Float(), nullable=True),
        sa.Column("carry", sa.Float(), nullable=True),
        sa.Column("ts_30_90", sa.Float(), nullable=True),
        sa.Column("skew25", sa.Float(), nullable=True),
        sa.Column("skew_rank", sa.Float(), nullable=True),
        sa.Column("code", sa.String(2), nullable=True),
        sa.Column("wstage", sa.Integer(), nullable=True),
        sa.Column("mrs", sa.Float(), nullable=True),
        sa.Column("move20", sa.Float(), nullable=True),
        sa.Column("computed_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("date", "symbol", name="pk_equity_convex_picks"),
    )
    op.create_index("ix_equity_convex_picks_bucket_date", "equity_convex_picks", ["bucket", "date"])
    with op.batch_alter_table("compass_daily") as b:
        for c in ("dv_last_comp", "dv_days", "dv_rank", *reversed(FLOATS)):
            b.drop_column(c)
