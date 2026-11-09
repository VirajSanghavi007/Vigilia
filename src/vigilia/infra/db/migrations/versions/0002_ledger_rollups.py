"""Ledger rollups: daily transaction totals and per-customer activity.

Read models derived from the transactions event log, so the dashboard's
whole-ledger summary and the customer list do not aggregate 8.7M rows per
request (4.4s and 0.7s measured on dev-7 before this). The loader maintains
them in the same database transaction as each shard it appends, so they can
never disagree with the ledger; this migration backfills them from whatever
the ledger already holds.

The backfill SQL is deliberately a frozen copy (not imported from
infra/db/rollups.py): an applied migration must not change when app code
does. tests/integration checks both against the ledger.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-07
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- Day is the UTC calendar day of ts. direction is the bank's view:
        -- ours->external outbound, external->ours inbound, ours->ours internal.
        CREATE TABLE tx_daily_rollup (
            day          DATE NOT NULL,
            channel      TEXT NOT NULL,
            direction    TEXT NOT NULL CHECK (direction IN ('outbound', 'inbound', 'internal')),
            cross_border BOOLEAN NOT NULL,
            tx_count     BIGINT NOT NULL,
            volume_cents BIGINT NOT NULL,
            first_ts     TIMESTAMPTZ NOT NULL,
            last_ts      TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (day, channel, direction, cross_border)
        );

        -- A transaction counts once for each distinct customer of ours on
        -- either side (a transfer between two of one customer's accounts
        -- counts once). Customers with no transactions have no row.
        CREATE TABLE customer_activity (
            customer_id BIGINT PRIMARY KEY REFERENCES customers (customer_id),
            tx_count    BIGINT NOT NULL,
            last_tx_ts  TIMESTAMPTZ NOT NULL
        );

        INSERT INTO tx_daily_rollup
        SELECT (t.ts AT TIME ZONE 'UTC')::date,
               t.channel,
               CASE WHEN s.is_internal AND d.is_internal THEN 'internal'
                    WHEN s.is_internal THEN 'outbound' ELSE 'inbound' END,
               s.country <> d.country,
               count(*), sum(t.amount_cents), min(t.ts), max(t.ts)
        FROM transactions t
        JOIN accounts s ON s.account_id = t.src_account_id
        JOIN accounts d ON d.account_id = t.dst_account_id
        GROUP BY 1, 2, 3, 4;

        INSERT INTO customer_activity
        SELECT customer_id, count(*), max(ts)
        FROM (
            SELECT t.tx_id, t.ts, s.customer_id
            FROM transactions t JOIN accounts s ON s.account_id = t.src_account_id
            WHERE s.customer_id IS NOT NULL
            UNION
            SELECT t.tx_id, t.ts, d.customer_id
            FROM transactions t JOIN accounts d ON d.account_id = t.dst_account_id
            WHERE d.customer_id IS NOT NULL
        ) x
        GROUP BY customer_id;

        ANALYZE tx_daily_rollup;
        ANALYZE customer_activity;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE customer_activity;
        DROP TABLE tx_daily_rollup;
        """
    )
