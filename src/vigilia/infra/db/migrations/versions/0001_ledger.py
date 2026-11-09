"""Ledger: customers, accounts and the append-only transaction event log.

Mirrors the synthetic bank dataset's Parquet contract (docs/SYNTHETIC_DATA.md
section 5). Ground-truth and investigated labels are deliberately NOT here:
they are evaluation / training inputs, never something the app serves.

Revision ID: 0001
Revises:
Create Date: 2026-11-07
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE customers (
            customer_id   BIGINT PRIMARY KEY,
            customer_type TEXT NOT NULL CHECK (customer_type IN ('individual', 'corporate', 'msb')),
            business_unit TEXT NOT NULL,
            industry      TEXT,
            income_band   TEXT NOT NULL,
            onboard_date  DATE NOT NULL,
            close_date    DATE,
            home_branch   INTEGER NOT NULL,
            risk_tier     TEXT NOT NULL CHECK (risk_tier IN ('low', 'medium', 'high')),
            -- Sort key for the risk-ranked customer list (high first), stored
            -- so keyset pagination can use an index instead of sorting.
            risk_rank     SMALLINT GENERATED ALWAYS AS (
                CASE risk_tier WHEN 'high' THEN 3 WHEN 'medium' THEN 2 ELSE 1 END
            ) STORED
        );
        CREATE INDEX customers_risk_rank_idx ON customers (risk_rank DESC, customer_id);

        -- External accounts (other banks' customers, merchants, employers)
        -- have no customer here; ours always do.
        CREATE TABLE accounts (
            account_id   BIGINT PRIMARY KEY,
            customer_id  BIGINT REFERENCES customers (customer_id),
            is_internal  BOOLEAN NOT NULL,
            account_type TEXT NOT NULL,
            country      CHAR(2) NOT NULL,
            opened_date  DATE,
            CHECK (is_internal = (customer_id IS NOT NULL))
        );
        CREATE INDEX accounts_customer_idx ON accounts (customer_id) WHERE customer_id IS NOT NULL;

        -- The source-of-truth event log (ROADMAP step 4). Workflow state such
        -- as "on hold" or "cleared" will live in its own tables, never as an
        -- update to these rows.
        CREATE TABLE transactions (
            tx_id          BIGINT PRIMARY KEY,
            ts             TIMESTAMPTZ NOT NULL,
            src_account_id BIGINT NOT NULL REFERENCES accounts (account_id),
            dst_account_id BIGINT NOT NULL REFERENCES accounts (account_id),
            amount_cents   BIGINT NOT NULL CHECK (amount_cents > 0),
            currency       CHAR(3) NOT NULL,
            channel        TEXT NOT NULL
        );
        CREATE INDEX transactions_ts_idx ON transactions (ts, tx_id);
        CREATE INDEX transactions_src_idx ON transactions (src_account_id, ts);
        CREATE INDEX transactions_dst_idx ON transactions (dst_account_id, ts);
        CREATE INDEX transactions_channel_idx ON transactions (channel, ts, tx_id);

        -- Append-only: a row-level UPDATE or DELETE is refused by the database
        -- itself, not just by convention. TRUNCATE (a full reload of a
        -- regenerated dataset, loader --replace) is still possible on purpose.
        CREATE FUNCTION reject_event_log_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'transactions is an append-only event log; % is not allowed', TG_OP;
        END;
        $$;
        CREATE TRIGGER transactions_append_only
            BEFORE UPDATE OR DELETE ON transactions
            FOR EACH ROW EXECUTE FUNCTION reject_event_log_change();

        -- Which dataset and which shards are loaded: makes the loader
        -- resumable and stops two different generated datasets being mixed.
        CREATE TABLE ledger_loads (
            shard             TEXT PRIMARY KEY,
            dataset           TEXT NOT NULL,
            generator_version TEXT NOT NULL,
            rows              BIGINT NOT NULL,
            loaded_at         TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE ledger_loads;
        DROP TABLE transactions;
        DROP FUNCTION reject_event_log_change();
        DROP TABLE accounts;
        DROP TABLE customers;
        """
    )
