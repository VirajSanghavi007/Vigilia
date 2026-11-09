"""Auth and audit: users, roles, permissions, server-side sessions, and an
append-only, hash-chained audit_events log.

Sessions are rows, not signed tokens, so revoking one takes effect on the
next request. The browser holds a random token; only its SHA-256 is stored,
so a copy of this table cannot be replayed as a login.

audit_events is tamper-evident twice over: a trigger rejects UPDATE, DELETE
and TRUNCATE, and each row stores the previous row's hash (row_hash covers
every column plus prev_hash; domain/audit defines the exact bytes). Event
IDs are assigned by the writer as last + 1 under an advisory lock, not by a
sequence, so a deleted row shows up as a gap as well as a broken link.

Roles and permissions are seeded here because code checks permission names;
a role without its permissions would fail closed, not open.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-09
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        r"""
        CREATE TABLE users (
            user_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            username      TEXT NOT NULL UNIQUE
                          CHECK (username ~ '^[a-z0-9][a-z0-9._-]{1,62}$'),
            display_name  TEXT NOT NULL CHECK (length(display_name) BETWEEN 1 AND 120),
            email         TEXT,
            password_hash TEXT NOT NULL,
            disabled      BOOLEAN NOT NULL DEFAULT false,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_login_at TIMESTAMPTZ
        );

        CREATE TABLE roles (
            role        TEXT PRIMARY KEY,
            description TEXT NOT NULL
        );
        CREATE TABLE permissions (
            permission  TEXT PRIMARY KEY,
            description TEXT NOT NULL
        );
        CREATE TABLE role_permissions (
            role       TEXT NOT NULL REFERENCES roles ON DELETE CASCADE,
            permission TEXT NOT NULL REFERENCES permissions ON DELETE CASCADE,
            PRIMARY KEY (role, permission)
        );
        CREATE TABLE user_roles (
            user_id    BIGINT NOT NULL REFERENCES users ON DELETE CASCADE,
            role       TEXT NOT NULL REFERENCES roles,
            granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, role)
        );

        INSERT INTO permissions (permission, description) VALUES
            ('ledger:read', 'View transactions and customers from the ledger'),
            ('audit:read',  'View the audit log and verify its hash chain');
        INSERT INTO roles (role, description) VALUES
            ('analyst', 'Investigates activity in the ledger'),
            ('auditor', 'Reviews the ledger and the audit trail');
        INSERT INTO role_permissions (role, permission) VALUES
            ('analyst', 'ledger:read'),
            ('auditor', 'ledger:read'),
            ('auditor', 'audit:read');

        CREATE TABLE sessions (
            session_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id        BIGINT NOT NULL REFERENCES users ON DELETE CASCADE,
            token_hash     BYTEA NOT NULL UNIQUE CHECK (length(token_hash) = 32),
            device         TEXT NOT NULL,
            ip             TEXT,
            started_at     TIMESTAMPTZ NOT NULL,
            last_active_at TIMESTAMPTZ NOT NULL,
            revoked_at     TIMESTAMPTZ
        );
        CREATE INDEX sessions_user_live ON sessions (user_id) WHERE revoked_at IS NULL;

        -- No foreign key to users: the trail must outlive the accounts it
        -- names, and actor_username keeps the name as it was at the time.
        CREATE TABLE audit_events (
            event_id       BIGINT PRIMARY KEY CHECK (event_id > 0),
            occurred_at    TIMESTAMPTZ NOT NULL,
            actor_user_id  BIGINT,
            actor_username TEXT,
            action         TEXT NOT NULL,
            result         TEXT NOT NULL CHECK (result IN ('success', 'failure', 'denied')),
            target         TEXT,
            ip             TEXT,
            user_agent     TEXT,
            session_id     UUID,
            details        JSONB NOT NULL DEFAULT '{}'::jsonb,
            prev_hash      BYTEA NOT NULL CHECK (length(prev_hash) = 32),
            row_hash       BYTEA NOT NULL UNIQUE CHECK (length(row_hash) = 32)
        );
        CREATE INDEX audit_events_actor ON audit_events (actor_username, event_id);
        CREATE INDEX audit_events_action ON audit_events (action, event_id);
        CREATE INDEX audit_events_result ON audit_events (result, event_id);

        CREATE FUNCTION reject_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only; % is not allowed', TG_OP;
        END;
        $$;
        CREATE TRIGGER audit_events_append_only
            BEFORE UPDATE OR DELETE ON audit_events
            FOR EACH ROW EXECUTE FUNCTION reject_audit_change();
        CREATE TRIGGER audit_events_no_truncate
            BEFORE TRUNCATE ON audit_events
            FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE audit_events;
        DROP FUNCTION reject_audit_change();
        DROP TABLE sessions;
        DROP TABLE user_roles;
        DROP TABLE role_permissions;
        DROP TABLE permissions;
        DROP TABLE roles;
        DROP TABLE users;
        """
    )
