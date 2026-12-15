"""In-memory stand-ins for AuthStore, AuditLog and PasswordHasher, with the
same contracts as the Postgres ones, plus an `auth_api` helper that wires
them into the FastAPI app with a movable clock.

The audit fake seals rows with the real domain hashing, so chain checks in
router tests exercise the real code. `down = True` on either store makes
every call raise its *Unavailable error, as a lost database would.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from vigilia.domain.audit import (
    GENESIS_HASH,
    AuditEvent,
    AuditFilter,
    AuditPage,
    AuditUnavailable,
    ChainReport,
    NewAuditEvent,
    decode_cursor,
    encode_cursor,
    seal,
    validate_query,
    verify_chain,
)
from vigilia.domain.auth import (
    AUDIT_READ,
    GRAPH_READ,
    INGEST_WRITE,
    LEDGER_READ,
    AuthStateChanged,
    AuthUnavailable,
    InvalidNewUser,
    LoginUser,
    NewUser,
    PermissionInfo,
    Principal,
    SessionRecord,
)
from vigilia.domain.auth.factors import MFA_POLICY, AuthFlow, MfaAccount

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
PASSWORD = "correct horse battery"  # noqa: S105 (test fixture)

ROLE_PERMISSIONS = {
    "analyst": {LEDGER_READ, GRAPH_READ},
    "auditor": {LEDGER_READ, AUDIT_READ, GRAPH_READ},
    "admin": {INGEST_WRITE, MFA_POLICY},
    "nobody": set(),
}
PERMISSIONS = [
    PermissionInfo(AUDIT_READ, "View the audit log"),
    PermissionInfo(LEDGER_READ, "View the ledger"),
]


class FakeHasher:
    """'h:' + password; counts calls so tests can see the dummy check ran."""

    def __init__(self) -> None:
        self.verified = 0
        self.dummies = 0

    def hash(self, password: str) -> str:
        return "h:" + password

    def verify(self, password_hash: str, password: str) -> bool:
        self.verified += 1
        return password_hash == "h:" + password

    def dummy_verify(self, password: str) -> None:
        self.dummies += 1


class FakeAuditLog:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise AuditUnavailable("Audit store down")

    def append_unchecked(self, e: NewAuditEvent) -> AuditEvent:
        prev = self.events[-1].row_hash if self.events else GENESIS_HASH
        sealed = seal(len(self.events) + 1, e, prev)
        self.events.append(sealed)
        return sealed

    def append(self, event: NewAuditEvent) -> AuditEvent:
        self._check()
        return self.append_unchecked(event)

    def list_events(self, flt: AuditFilter, limit: int, cursor: str | None = None) -> AuditPage:
        self._check()
        validate_query(flt, limit)
        before = decode_cursor(cursor) if cursor is not None else None
        rows = [
            e for e in reversed(self.events)
            if (not flt.actions or e.action in flt.actions)
            and (flt.result is None or e.result == flt.result)
            and (flt.actor is None or e.actor_username == flt.actor)
            and (flt.start is None or e.occurred_at >= flt.start)
            and (flt.end is None or e.occurred_at < flt.end)
            and (before is None or e.event_id < before)
        ]  # fmt: skip
        items = rows[:limit]
        return AuditPage(items, encode_cursor(items[-1].event_id) if len(rows) > limit else None)

    def get_with_previous(self, event_id: int) -> tuple[AuditEvent, AuditEvent | None] | None:
        self._check()
        by_id = {e.event_id: e for e in self.events}
        if event_id not in by_id:
            return None
        return by_id[event_id], by_id.get(event_id - 1)

    def verify(self) -> ChainReport:
        self._check()
        return verify_chain(self.events)

    def actions(self) -> list[str]:
        return [e.action for e in self.events]


@dataclass
class _User:
    login: LoginUser
    display_name: str
    email: str | None
    roles: tuple[str, ...]
    created_at: datetime = T0 - timedelta(days=30)
    last_login_at: datetime | None = None


@dataclass
class _Session:
    record: SessionRecord
    token_hash: bytes
    verified: bool = False


@dataclass
class FakeAuthStore:
    audit: FakeAuditLog
    users: dict[str, _User] = field(default_factory=dict)
    sessions: list[_Session] = field(default_factory=list)
    touched: list[str] = field(default_factory=list)
    down: bool = False
    required_roles: set[str] = field(default_factory=set)
    factors: dict[int, MfaAccount] = field(default_factory=dict)
    steps: dict[int, int] = field(default_factory=dict)
    recovery: dict[int, set[bytes]] = field(default_factory=dict)
    flows: dict[bytes, AuthFlow] = field(default_factory=dict)
    identities: dict[tuple[str, str], int] = field(default_factory=dict)

    def _check(self) -> None:
        if self.down:
            raise AuthUnavailable("Auth store down")

    def add_user(self, username: str, *roles: str, password: str = PASSWORD, disabled: bool = False) -> int:
        user_id = len(self.users) + 1
        self.users[username] = _User(
            LoginUser(user_id, username, "h:" + password, disabled), username.title(), f"{username}@example.com",
            roles or ("analyst",),
        )  # fmt: skip
        return user_id

    def _by_id(self, user_id: int) -> _User:
        return next(u for u in self.users.values() if u.login.user_id == user_id)

    def find_login_user(self, username: str) -> LoginUser | None:
        self._check()
        u = self.users.get(username)
        return u.login if u else None

    def create_session(self, user_id, token_hash, device, ip, now, audit, *, prior_hash=None) -> SessionRecord:
        self._check()
        account = self.mfa_account(user_id)
        if account is None or account.secret is not None:
            raise AuthStateChanged
        return self._new_session(user_id, token_hash, device, ip, now, audit, prior_hash=prior_hash)

    def _new_session(self, user_id, token_hash, device, ip, now, audit, *, verified=False, prior_hash=None):
        if self.audit.down:  # one transaction: the session rolls back with the audit row
            raise AuditUnavailable("Audit store down")
        rec = SessionRecord(str(uuid.uuid4()), user_id, device, ip, now, now, None)
        if prior_hash is not None:
            for session in self.sessions:
                if session.token_hash == prior_hash and session.record.revoked_at is None:
                    session.record = replace(session.record, revoked_at=now)
        self.sessions.append(_Session(rec, token_hash, verified))
        self._by_id(user_id).last_login_at = now
        self.audit.append_unchecked(replace(audit, session_id=rec.session_id))
        return rec

    def principal_for_token(self, token_hash: bytes):
        self._check()
        s = next((x for x in self.sessions if x.token_hash == token_hash), None)
        if s is None:
            return None
        u = self._by_id(s.record.user_id)
        perms = frozenset().union(*(ROLE_PERMISSIONS[r] for r in u.roles))
        factor = self.factors.get(u.login.user_id)
        p = Principal(
            user_id=u.login.user_id, username=u.login.username, display_name=u.display_name, email=u.email,
            roles=frozenset(u.roles), permissions=perms, session_id=s.record.session_id,
            created_at=u.created_at, last_login_at=u.last_login_at,
            mfa_enrollment_required=not s.verified and (
                bool(self.required_roles.intersection(u.roles)) or bool(factor and factor.secret)
            ),
        )  # fmt: skip
        return p, s.record, u.login.disabled

    def touch_session(self, session_id: str, now: datetime) -> None:
        self._check()
        self.touched.append(session_id)
        for s in self.sessions:
            if s.record.session_id == session_id and s.record.revoked_at is None:
                s.record = replace(s.record, last_active_at=now)

    def list_sessions(self, user_id: int) -> list[SessionRecord]:
        self._check()
        live = [s.record for s in self.sessions if s.record.user_id == user_id and s.record.revoked_at is None]
        return sorted(live, key=lambda r: r.last_active_at, reverse=True)

    def revoke_session(self, user_id, session_id, now, audit) -> bool:
        self._check()
        if self.audit.down:
            raise AuditUnavailable("Audit store down")
        for s in self.sessions:
            r = s.record
            if r.session_id == session_id and r.user_id == user_id and r.revoked_at is None:
                s.record = replace(r, revoked_at=now)
                self.audit.append_unchecked(audit)
                return True
        return False

    def all_permissions(self) -> list[PermissionInfo]:
        self._check()
        return list(PERMISSIONS)

    def known_roles(self) -> set[str]:
        self._check()
        return set(ROLE_PERMISSIONS)

    def create_user(self, user: NewUser, audit: NewAuditEvent) -> int:
        self._check()
        if user.username in self.users:
            raise InvalidNewUser("Username already exists")
        user_id = len(self.users) + 1
        self.users[user.username] = _User(
            LoginUser(user_id, user.username, user.password_hash, False), user.display_name, user.email, user.roles
        )
        self.audit.append_unchecked(replace(audit, target=audit.target or user.username))
        return user_id

    def mfa_account(self, user_id: int) -> MfaAccount | None:
        self._check()
        user = self._by_id(user_id)
        if user.login.disabled:
            return None
        account = self.factors.get(user_id, MfaAccount(False, None, None, None))
        return replace(account, required=bool(self.required_roles.intersection(user.roles)))

    def start_mfa_setup(self, user_id, secret, until, audit):
        account = self.mfa_account(user_id)
        if account is None or account.secret:
            return False
        self.audit.append(audit)
        self.factors[user_id] = replace(account, pending_secret=secret, pending_until=until)
        return True

    def confirm_mfa_setup(self, user_id, secret, step, recovery, token_hash, audit):
        account = self.mfa_account(user_id)
        if not account or account.secret or account.pending_secret != secret or account.pending_until <= audit.occurred_at:
            return False
        self.audit.append(audit)
        self.factors[user_id] = MfaAccount(account.required, secret, None, None)
        self.steps[user_id] = step
        self.recovery[user_id] = set(recovery)
        for session in self.sessions:
            if session.record.user_id == user_id and session.record.revoked_at is None:
                if session.record.session_id == audit.session_id:
                    session.verified = True
                    session.token_hash = token_hash
                else:
                    session.record = replace(session.record, revoked_at=audit.occurred_at)
        return True

    def set_mfa_policy(self, role, required, audit):
        if role not in self.known_roles():
            return False
        self.audit.append(audit)
        if required:
            self.required_roles.add(role)
        else:
            self.required_roles.discard(role)
        return True

    def save_flow(self, token_hash, flow, audit):
        self.audit.append(audit)
        self.flows[token_hash] = flow

    def get_mfa_flow(self, token_hash, now):
        flow = self.flows.get(token_hash)
        return flow if flow and flow.kind == "mfa" and flow.expires_at > now else None

    def take_oidc_flow(self, token_hash, browser_hash, now):
        flow = self.flows.get(token_hash)
        if not flow or flow.kind != "oidc" or flow.browser_hash != browser_hash or flow.expires_at <= now:
            return None
        return self.flows.pop(token_hash)

    def complete_mfa(self, flow_hash, expected_secret, proof, token_hash, device, events):
        verification, login = events
        flow = self.get_mfa_flow(flow_hash, login.occurred_at)
        if flow is None:
            return False
        account = self.mfa_account(flow.user_id)
        if account is None or account.secret != expected_secret:
            return False
        if proof.step is not None and proof.step <= self.steps[flow.user_id]:
            return False
        if proof.step is None and proof.recovery_hash not in self.recovery[flow.user_id]:
            return False
        session = self._new_session(flow.user_id, token_hash, device, login.ip, login.occurred_at, login,
                                    verified=True, prior_hash=flow.prior_hash)
        if proof.step is None:
            self.recovery[flow.user_id].remove(proof.recovery_hash)
        else:
            self.steps[flow.user_id] = proof.step
        self.flows.pop(flow_hash)
        self.audit.append(replace(verification, session_id=session.session_id))
        return True

    def oidc_user(self, issuer, subject, verified_email, audit):
        linked = self.identities.get((issuer, subject))
        if linked is not None:
            return self._by_id(linked).login
        matches = [user for user in self.users.values() if verified_email and user.email == verified_email]
        if len(matches) != 1:
            return None
        user = matches[0].login
        if user.disabled or any(key[0] == issuer and uid == user.user_id for key, uid in self.identities.items()):
            return None
        self.audit.append(replace(audit, actor_user_id=user.user_id, actor_username=user.username))
        self.identities[issuer, subject] = user.user_id
        return user


class Clock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def advance(self, **kw) -> None:
        self.now += timedelta(**kw)


@dataclass
class AuthApi:
    client: object
    store: FakeAuthStore
    audit: FakeAuditLog
    hasher: FakeHasher
    clock: Clock

    def login(self, username: str = "alice", password: str = PASSWORD, client=None):
        return (client or self.client).post("/v1/auth/login", json={"username": username, "password": password})
