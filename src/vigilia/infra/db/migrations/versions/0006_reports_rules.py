from alembic import op

revision = "0006_reports_rules"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE detection_rules (
            key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            typology TEXT NOT NULL,
            severity TEXT NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low')),
            status TEXT NOT NULL CHECK (status IN ('active', 'testing', 'disabled')),
            description TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX alerts_rule_status_idx ON alerts (rule, status);
        INSERT INTO detection_rules (key, name, typology, severity, status, description, created_by, created_at, updated_at)
        SELECT key, name, typology, 'medium', 'active', description, 'system', now(), now()
        FROM (VALUES
            ('structuring_cash', 'Cash structuring below $10k', 'Structuring',
             'Repeated cash deposits below $10,000 within seven days.'),
            ('rapid_pass_through', 'Rapid pass-through', 'Rapid pass-through',
             'A large credit followed by an outgoing transfer within 48 hours.'),
            ('fan_in', 'Fan-in transfers', 'Fan-in', 'Transfers from many distinct counterparties within seven days.'),
            ('fan_out', 'Fan-out transfers', 'Fan-out', 'Transfers to many distinct counterparties within seven days.'),
            ('cycle', 'Internal transfer cycle', 'Cycle', 'A short cycle of transfers between internal accounts.'),
            ('large_cash', 'Large cash transaction', 'Large cash', 'Cash deposits or withdrawals of at least $10,000.')
        ) seed(key, name, typology, description);

        CREATE SEQUENCE sar_report_number AS BIGINT;
        CREATE TABLE sar_reports (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('draft', 'in_review', 'filed')),
            alert_ids TEXT[] NOT NULL CHECK (cardinality(alert_ids) > 0),
            customer_id BIGINT NOT NULL,
            narrative TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            filed_at TIMESTAMPTZ,
            CHECK ((status = 'filed') = (filed_at IS NOT NULL))
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE sar_reports;
        DROP SEQUENCE sar_report_number;
        DROP INDEX alerts_rule_status_idx;
        DROP TABLE detection_rules;
    """)
