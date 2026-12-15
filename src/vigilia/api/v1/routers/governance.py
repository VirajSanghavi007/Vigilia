from datetime import datetime
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from vigilia.api.v1.security import audit_event, get_now, require_permission, unavailable
from vigilia.domain.alerts import Severity, Typology
from vigilia.domain.audit import AuditUnavailable, NewAuditEvent
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE, Principal
from vigilia.domain.governance import (
    DetectionRule,
    DuplicateRule,
    GovernanceStore,
    GovernanceUnavailable,
    InvalidReport,
    ReportPatch,
    ReportStatus,
    RuleDraft,
    RulePatch,
    RuleStatus,
    SarReport,
)
from vigilia.infra.db import get_governance_store

router = APIRouter(prefix="/v1", tags=["rules", "reports"])
read_alerts = Depends(require_permission(ALERTS_READ))
Repo = Annotated[GovernanceStore, Depends(get_governance_store)]
Writer = Annotated[Principal, Depends(require_permission(ALERTS_WRITE))]
Now = Annotated[datetime, Depends(get_now)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(max_length=4000)]
AlertId = Annotated[str, StringConstraints(pattern=r"^ALT-[0-9]{6,19}$")]
T = TypeVar("T")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=100_000)


class RuleCreateIn(Input):
    key: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}$")]
    name: Title
    typology: Typology
    severity: Severity
    description: Description = ""


class RulePatchIn(Input):
    status: RuleStatus | None = None
    description: Description | None = None


class ReportCreateIn(Input):
    title: Title
    alert_ids: list[AlertId] = Field(min_length=1, max_length=100)


class ReportPatchIn(Input):
    status: ReportStatus | None = None
    title: Title | None = None
    narrative: str | None = None


def _found(item: T | None, noun: str) -> T:
    if item is None:
        raise HTTPException(status_code=404, detail=f"{noun} not found")
    return item


def _update(body: Input) -> dict:
    fields = body.model_dump(exclude_unset=True)
    if not fields or any(value is None for value in fields.values()):
        raise HTTPException(status_code=422, detail="Provide one or more non-null fields to update.")
    return fields


def _event(request: Request, now: datetime, principal: Principal, action: str) -> NewAuditEvent:
    return audit_event(request, now, action, "success", principal)


@router.get("/rules", dependencies=[read_alerts])
def list_rules(repo: Repo) -> list[DetectionRule]:
    try:
        return repo.list_rules()
    except GovernanceUnavailable as exc:
        raise unavailable(exc) from exc


@router.get("/rules/{key}", dependencies=[read_alerts])
def get_rule(key: str, repo: Repo) -> DetectionRule:
    try:
        return _found(repo.get_rule(key), "Rule")
    except GovernanceUnavailable as exc:
        raise unavailable(exc) from exc


@router.post("/rules", status_code=201)
def create_rule(body: RuleCreateIn, request: Request, repo: Repo, principal: Writer, now: Now) -> DetectionRule:
    if body.key.lower() == "model":
        raise HTTPException(status_code=422, detail="Choose a rule key other than 'model'.")
    try:
        return repo.create_rule(RuleDraft(**body.model_dump()), _event(request, now, principal, "rule.create"))
    except DuplicateRule as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (GovernanceUnavailable, AuditUnavailable) as exc:
        raise unavailable(exc) from exc


@router.patch("/rules/{key}")
def patch_rule(
    key: str, body: RulePatchIn, request: Request, repo: Repo, principal: Writer, now: Now,
) -> DetectionRule:
    try:
        updated = repo.patch_rule(key, RulePatch(**_update(body)), _event(request, now, principal, "rule.update"))
        return _found(updated, "Rule")
    except (GovernanceUnavailable, AuditUnavailable) as exc:
        raise unavailable(exc) from exc


@router.get("/reports", dependencies=[read_alerts])
def list_reports(repo: Repo) -> list[SarReport]:
    try:
        return repo.list_reports()
    except GovernanceUnavailable as exc:
        raise unavailable(exc) from exc


@router.get("/reports/{id}", dependencies=[read_alerts])
def get_report(id: str, repo: Repo) -> SarReport:
    try:
        return _found(repo.get_report(id), "Report")
    except GovernanceUnavailable as exc:
        raise unavailable(exc) from exc


@router.post("/reports", status_code=201)
def create_report(body: ReportCreateIn, request: Request, repo: Repo, principal: Writer, now: Now) -> SarReport:
    try:
        return repo.create_report(body.title, body.alert_ids, _event(request, now, principal, "report.create"))
    except InvalidReport as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (GovernanceUnavailable, AuditUnavailable) as exc:
        raise unavailable(exc) from exc


@router.patch("/reports/{id}")
def patch_report(id: str, body: ReportPatchIn, request: Request, repo: Repo, principal: Writer, now: Now) -> SarReport:
    try:
        updated = repo.patch_report(id, ReportPatch(**_update(body)), _event(request, now, principal, "report.update"))
        return _found(updated, "Report")
    except (GovernanceUnavailable, AuditUnavailable) as exc:
        raise unavailable(exc) from exc
