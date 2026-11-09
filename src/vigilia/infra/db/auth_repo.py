"""PostgresAuthStore: domain.auth.AuthStore on users, roles and sessions.

Every state change that must be audited (a session created or revoked, a
user created) appends its audit row in the same transaction, through
audit_repo.append_in: if the audit append fails, the change rolls back.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

import psycopg2.errors

from vigilia.domain.audit import NewAuditEvent
from vigilia.domain.auth import (
    AuthUnavailable,
    InvalidNewUser,
    LoginUser,
    NewUser,
    PermissionInfo,
    Principal,
    SessionRecord,
)

from .audit_repo import append_in
from .pool import WritePool

_SESSION_COLUMNS = "session_id::text, user_id, device, ip, started_at, last_active_at, revoked_at"


def _session(row: tuple) -> SessionRecord:
    return SessionRecord(
        session_id=row[0], user_id=row[1], device=row[2], ip=row[3],
        started_at=row[4], last_active_at=row[5], revoked_at=row[6],
    )  # fmt: skip


class PostgresAuthStore:
    def __init__(self, pool: WritePool) -> None:
        self._pool = pool

    def _tx(self) -> Any:
        return self._pool.transaction(AuthUnavailable)

    def find_login_user(self, username: str) -> LoginUser | None:
        with self._tx() as cur:
            cur.execute(
                "SELECT user_id, username, password_hash, disabled FROM users WHERE username = %s", (username,)
            )
            row = cur.fetchone()
        return LoginUser(*row) if row else None

    def create_session(
        self, user_id: int, token_hash: bytes, device: str, ip: str | None, now: datetime, audit: NewAuditEvent
    ) -> SessionRecord:
        with self._tx() as cur:
            cur.execute(
                f"""
                INSERT INTO sessions (user_id, token_hash, device, ip, started_at, last_active_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING {_SESSION_COLUMNS}
                """,  # noqa: S608 (fixed column list)
                (user_id, token_hash, device, ip, now, now),
            )
            record = _session(cur.fetchone())
            cur.execute("UPDATE users SET last_login_at = %s WHERE user_id = %s", (now, user_id))
            # The login row names the session it opened.
            append_in(cur, replace(audit, session_id=record.session_id))
        return record

    def principal_for_token(self, token_hash: bytes) -> tuple[Principal, SessionRecord, bool] | None:
        with self._tx() as cur:
            cur.execute(
                """
                SELECT s.session_id::text, s.user_id, s.device, s.ip, s.started_at, s.last_active_at, s.revoked_at,
                       u.username, u.display_name, u.email, u.disabled, u.created_at, u.last_login_at,
                       COALESCE(array_agg(DISTINCT ur.role) FILTER (WHERE ur.role IS NOT NULL), '{}'),
                       COALESCE(array_agg(DISTINCT rp.permission) FILTER (WHERE rp.permission IS NOT NULL), '{}')
                FROM sessions s
                JOIN users u ON u.user_id = s.user_id
                LEFT JOIN user_roles ur ON ur.user_id = u.user_id
                LEFT JOIN role_permissions rp ON rp.role = ur.role
                WHERE s.token_hash = %s
                GROUP BY s.session_id, u.user_id
                """,
                (token_hash,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        session = _session(row[:7])
        principal = Principal(
            user_id=row[1], username=row[7], display_name=row[8], email=row[9],
            roles=frozenset(row[13]), permissions=frozenset(row[14]), session_id=row[0],
            created_at=row[11], last_login_at=row[12],
        )  # fmt: skip
        return principal, session, bool(row[10])

    def touch_session(self, session_id: str, now: datetime) -> None:
        with self._tx() as cur:
            cur.execute(
                "UPDATE sessions SET last_active_at = %s WHERE session_id = %s::uuid AND revoked_at IS NULL",
                (now, session_id),
            )

    def list_sessions(self, user_id: int) -> list[SessionRecord]:
        with self._tx() as cur:
            cur.execute(
                f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE user_id = %s AND revoked_at IS NULL "  # noqa: S608
                "ORDER BY last_active_at DESC",
                (user_id,),
            )
            return [_session(r) for r in cur.fetchall()]

    def revoke_session(self, user_id: int, session_id: str, now: datetime, audit: NewAuditEvent) -> bool:
        with self._tx() as cur:
            cur.execute(
                """
                UPDATE sessions SET revoked_at = %s
                WHERE session_id = %s::uuid AND user_id = %s AND revoked_at IS NULL
                RETURNING session_id
                """,
                (now, session_id, user_id),
            )
            if cur.fetchone() is None:
                return False
            append_in(cur, audit)
        return True

    def all_permissions(self) -> list[PermissionInfo]:
        with self._tx() as cur:
            cur.execute("SELECT permission, description FROM permissions ORDER BY permission")
            return [PermissionInfo(*r) for r in cur.fetchall()]

    def known_roles(self) -> set[str]:
        with self._tx() as cur:
            cur.execute("SELECT role FROM roles")
            return {r[0] for r in cur.fetchall()}

    def create_user(self, user: NewUser, audit: NewAuditEvent) -> int:
        try:
            with self._tx() as cur:
                cur.execute(
                    """
                    INSERT INTO users (username, display_name, email, password_hash)
                    VALUES (%s, %s, %s, %s) RETURNING user_id
                    """,
                    (user.username, user.display_name, user.email, user.password_hash),
                )
                user_id = cur.fetchone()[0]
                cur.executemany(
                    "INSERT INTO user_roles (user_id, role) VALUES (%s, %s)", [(user_id, r) for r in user.roles]
                )
                append_in(cur, replace(audit, target=audit.target or user.username))
        except psycopg2.errors.UniqueViolation as exc:
            raise InvalidNewUser("Username already exists") from exc
        return user_id

