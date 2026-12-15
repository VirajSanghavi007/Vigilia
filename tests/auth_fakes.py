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
    AuthUnavailable,
    InvalidNewUser,
    LoginUser,
    NewUser,
    PermissionInfo,
    Principal,
    SessionRecord,
)

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
PASSWORD = "correct horse battery"  # noqa: S105 (test fixture)

ROLE_PERMISSIONS = {
    "analyst": {LEDGER_READ, GRAPH_READ},
    "auditor": {LEDGER_READ, AUDIT_READ, GRAPH_READ},
    "admin": {INGEST_WRITE},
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


@dataclass
class FakeAuthStore:
    audit: FakeAuditLog
    users: dict[str, _User] = field(default_factory=dict)
    sessions: list[_Session] = field(default_factory=list)
    touched: list[str] = field(default_factory=list)
    down: bool = False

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

    def create_session(self, user_id, token_hash, device, ip, now, audit) -> SessionRecord:
        self._check()
        if self.audit.down:  # one transaction: the session rolls back with the audit row
            raise AuditUnavailable("Audit store down")
        rec = SessionRecord(str(uuid.uuid4()), user_id, device, ip, now, now, None)
        self.sessions.append(_Session(rec, token_hash))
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
        p = Principal(
            user_id=u.login.user_id, username=u.login.username, display_name=u.display_name, email=u.email,
            roles=frozenset(u.roles), permissions=perms, session_id=s.record.session_id,
            created_at=u.created_at, last_login_at=u.last_login_at,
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
