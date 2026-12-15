from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from vigilia.api.v1.routers.alerts import apply_alert_patch
from vigilia.api.v1.schemas.alerts import AlertOut
from vigilia.api.v1.schemas.investigators import AutoAssignIn, AutoAssignOut, InvestigatorsOut
from vigilia.api.v1.security import get_now, require_permission, unavailable
from vigilia.domain.alerts import AlertFilter, AlertPatch, AlertRepository, AlertsUnavailable, Status
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE, Principal
from vigilia.domain.investigators import InvestigatorRepository, plan_auto_assign
from vigilia.infra.db import get_alert_repository, get_investigator_repository

router = APIRouter(prefix="/v1/investigators", tags=["investigators"])
InvRepo = Annotated[InvestigatorRepository, Depends(get_investigator_repository)]
AlertRepo = Annotated[AlertRepository, Depends(get_alert_repository)]


@router.get("", dependencies=[Depends(require_permission(ALERTS_READ))])
def list_investigators(
    repo: InvRepo,
    now: Annotated[datetime, Depends(get_now)],
) -> InvestigatorsOut:
    try:
        workload = repo.workload(now)
    except AlertsUnavailable as exc:
        raise unavailable(exc) from exc
    return InvestigatorsOut.of(workload)


@router.post("/auto-assign")
def auto_assign(
    request: Request,
    inv_repo: InvRepo,
    alert_repo: AlertRepo,
    principal: Annotated[Principal, Depends(require_permission(ALERTS_WRITE))],
    now: Annotated[datetime, Depends(get_now)],
    body: AutoAssignIn | None = None,
) -> AutoAssignOut:
    limit = body.limit if body is not None else AutoAssignIn().limit
    try:
        workload = inv_repo.workload(now)
        if not workload.items or workload.unassigned_open_alerts == 0:
            return AutoAssignOut(assigned=[], assigned_count=0)
        candidates, _ = alert_repo.list_alerts(
            AlertFilter(statuses=(Status.NEW, Status.IN_REVIEW, Status.ESCALATED), unassigned_only=True),
            limit,
            0,
        )
    except AlertsUnavailable as exc:
        raise unavailable(exc) from exc
    plan = plan_auto_assign(candidates, workload.items, limit)
    assigned: list[AlertOut] = []
    for alert, username in plan:
        updated = apply_alert_patch(
            alert.id,
            AlertPatch(assignee=username, set_assignee=True),
            request,
            alert_repo,
            principal,
            now,
        )
        if updated is not None:
            assigned.append(AlertOut.of(updated))
    return AutoAssignOut(assigned=assigned, assigned_count=len(assigned))
