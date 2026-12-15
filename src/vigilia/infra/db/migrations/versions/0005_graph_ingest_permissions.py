from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UPGRADE_SQL = (
    "INSERT INTO permissions (permission, description) VALUES "
    "('graph:read', 'Explore the transaction graph and run read-only Cypher'), "
    "('ingest:write', 'Write transactions and edges into the graph'); "
    "INSERT INTO roles (role, description) VALUES ('admin', 'Operates the platform: data ingestion'); "
    "INSERT INTO role_permissions (role, permission) VALUES "
    "('analyst', 'graph:read'), ('auditor', 'graph:read'), ('admin', 'ingest:write');"
)

DOWNGRADE_SQL = (
    "DELETE FROM user_roles WHERE role = 'admin'; "
    "DELETE FROM role_permissions WHERE permission IN ('graph:read', 'ingest:write'); "
    "DELETE FROM roles WHERE role = 'admin'; "
    "DELETE FROM permissions WHERE permission IN ('graph:read', 'ingest:write');"
)


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
