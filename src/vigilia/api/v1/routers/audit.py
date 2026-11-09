"""The audit log, read-only, for holders of audit:read.

GET /v1/audit           newest first, keyset-paginated, filterable
GET /v1/audit/verify    walk the whole hash chain from event 1
GET /v1/audit/{id}      one event, checked against its own hash and its
                        predecessor's

Nothing here writes: events come from the auth layer (api/v1/security.py,
routers/auth.py) and the append-only trigger rejects changes in Postgres.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from vigilia.api.v1.schemas.audit import (
    AuditEventDetailOut,
    AuditEventOut,
    AuditPageOut,
    ChainReportOut,
    RowCheckOut,
)
from vigilia.api.v1.security import get_now, require_permission, unavailable
from vigilia.domain.audit import AuditFilter, AuditLog, AuditUnavailable, InvalidAuditQuery, Result, check_row
from vigilia.domain.auth import AUDIT_READ
from vigilia.infra.db import get_audit_log

router = APIRouter(prefix="/v1/audit", tags=["audit"], dependencies=[Depends(require_permission(AUDIT_READ))])


@router.get("")
def list_audit_events(
    action: list[str] = Query(default=[]),  # noqa: B008
    result: Result | None = None,
    actor: str | None = Query(default=None, max_length=63),
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    cursor: str | None = Query(default=None, max_length=40),
    log: AuditLog = Depends(get_audit_log),  # noqa: B008
) -> AuditPageOut:
    flt = AuditFilter(actions=tuple(action), result=result, actor=actor, start=start, end=end)
    try:
        page = log.list_events(flt, limit, cursor)
    except InvalidAuditQuery as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AuditUnavailable as exc:
        raise unavailable(exc) from exc
    return AuditPageOut(items=[AuditEventOut.of(e) for e in page.items], next_cursor=page.next_cursor)


# Declared before /{event_id} so "verify" is not parsed as an ID.
@router.get("/verify")
def verify_audit_chain(
    log: AuditLog = Depends(get_audit_log),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> ChainReportOut:
    try:
        return ChainReportOut.of(log.verify(), now)
    except AuditUnavailable as exc:
        raise unavailable(exc) from exc


@router.get("/{event_id}")
def get_audit_event(event_id: int, log: AuditLog = Depends(get_audit_log)) -> AuditEventDetailOut:  # noqa: B008
    if event_id < 1:
        raise HTTPException(status_code=404, detail="No such audit event")
    try:
        found = log.get_with_previous(event_id)
    except AuditUnavailable as exc:
        raise unavailable(exc) from exc
    if found is None:
        raise HTTPException(status_code=404, detail="No such audit event")
    event, previous = found
    return AuditEventDetailOut(
        event=AuditEventOut.of(event),
        previous_event_id=None if previous is None else str(previous.event_id),
        check=RowCheckOut.of(check_row(event, previous)),
    )
