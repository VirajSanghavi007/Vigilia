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
    AuthStateChanged,
    AuthUnavailable,
    InvalidNewUser,
    LoginUser,
    NewUser,
    PermissionInfo,
    Principal,
    SessionRecord,
)
from vigilia.domain.auth.factors import AuthFlow, MfaAccount, MfaProof

from .audit_repo import append_in
from .pool import WritePool


def _session(row: tuple) -> SessionRecord:
    return SessionRecord(
        session_id=row[0], user_id=row[1], device=row[2], ip=row[3],
        started_at=row[4], last_active_at=row[5], revoked_at=row[6],
    )  # fmt: skip


def _create_session(cur, user_id, token_hash, device, audit, *, verified=False, prior_hash=None):
    cur.execute(
        """
        INSERT INTO sessions (user_id, token_hash, device, ip, started_at, last_active_at, mfa_verified)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING session_id::text, user_id, device, ip, started_at, last_active_at, revoked_at
        """,
        (user_id, token_hash, device, audit.ip, audit.occurred_at, audit.occurred_at, verified),
    )
    record = _session(cur.fetchone())
    cur.execute("UPDATE users SET last_login_at = %s WHERE user_id = %s", (audit.occurred_at, user_id))
    if prior_hash is not None:
        cur.execute(
            "UPDATE sessions SET revoked_at = %s WHERE token_hash = %s AND revoked_at IS NULL",
            (audit.occurred_at, prior_hash),
        )
    append_in(cur, replace(audit, session_id=record.session_id))
    return record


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
        self, user_id: int, token_hash: bytes, device: str, ip: str | None, now: datetime, audit: NewAuditEvent,
        *, prior_hash: bytes | None = None,
    ) -> SessionRecord:
        with self._tx() as cur:
            cur.execute(
                "SELECT user_id FROM users WHERE user_id = %s AND NOT disabled AND totp_secret IS NULL FOR UPDATE",
                (user_id,),
            )
            if cur.fetchone() is None:
                raise AuthStateChanged
            return _create_session(cur, user_id, token_hash, device, replace(audit, ip=ip, occurred_at=now),
                                   prior_hash=prior_hash)

    def principal_for_token(self, token_hash: bytes) -> tuple[Principal, SessionRecord, bool] | None:
        with self._tx() as cur:
            cur.execute(
                """
                SELECT s.session_id::text, s.user_id, s.device, s.ip, s.started_at, s.last_active_at, s.revoked_at,
                       u.username, u.display_name, u.email, u.disabled, u.created_at, u.last_login_at,
                       COALESCE(array_agg(DISTINCT ur.role) FILTER (WHERE ur.role IS NOT NULL), '{}'),
                       COALESCE(array_agg(DISTINCT rp.permission) FILTER (WHERE rp.permission IS NOT NULL), '{}'),
                       NOT s.mfa_verified AND (u.totp_secret IS NOT NULL OR COALESCE(bool_or(r.mfa_required), false))
                FROM sessions s
                JOIN users u ON u.user_id = s.user_id
                LEFT JOIN user_roles ur ON ur.user_id = u.user_id
                LEFT JOIN roles r ON r.role = ur.role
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
            mfa_enrollment_required=row[15],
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
                "SELECT session_id::text, user_id, device, ip, started_at, last_active_at, revoked_at "
                "FROM sessions WHERE user_id = %s AND revoked_at IS NULL ORDER BY last_active_at DESC",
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

    def mfa_account(self, user_id: int) -> MfaAccount | None:
        with self._tx() as cur:
            cur.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM user_roles ur JOIN roles r ON ur.role = r.role
                    WHERE ur.user_id = u.user_id AND r.mfa_required
                ), totp_secret, totp_pending, totp_pending_until
                FROM users u WHERE user_id = %s AND NOT disabled
                """,
                (user_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        required, secret, pending, until = row
        return MfaAccount(required, bytes(secret) if secret else None, bytes(pending) if pending else None, until)

    def start_mfa_setup(self, user_id: int, secret: bytes, until: datetime, audit: NewAuditEvent) -> bool:
        with self._tx() as cur:
            cur.execute(
                """
                UPDATE users SET totp_pending = %s, totp_pending_until = %s
                WHERE user_id = %s AND NOT disabled AND totp_secret IS NULL
                """,
                (secret, until, user_id),
            )
            if not cur.rowcount:
                return False
            append_in(cur, audit)
            return True

    def confirm_mfa_setup(
        self, user_id: int, secret: bytes, step: int, recovery: list[bytes], token_hash: bytes, audit: NewAuditEvent
    ) -> bool:
        with self._tx() as cur:
            cur.execute(
                """
                UPDATE users SET totp_secret = totp_pending, totp_last_step = %s,
                                 totp_pending = NULL, totp_pending_until = NULL
                WHERE user_id = %s AND NOT disabled AND totp_secret IS NULL
                    AND totp_pending = %s AND totp_pending_until > %s
                """,
                (step, user_id, secret, audit.occurred_at),
            )
            if not cur.rowcount:
                return False
            cur.execute(
                """
                UPDATE sessions SET mfa_verified = true, token_hash = %s
                WHERE session_id = %s AND user_id = %s AND revoked_at IS NULL
                """,
                (token_hash, audit.session_id, user_id),
            )
            if not cur.rowcount:
                raise AuthStateChanged
            cur.execute(
                """
                UPDATE sessions SET revoked_at = %s
                WHERE user_id = %s AND session_id <> %s AND revoked_at IS NULL
                """,
                (audit.occurred_at, user_id, audit.session_id),
            )
            cur.executemany("INSERT INTO mfa_recovery_codes VALUES (%s, %s)", [(user_id, h) for h in recovery])
            append_in(cur, audit)
            return True

    def set_mfa_policy(self, role: str, required: bool, audit: NewAuditEvent) -> bool:
        with self._tx() as cur:
            cur.execute("UPDATE roles SET mfa_required = %s WHERE role = %s", (required, role))
            if not cur.rowcount:
                return False
            append_in(cur, audit)
            return True

    def save_flow(self, token_hash: bytes, flow: AuthFlow, audit: NewAuditEvent) -> None:
        with self._tx() as cur:
            cur.execute(
                """
                DELETE FROM auth_flows WHERE token_hash IN (
                    SELECT token_hash FROM auth_flows WHERE expires_at <= %s
                    ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED
                )
                """,
                (audit.occurred_at,),
            )
            cur.execute(
                """
                INSERT INTO auth_flows (token_hash, kind, expires_at, user_id, username, nonce, verifier,
                                        browser_hash, prior_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (token_hash, flow.kind, flow.expires_at, flow.user_id, flow.username, flow.nonce, flow.verifier,
                 flow.browser_hash, flow.prior_hash),
            )
            append_in(cur, audit)

    def get_mfa_flow(self, token_hash: bytes, now: datetime) -> AuthFlow | None:
        with self._tx() as cur:
            cur.execute(
                """
                SELECT expires_at, user_id, username FROM auth_flows
                WHERE token_hash = %s AND kind = 'mfa' AND expires_at > %s
                """,
                (token_hash, now),
            )
            row = cur.fetchone()
        return AuthFlow("mfa", *row) if row else None

    def take_oidc_flow(self, token_hash: bytes, browser_hash: bytes, now: datetime) -> AuthFlow | None:
        with self._tx() as cur:
            cur.execute(
                """
                DELETE FROM auth_flows
                WHERE token_hash = %s AND browser_hash = %s AND kind = 'oidc' AND expires_at > %s
                RETURNING expires_at, nonce, verifier, prior_hash
                """,
                (token_hash, browser_hash, now),
            )
            row = cur.fetchone()
        if row is None:
            return None
        expires, nonce, verifier, prior = row
        return AuthFlow("oidc", expires, nonce=nonce, verifier=verifier, prior_hash=bytes(prior) if prior else None)

    def complete_mfa(
        self, flow_hash: bytes, expected_secret: bytes, proof: MfaProof, token_hash: bytes,
        device: str, events: tuple[NewAuditEvent, NewAuditEvent],
    ) -> bool:
        verification, login = events
        now = login.occurred_at
        with self._tx() as cur:
            cur.execute(
                """
                SELECT user_id, prior_hash FROM auth_flows
                WHERE token_hash = %s AND kind = 'mfa' AND expires_at > %s
                FOR UPDATE
                """,
                (flow_hash, now),
            )
            flow = cur.fetchone()
            if flow is None:
                return False
            user_id, prior_hash = flow
            cur.execute(
                """
                SELECT user_id FROM users WHERE user_id = %s AND NOT disabled AND totp_secret = %s FOR UPDATE
                """,
                (user_id, expected_secret),
            )
            if cur.fetchone() is None:
                return False
            if proof.step is not None:
                cur.execute(
                    "UPDATE users SET totp_last_step = %s WHERE user_id = %s AND totp_last_step < %s",
                    (proof.step, user_id, proof.step),
                )
            else:
                cur.execute(
                    "DELETE FROM mfa_recovery_codes WHERE user_id = %s AND code_hash = %s",
                    (user_id, proof.recovery_hash),
                )
            if not cur.rowcount:
                return False
            cur.execute("DELETE FROM auth_flows WHERE token_hash = %s", (flow_hash,))
            session = _create_session(cur, user_id, token_hash, device, login, verified=True, prior_hash=prior_hash)
            append_in(cur, replace(verification, session_id=session.session_id))
            return True

    def oidc_user(self, issuer: str, subject: str, verified_email: str | None, audit: NewAuditEvent) -> LoginUser | None:
        with self._tx() as cur:
            cur.execute(
                """
                SELECT u.user_id, u.username, u.password_hash, u.disabled
                FROM oidc_identities i JOIN users u ON u.user_id = i.user_id
                WHERE i.issuer = %s AND i.subject = %s
                """,
                (issuer, subject),
            )
            linked = cur.fetchone()
            if linked:
                return LoginUser(*linked)
            if not verified_email:
                return None
            cur.execute(
                """
                SELECT user_id, username, password_hash, disabled FROM users
                WHERE email IS NOT NULL AND lower(btrim(email)) = %s ORDER BY user_id LIMIT 2 FOR UPDATE
                """,
                (verified_email,),
            )
            matches = cur.fetchall()
            if len(matches) != 1 or matches[0][3]:
                return None
            user = LoginUser(*matches[0])
            cur.execute(
                """
                INSERT INTO oidc_identities (issuer, subject, user_id) VALUES (%s, %s, %s)
                ON CONFLICT DO NOTHING RETURNING user_id
                """,
                (issuer, subject, user.user_id),
            )
            if cur.fetchone() is None:
                cur.execute("SELECT user_id FROM oidc_identities WHERE issuer = %s AND subject = %s",
                            (issuer, subject))
                return user if cur.fetchone() == (user.user_id,) else None
            append_in(cur, replace(audit, actor_user_id=user.user_id, actor_username=user.username))
            return user

