from pydantic import BaseModel, Field

from vigilia.api.v1.schemas.alerts import AlertOut
from vigilia.domain.investigators import InvestigatorSummary, InvestigatorsWorkload


class InvestigatorOut(BaseModel):
    user_id: str
    username: str
    display_name: str
    roles: list[str]
    open_alerts: int
    breached_slas: int
    closed_alerts: int

    @classmethod
    def of(cls, item: InvestigatorSummary) -> "InvestigatorOut":
        return cls(
            user_id=str(item.user_id),
            username=item.username,
            display_name=item.display_name,
            roles=list(item.roles),
            open_alerts=item.open_alerts,
            breached_slas=item.breached_slas,
            closed_alerts=item.closed_alerts,
        )


class InvestigatorsOut(BaseModel):
    items: list[InvestigatorOut]
    unassigned_open_alerts: int

    @classmethod
    def of(cls, workload: InvestigatorsWorkload) -> "InvestigatorsOut":
        return cls(
            items=[InvestigatorOut.of(item) for item in workload.items],
            unassigned_open_alerts=workload.unassigned_open_alerts,
        )


class AutoAssignIn(BaseModel):
    limit: int = Field(default=10, ge=1, le=500)


class AutoAssignOut(BaseModel):
    assigned: list[AlertOut]
    assigned_count: int
