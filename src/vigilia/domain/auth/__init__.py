"""Authentication and authorization rules, independent of storage and HTTP.

Sessions are server-side: the browser holds a random token, the store keeps
only its SHA-256 (hash_token), and every request looks the session up again,
so revoking a session or disabling a user takes effect on the next request.

infra/db implements AuthStore against Postgres; infra/passwords implements
PasswordHasher with argon2id.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal, Protocol

from .factors import AuthFlow, MfaAccount, MfaProof

if TYPE_CHECKING:
    from vigilia.domain.audit import NewAuditEvent

LEDGER_READ = "ledger:read"
AUDIT_READ = "audit:read"
ALERTS_READ = "alerts:read"
ALERTS_WRITE = "alerts:write"
GRAPH_READ = "graph:read"
INGEST_WRITE = "ingest:write"

# A session ends after 15 minutes without a request, and after 12 hours
# however active it is (one working day; then sign in again).
IDLE_TIMEOUT = timedelta(minutes=15)
ABSOLUTE_TIMEOUT = timedelta(hours=12)
# last_active_at is written at most once a minute per session, not on every
# request; the idle clock is therefore accurate to within this much.
TOUCH_INTERVAL = timedelta(minutes=1)

MIN_PASSWORD_LENGTH = 12
# argon2 cost grows with input; a cap stops a login body being a DoS.
MAX_PASSWORD_LENGTH = 1024
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,62}$")
MAX_USER_AGENT = 512

SessionState = Literal["active", "revoked", "idle_expired", "absolute_expired"]


class AuthUnavailable(Exception):
    """The auth store cannot be reached."""


class InvalidNewUser(ValueError):
    """A user the CLI was asked to create breaks a rule."""


class AuthStateChanged(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    """Who is making this request, and what they may do."""

    user_id: int
    username: str
    display_name: str
    email: str | None
    roles: frozenset[str]
    permissions: frozenset[str]
    session_id: str
    created_at: datetime
    last_login_at: datetime | None
    mfa_enrollment_required: bool = False

    def can(self, permission: str) -> bool:
        return permission in self.permissions


@dataclass(frozen=True)
class SessionRecord:
    session_id: str
    user_id: int
    device: str
    ip: str | None
    started_at: datetime
    last_active_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True)
class LoginUser:
    """What login needs to know about an account before checking the password."""

    user_id: int
    username: str
    password_hash: str
    disabled: bool


@dataclass(frozen=True)
class PermissionInfo:
    permission: str
    description: str


@dataclass(frozen=True)
class NewUser:
    username: str
    display_name: str
    email: str | None
    roles: tuple[str, ...]
    password_hash: str = field(repr=False)


# ---------- tokens ----------


def new_token() -> str:
    """256 random bits, URL-safe: the cookie value."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


# ---------- session lifetime ----------


def session_state(s: SessionRecord, now: datetime) -> SessionState:
    if s.revoked_at is not None:
        return "revoked"
    if now - s.started_at >= ABSOLUTE_TIMEOUT:
        return "absolute_expired"
    if now - s.last_active_at >= IDLE_TIMEOUT:
        return "idle_expired"
    return "active"


def needs_touch(s: SessionRecord, now: datetime) -> bool:
    return now - s.last_active_at >= TOUCH_INTERVAL


# ---------- request metadata ----------

