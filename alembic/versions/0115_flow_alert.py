"""flow_alert - sorted big single-stock option prints, one row per contract per day (2026-12-20). Hand-written.

Mithil 12/19-12/20 ("yes" to the Judah Rhodie style flow alerts, doc claude/flow-alert-build-plan-20261219.md; test
claude/flow-alert-sort-test-20261219.md). Each row = the big prints (market-cap tier floor, $100K micro .. $2M mega)
of one contract that day, SORTED before anything is alerted: single leg / vertical / risk reversal / roll / leg of an
unmatched spread (partner prints of the same stock inside +-1 s at 0.45-2.2x the size), sure side (at or inside the
quote's half) and bull / bear direction. Live single-leg sure-side rows post one line to Discord #optionflow; the next
morning's OCC open interest says whether they opened.

Why its own table (not tas_unusual_contract, not tas_daily_contract): tas_unusual_contract rows MEAN "rule v1 met"
(>= 3x OI, >= 5% of the name's day) and six readers (Unusual tab, its history, context, MCP, stock feed, data watch)
rely on that; most big prints never meet it. tas_daily_contract is written after the close by tas_daily_rollup with
totals of every print >= $25k; live alerts need rows intraday. The labels here are rebuildable from tas_prints
(scripts/flow_alerts.py --backfill); oi_next is the one raw field (optionsdata.ai / chain bank, next morning).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0115_flow_alert"
down_revision: str | None = "0114_vanna_near"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "flow_alert",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("root", sa.String(16), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("cp", sa.String(1), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),          # single | vert | rr | roll | leg
        sa.Column("direction", sa.SmallInteger(), nullable=False),  # +1 bullish, -1 bearish, 0 unclear
        sa.Column("sure_pct", sa.Float()),                        # share of lots printed on a sure side of the quote
        sa.Column("tier", sa.String(6)),                          # micro | small | mid | large | mega
        sa.Column("market_cap_usd", sa.Float()),
        sa.Column("lots", sa.Integer()),                          # contracts in the big prints
        sa.Column("premium_usd", sa.Float()),
        sa.Column("buy_lots", sa.Integer()),
        sa.Column("sell_lots", sa.Integer()),
        sa.Column("n_prints", sa.Integer()),
        sa.Column("avg_price", sa.Float()),
        sa.Column("spot", sa.Float()),
        sa.Column("first_ts", sa.DateTime()),                     # ET
        sa.Column("last_ts", sa.DateTime()),
        sa.Column("posted_ts", sa.DateTime()),                    # when the live line went to Discord (ET)
        sa.Column("oi_prev", sa.Integer()),                       # open interest at the day's start
        sa.Column("oi_next", sa.Integer()),                       # open interest after the day (next morning)
        sa.Column("oi_read", sa.String(8)),                       # opened | closed | mixed
        sa.Column("oi_source", sa.String(12)),                    # optionsdata | bank
        sa.Column("ingested_at", sa.DateTime()),
        sa.UniqueConstraint("trade_date", "root", "expiry", "strike", "cp", name="uq_flow_alert"),
    )
    op.create_index("ix_flow_alert_trade_date", "flow_alert", ["trade_date"])
    op.create_index("ix_flow_alert_symbol", "flow_alert", ["symbol"])


def downgrade() -> None:
    op.drop_index("ix_flow_alert_symbol", table_name="flow_alert")
    op.drop_index("ix_flow_alert_trade_date", table_name="flow_alert")
    op.drop_table("flow_alert")
