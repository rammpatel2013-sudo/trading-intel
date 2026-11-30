"""Minute chain bank + skew tilt events (2026-11-25, Mithil 11/24 MAP / Skew tab builds). Hand-written.

1. greeks_chain (the owner of per-contract chain snapshots, rule 1) gains the four per-minute fields the
   cockpit's minute log carries and the chain bank never stored: bid, ask, vol_buy, vol_sell (vendor
   buy / sell volume split, day-cumulative contracts). The Convex minute writer files them with
   source 'convex_min': same-day expiry near the money every minute, the whole pull (0-36 days, +-4.2%)
   every 30 minutes. No new chain table.
2. tilt_events (new, derived): one row per skew-tilt event on the Skew tab - "calls rich near the day's
   high / low / middle", "puts rich ...", a quadrant change, a dealer re-price spike - with SPX 15 and 30
   minutes later, so the page's badge can show its own record. Key date + symbol + minute + kind.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0082_minute_chain_tilt"
down_revision: str | None = "0081_skew_ratio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("greeks_chain", sa.Column("bid", sa.Float(), nullable=True))
    op.add_column("greeks_chain", sa.Column("ask", sa.Float(), nullable=True))
    op.add_column("greeks_chain", sa.Column("vol_buy", sa.Integer(), nullable=True))
    op.add_column("greeks_chain", sa.Column("vol_sell", sa.Integer(), nullable=True))
    op.create_table(
        "tilt_events",
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("minute", sa.SmallInteger(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("z_call", sa.Float(), nullable=True),
        sa.Column("z_put", sa.Float(), nullable=True),
        sa.Column("pos_in_range", sa.Float(), nullable=True),
        sa.Column("spot", sa.Float(), nullable=True),
        sa.Column("chg_15m", sa.Float(), nullable=True),
        sa.Column("chg_30m", sa.Float(), nullable=True),
        sa.Column("strength", sa.Float(), nullable=True),
        sa.Column("rule", sa.String(16), nullable=False, server_default="tilt-v0"),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("date", "symbol", "minute", "kind", name="pk_tilt_events"),
    )


def downgrade() -> None:
    op.drop_table("tilt_events")
    op.drop_column("greeks_chain", "vol_sell")
    op.drop_column("greeks_chain", "vol_buy")
    op.drop_column("greeks_chain", "ask")
    op.drop_column("greeks_chain", "bid")
