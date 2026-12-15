from dataclasses import asdict
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from vigilia.api.v1.schemas.alerts import (
    AlertDetailOut,
    AlertOut,
    AlertPageOut,
    AlertPatchIn,
    AlertSummaryOut,
)
from vigilia.api.v1.schemas.ledger import TransactionOut
from vigilia.api.v1.security import audit_event, get_now, require_permission, unavailable
from vigilia.domain.alerts import (
    Alert,
    AlertFilter,
    AlertPatch,
    AlertRepository,
    AlertsUnavailable,
    Severity,
    Status,
    Typology,
)
from vigilia.domain.audit import AuditUnavailable
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE, Principal
from vigilia.infra.db import get_alert_repository

router = APIRouter(prefix="/v1/alerts", tags=["alerts"])
read_alerts = Depends(require_permission(ALERTS_READ))
Repo = Annotated[AlertRepository, Depends(get_alert_repository)]


@router.get("", dependencies=[read_alerts])
def list_alerts(
    repo: Repo,
    status: Annotated[list[Status] | None, Query()] = None,
    severity: Annotated[list[Severity] | None, Query()] = None,
    typology: Annotated[list[Typology] | None, Query()] = None,
    customer_id: Annotated[int | None, Query(ge=-(2**63), le=2**63 - 1)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
) -> AlertPageOut:
    filters = AlertFilter(status or (), severity or (), typology or (), customer_id)
    try:
        items, total = repo.list_alerts(filters, limit, offset)
    except AlertsUnavailable as exc:
        raise unavailable(exc) from exc
    return AlertPageOut(items=[AlertOut.of(item) for item in items], total=total)


@router.get("/summary", dependencies=[read_alerts])
def summary(repo: Repo) -> AlertSummaryOut:
    try:
        return AlertSummaryOut(**asdict(repo.summary()))
    except AlertsUnavailable as exc:
        raise unavailable(exc) from exc


@router.get("/{id}", dependencies=[read_alerts])
def detail(id: str, repo: Repo) -> AlertDetailOut:
    try:
        result = repo.detail(id)
    except AlertsUnavailable as exc:
        raise unavailable(exc) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    item, transactions = result
    return AlertDetailOut.of(item, transactions=[TransactionOut.of(tx) for tx in transactions])


def apply_alert_patch(
    alert_id: str,
    patch: AlertPatch,
    request: Request,
    repo: AlertRepository,
    principal: Principal,
    now: datetime,
) -> Alert | None:
    event = audit_event(request, now, "alert.update", "success", principal, target=alert_id)
    try:
        return repo.patch(alert_id, patch, event)
    except (AlertsUnavailable, AuditUnavailable) as exc:
        raise unavailable(exc) from exc


@router.patch("/{id}")
def patch_alert(
    id: str,
    body: AlertPatchIn,
    request: Request,
    repo: Repo,
    principal: Annotated[Principal, Depends(require_permission(ALERTS_WRITE))],
    now: Annotated[datetime, Depends(get_now)],
) -> AlertOut:
    try:
        status = Status(body.status) if "status" in body.model_fields_set else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid alert status") from exc
    patch = AlertPatch(status, body.assignee, "assignee" in body.model_fields_set, body.note)
    updated = apply_alert_patch(id, patch, request, repo, principal, now)
    if updated is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return AlertOut.of(updated)
