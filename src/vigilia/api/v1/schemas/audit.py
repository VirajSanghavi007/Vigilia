"""Response schemas for the audit log. Hashes are lowercase hex; event and
user IDs are strings (int64, like the ledger's)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from vigilia.domain.audit import AuditEvent, ChainReport, RowCheck


class AuditEventOut(BaseModel):
    event_id: str
    occurred_at: datetime
    actor_user_id: str | None
    actor_username: str | None
    action: str
    result: str
    target: str | None
    ip: str | None
    user_agent: str | None
    session_id: str | None
    details: dict[str, str | int | bool | None]
    prev_hash: str
    row_hash: str

    @classmethod
    def of(cls, e: AuditEvent) -> AuditEventOut:
        return cls(
            event_id=str(e.event_id), occurred_at=e.occurred_at,
            actor_user_id=None if e.actor_user_id is None else str(e.actor_user_id),
            actor_username=e.actor_username, action=e.action, result=e.result, target=e.target, ip=e.ip,
            user_agent=e.user_agent, session_id=e.session_id, details=dict(e.details),
            prev_hash=e.prev_hash.hex(), row_hash=e.row_hash.hex(),
        )  # fmt: skip


class AuditPageOut(BaseModel):
    items: list[AuditEventOut]
    next_cursor: str | None


class RowCheckOut(BaseModel):
    row_hash_valid: bool
    linked_to_previous: bool
    ok: bool

    @classmethod
    def of(cls, c: RowCheck) -> RowCheckOut:
        return cls(row_hash_valid=c.row_hash_valid, linked_to_previous=c.linked_to_previous, ok=c.ok)


class AuditEventDetailOut(BaseModel):
    event: AuditEventOut
    previous_event_id: str | None
    check: RowCheckOut


class ChainReportOut(BaseModel):
    ok: bool
    checked: int
    head_event_id: str | None
    head_hash: str | None
    first_bad_event_id: str | None
    reason: str | None
    verified_at: datetime

    @classmethod
    def of(cls, r: ChainReport, verified_at: datetime) -> ChainReportOut:
        return cls(
            ok=r.ok, checked=r.checked,
            head_event_id=None if r.head_event_id is None else str(r.head_event_id),
            head_hash=None if r.head_hash is None else r.head_hash.hex(),
            first_bad_event_id=None if r.first_bad_event_id is None else str(r.first_bad_event_id),
            reason=r.reason, verified_at=verified_at,
        )  # fmt: skip
