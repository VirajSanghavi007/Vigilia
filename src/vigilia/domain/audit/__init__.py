"""The audit trail: what is recorded, and how its hash chain is built and checked.

Every row stores the previous row's hash and its own:

    row_hash = SHA-256(canonical_bytes(row fields, prev_hash))

with prev_hash of event 1 = 32 zero bytes. Event IDs run 1, 2, 3, ... with no
gaps. Editing any stored field breaks that row's hash; deleting a row leaves
a gap and a broken link. What a chain cannot show on its own is the newest
rows being removed from the end: that needs the head hash kept somewhere
else (signed exports, not built yet).

canonical_bytes is the contract: change it and every stored hash stops
verifying, so it carries a version number.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Protocol

Result = Literal["success", "failure", "denied"]
RESULTS: tuple[Result, ...] = ("success", "failure", "denied")

# What the auth layer records. Names are dotted: area.verb.
LOGIN = "auth.login"
LOGIN_FAILED = "auth.login_failed"
LOGOUT = "auth.logout"
SESSION_REVOKED = "auth.session_revoked"
ACCESS_DENIED = "auth.access_denied"
USER_CREATED = "user.created"
MFA_SETUP = "auth.mfa_setup"
MFA_CONFIRM = "auth.mfa_confirm"
MFA_CHALLENGE = "auth.mfa_challenge"
MFA_VERIFY = "auth.mfa_verify"
MFA_POLICY_CHANGED = "auth.mfa_policy"
OIDC_START = "auth.oidc_start"
OIDC_CALLBACK = "auth.oidc_callback"
OIDC_LINK = "auth.oidc_link"
ACTIONS = (
    LOGIN, LOGIN_FAILED, LOGOUT, SESSION_REVOKED, ACCESS_DENIED, USER_CREATED,
    MFA_SETUP, MFA_CONFIRM, MFA_CHALLENGE, MFA_VERIFY, MFA_POLICY_CHANGED, OIDC_START, OIDC_CALLBACK, OIDC_LINK,
)

GENESIS_HASH = bytes(32)
HASH_VERSION = 1
MAX_PAGE_SIZE = 200

DetailValue = str | int | bool | None


class AuditUnavailable(Exception):
    """The audit store cannot be reached, or an append failed."""


class InvalidAuditQuery(ValueError):
    """A filter, page size or cursor the caller sent makes no sense."""


@dataclass(frozen=True)
class NewAuditEvent:
    """An event before the store gives it an ID and a place in the chain."""

    occurred_at: datetime
    action: str
    result: Result
    actor_user_id: int | None = None
    actor_username: str | None = None
    target: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    session_id: str | None = None
    details: dict[str, DetailValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.occurred_at.tzinfo is None:
            raise ValueError("occurred_at must be timezone-aware")
        if self.result not in RESULTS:
            raise ValueError(f"result must be one of {RESULTS}")
        # jsonb must hand back exactly what was hashed: no floats (repr can
        # differ), no nesting, string keys only.
        for k, v in self.details.items():
            if not isinstance(k, str) or not (v is None or isinstance(v, str | int)):
                raise ValueError(f"audit detail {k!r} must be a str, int, bool or None")


@dataclass(frozen=True)
class AuditEvent(NewAuditEvent):
    event_id: int = 0
    prev_hash: bytes = GENESIS_HASH
    row_hash: bytes = GENESIS_HASH


@dataclass(frozen=True)
class AuditFilter:
    actions: tuple[str, ...] = ()
    result: Result | None = None
    actor: str | None = None
    start: datetime | None = None
    end: datetime | None = None


@dataclass(frozen=True)
class AuditPage:
    items: list[AuditEvent]
    next_cursor: str | None


@dataclass(frozen=True)
class RowCheck:
    """One event checked against its own hash and its predecessor's."""

    row_hash_valid: bool
    linked_to_previous: bool

    @property
    def ok(self) -> bool:
        return self.row_hash_valid and self.linked_to_previous


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    checked: int
    head_event_id: int | None
    head_hash: bytes | None
    first_bad_event_id: int | None = None
    reason: str | None = None


# ---------- hashing ----------


