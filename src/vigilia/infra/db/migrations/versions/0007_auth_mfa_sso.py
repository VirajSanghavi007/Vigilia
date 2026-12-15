from alembic import op

revision = "0007_auth_mfa_sso"
down_revision = "0006_reports_rules"
branch_labels = None
depends_on = None

UPGRADE_SQL = """
ALTER TABLE roles ADD COLUMN mfa_required boolean NOT NULL DEFAULT false;
ALTER TABLE sessions ADD COLUMN mfa_verified boolean NOT NULL DEFAULT false;
ALTER TABLE users
    ADD COLUMN totp_secret bytea,
    ADD COLUMN totp_pending bytea,
    ADD COLUMN totp_pending_until timestamptz,
    ADD COLUMN totp_last_step bigint;

CREATE TABLE mfa_recovery_codes (
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    code_hash bytea NOT NULL,
    PRIMARY KEY (user_id, code_hash)
);

CREATE TABLE auth_flows (
    token_hash bytea PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('mfa', 'oidc')),
    expires_at timestamptz NOT NULL,
    user_id bigint REFERENCES users ON DELETE CASCADE,
    username text,
    nonce text,
    verifier text,
    browser_hash bytea,
    prior_hash bytea
);
CREATE INDEX auth_flows_expiry ON auth_flows (expires_at);

CREATE TABLE oidc_identities (
    issuer text NOT NULL,
    subject text NOT NULL,
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (issuer, subject),
    UNIQUE (issuer, user_id)
);
CREATE INDEX users_oidc_email ON users (lower(btrim(email))) WHERE email IS NOT NULL;

INSERT INTO permissions (permission, description) VALUES ('auth:mfa_policy', 'Manage role MFA requirements');
INSERT INTO role_permissions (role, permission) VALUES ('admin', 'auth:mfa_policy');
"""

DOWNGRADE_SQL = """
DELETE FROM role_permissions WHERE permission = 'auth:mfa_policy';
DELETE FROM permissions WHERE permission = 'auth:mfa_policy';
DROP INDEX users_oidc_email;
DROP TABLE oidc_identities, auth_flows, mfa_recovery_codes;
ALTER TABLE users DROP COLUMN totp_secret, DROP COLUMN totp_pending,
    DROP COLUMN totp_pending_until, DROP COLUMN totp_last_step;
ALTER TABLE sessions DROP COLUMN mfa_verified;
ALTER TABLE roles DROP COLUMN mfa_required;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
