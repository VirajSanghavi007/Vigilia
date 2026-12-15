from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE alerts (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            fingerprint TEXT NOT NULL UNIQUE,
            rule TEXT NOT NULL,
            rule_name TEXT NOT NULL,
            typology TEXT NOT NULL,
            severity TEXT NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low')),
            score SMALLINT NOT NULL CHECK (score BETWEEN 0 AND 100),
            status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'in_review', 'escalated', 'closed')),
            customer_id BIGINT NOT NULL,
            amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
            detected_at TIMESTAMPTZ NOT NULL,
            due_at TIMESTAMPTZ NOT NULL,
            assignee TEXT,
            narrative TEXT NOT NULL
        );
        CREATE INDEX alerts_rank_idx ON alerts (score DESC, detected_at DESC, id DESC);
        CREATE INDEX alerts_customer_idx ON alerts (customer_id);

        CREATE TABLE alert_transactions (
            alert_id BIGINT NOT NULL REFERENCES alerts ON DELETE CASCADE,
            tx_id BIGINT NOT NULL,
            position INTEGER NOT NULL CHECK (position >= 0),
            PRIMARY KEY (alert_id, position),
            UNIQUE (alert_id, tx_id)
        );

        CREATE FUNCTION clear_alerts_on_ledger_replace() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            TRUNCATE alerts, alert_transactions;
            RETURN NULL;
        END;
        $$;
        CREATE TRIGGER transactions_clear_alerts
            AFTER TRUNCATE ON transactions FOR EACH STATEMENT
            EXECUTE FUNCTION clear_alerts_on_ledger_replace();

        INSERT INTO permissions (permission, description) VALUES
            ('alerts:read', 'Views detection alerts and their evidence'),
            ('alerts:write', 'Updates alert workflow and adds notes');
        INSERT INTO role_permissions (role, permission)
            SELECT rp.role, p.permission
            FROM role_permissions rp CROSS JOIN permissions p
            WHERE rp.permission = 'ledger:read' AND p.permission IN ('alerts:read', 'alerts:write');
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM permissions WHERE permission IN ('alerts:read', 'alerts:write');
        DROP TRIGGER transactions_clear_alerts ON transactions;
        DROP FUNCTION clear_alerts_on_ledger_replace();
        DROP TABLE alert_transactions;
        DROP TABLE alerts;
        """
    )