_BROWSERS = (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
_SYSTEMS = (
    ("Windows", "Windows"),
    ("iPhone", "iOS"),
    ("iPad", "iPadOS"),
    ("Android", "Android"),
    ("Mac OS X", "macOS"),
    ("CrOS", "ChromeOS"),
    ("Linux", "Linux"),
)


def describe_device(user_agent: str | None) -> str:
    """'Chrome on Windows' from a User-Agent header, for the sessions list.

    Order matters: Edge and Opera also say Chrome, Chrome also says Safari,
    Android also says Linux, iOS also says Mac OS X.
    """
    ua = user_agent or ""
    browser = next((name for token, name in _BROWSERS if token in ua), None)
    system = next((name for token, name in _SYSTEMS if token in ua), None)
    if browser and system:
        return f"{browser} on {system}"
    return browser or system or "Unknown device"


def clip_user_agent(user_agent: str | None) -> str | None:
    return user_agent[:MAX_USER_AGENT] if user_agent else None


# ---------- new users ----------


def validate_new_user(username: str, display_name: str, password: str, roles: tuple[str, ...], known_roles: set[str]) -> None:
    """Rules for scripts/create_user.py. Raises InvalidNewUser with the reason."""
    if not USERNAME_RE.match(username):
        raise InvalidNewUser("Username must be 2-63 characters: lowercase letters, digits, '.', '_' or '-', starting with a letter or digit")
    if not display_name.strip() or len(display_name) > 120:
        raise InvalidNewUser("Display name must be 1-120 characters")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidNewUser(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise InvalidNewUser(f"Password must be at most {MAX_PASSWORD_LENGTH} characters")
    if username in password.lower():
        raise InvalidNewUser("Password must not contain the username")
    if not roles:
        raise InvalidNewUser("Give the user at least one role")
    unknown = sorted(set(roles) - known_roles)
    if unknown:
        raise InvalidNewUser(f"Unknown role(s): {', '.join(unknown)}. Known: {', '.join(sorted(known_roles))}")


# ---------- ports ----------


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...

    def verify(self, password_hash: str, password: str) -> bool:
        """False for a wrong password; never raises for one."""
        ...

    def dummy_verify(self, password: str) -> None:
        """Spend the same time as verify() for a user that does not exist,
        so response time does not reveal which usernames are real."""
        ...


class AuthStore(Protocol):
    """State changes take the audit event to write, and commit both in one
    transaction: a session never exists without the audit row saying so."""

    def find_login_user(self, username: str) -> LoginUser | None: ...

    def create_session(
        self, user_id: int, token_hash: bytes, device: str, ip: str | None, now: datetime, audit: NewAuditEvent,
        *, prior_hash: bytes | None = None,
    ) -> SessionRecord: ...

    def mfa_account(self, user_id: int) -> MfaAccount | None: ...

    def start_mfa_setup(self, user_id: int, secret: bytes, until: datetime, audit: NewAuditEvent) -> bool: ...

    def confirm_mfa_setup(
        self, user_id: int, secret: bytes, step: int, recovery: list[bytes], token_hash: bytes, audit: NewAuditEvent
    ) -> bool: ...

    def set_mfa_policy(self, role: str, required: bool, audit: NewAuditEvent) -> bool: ...

    def save_flow(self, token_hash: bytes, flow: AuthFlow, audit: NewAuditEvent) -> None: ...

    def get_mfa_flow(self, token_hash: bytes, now: datetime) -> AuthFlow | None: ...

    def take_oidc_flow(self, token_hash: bytes, browser_hash: bytes, now: datetime) -> AuthFlow | None: ...

    def complete_mfa(
        self, flow_hash: bytes, expected_secret: bytes, proof: MfaProof, token_hash: bytes,
        device: str, events: tuple[NewAuditEvent, NewAuditEvent],
    ) -> bool: ...

    def oidc_user(self, issuer: str, subject: str, verified_email: str | None, audit: NewAuditEvent) -> LoginUser | None: ...

    def principal_for_token(self, token_hash: bytes) -> tuple[Principal, SessionRecord, bool] | None:
        """The session's principal, the session, and whether the user is disabled."""
        ...

    def touch_session(self, session_id: str, now: datetime) -> None: ...

    def list_sessions(self, user_id: int) -> list[SessionRecord]:
        """Sessions not revoked; the caller drops expired ones."""
        ...

    def revoke_session(self, user_id: int, session_id: str, now: datetime, audit: NewAuditEvent) -> bool:
        """False when the session is not this user's, or already revoked."""
        ...

    def all_permissions(self) -> list[PermissionInfo]: ...

    def known_roles(self) -> set[str]: ...

    def create_user(self, user: NewUser, audit: NewAuditEvent) -> int: ...


# Login lockout: after MAX_FAILED_LOGINS failures for one username inside
# FAILURE_WINDOW, further attempts are refused until LOCKOUT has passed since
# the last failure. Counted per username, not per IP, so a slow distributed
# guess at one account is stopped too; the cost is that someone can lock a
# known username out for 15 minutes, which is the usual trade-off.
MAX_FAILED_LOGINS = 5
FAILURE_WINDOW = timedelta(minutes=15)
LOCKOUT = timedelta(minutes=15)


def locked_until(failures: list[datetime], now: datetime) -> datetime | None:
    recent = sorted(t for t in failures if now - t < FAILURE_WINDOW)
    if len(recent) < MAX_FAILED_LOGINS:
        return None
    until = recent[-1] + LOCKOUT
    return until if until > now else None


class LoginAttempts(Protocol):
    def failures(self, username: str, now: datetime) -> list[datetime]: ...

    def record_failure(self, username: str, now: datetime) -> None: ...

    def clear(self, username: str) -> None: ...