def _ts(dt: datetime) -> str:
    # Fixed width, always UTC, always microseconds: Postgres hands back the
    # same instant in whatever form, so the string is rebuilt, never stored.
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_bytes(event_id: int, e: NewAuditEvent, prev_hash: bytes) -> bytes:
    body = {
        "v": HASH_VERSION,
        "event_id": event_id,
        "occurred_at": _ts(e.occurred_at),
        "actor_user_id": e.actor_user_id,
        "actor_username": e.actor_username,
        "action": e.action,
        "result": e.result,
        "target": e.target,
        "ip": e.ip,
        "user_agent": e.user_agent,
        "session_id": e.session_id,
        "details": e.details,
        "prev_hash": prev_hash.hex(),
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def compute_hash(event_id: int, e: NewAuditEvent, prev_hash: bytes) -> bytes:
    return hashlib.sha256(canonical_bytes(event_id, e, prev_hash)).digest()


def seal(event_id: int, e: NewAuditEvent, prev_hash: bytes) -> AuditEvent:
    """The stored form of e as event number event_id after prev_hash."""
    return AuditEvent(
        occurred_at=e.occurred_at, action=e.action, result=e.result, actor_user_id=e.actor_user_id,
        actor_username=e.actor_username, target=e.target, ip=e.ip, user_agent=e.user_agent,
        session_id=e.session_id, details=dict(e.details),
        event_id=event_id, prev_hash=prev_hash, row_hash=compute_hash(event_id, e, prev_hash),
    )  # fmt: skip


def check_row(e: AuditEvent, previous: AuditEvent | None) -> RowCheck:
    """previous is event e.event_id - 1, or None when e is event 1 or the
    predecessor is missing (then only event 1 can link, to the genesis hash)."""
    valid = compute_hash(e.event_id, e, e.prev_hash) == e.row_hash
    if previous is None:
        linked = e.event_id == 1 and e.prev_hash == GENESIS_HASH
    else:
        linked = previous.event_id == e.event_id - 1 and previous.row_hash == e.prev_hash
    return RowCheck(row_hash_valid=valid, linked_to_previous=linked)


def verify_chain(events: Iterable[AuditEvent]) -> ChainReport:
    """Walk the whole log in event_id order from event 1. Stops at the first
    problem and names it."""
    expected_id, prev_hash, checked = 1, GENESIS_HASH, 0
    last: AuditEvent | None = None
    for e in events:
        if e.event_id != expected_id:
            what = "missing" if e.event_id > expected_id else "out of order or duplicated"
            return ChainReport(False, checked, _id(last), _hash(last), expected_id, f"Event {expected_id} is {what}")
        if e.prev_hash != prev_hash:
            return ChainReport(False, checked, _id(last), _hash(last), e.event_id, "Does not link to the previous event's hash")
        if compute_hash(e.event_id, e, e.prev_hash) != e.row_hash:
            return ChainReport(False, checked, _id(last), _hash(last), e.event_id, "Stored hash does not match the event's contents")
        checked += 1
        expected_id, prev_hash, last = e.event_id + 1, e.row_hash, e
    return ChainReport(True, checked, _id(last), _hash(last))


def _id(e: AuditEvent | None) -> int | None:
    return e.event_id if e else None


def _hash(e: AuditEvent | None) -> bytes | None:
    return e.row_hash if e else None


# ---------- paging ----------


def encode_cursor(event_id: int) -> str:
    return base64.urlsafe_b64encode(str(int(event_id)).encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> int:
    try:
        return int(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode())
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise InvalidAuditQuery("Malformed page cursor") from exc


def validate_query(flt: AuditFilter, limit: int) -> None:
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise InvalidAuditQuery(f"limit must be between 1 and {MAX_PAGE_SIZE}")
    if flt.start and flt.end and flt.start >= flt.end:
        raise InvalidAuditQuery("start must be before end")
    for t in (flt.start, flt.end):
        if t is not None and t.tzinfo is None:
            raise InvalidAuditQuery("start and end need a timezone")


# ---------- port ----------


class AuditLog(Protocol):
    def append(self, event: NewAuditEvent) -> AuditEvent: ...

    def list_events(self, flt: AuditFilter, limit: int, cursor: str | None = None) -> AuditPage:
        """Newest first."""
        ...

    def get_with_previous(self, event_id: int) -> tuple[AuditEvent, AuditEvent | None] | None: ...

    def verify(self) -> ChainReport: ...
