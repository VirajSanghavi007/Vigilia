from dataclasses import asdict
from datetime import datetime

from pydantic import BaseModel, Field, SkipValidation

from vigilia.api.v1.schemas.ledger import TransactionOut
from vigilia.domain.alerts import Alert, Severity, Status, Typology


class AlertOut(BaseModel):
    id: str
    rule: str
    rule_name: str
    typology: Typology
    severity: Severity
    score: int
    status: Status
    customer_id: int
    customer_name: str
    customer_type: str
    amount_cents: int
    tx_count: int
    transaction_ids: tuple[int, ...]
    detected_at: datetime
    due_at: datetime
    assignee: str | None
    narrative: str

    @classmethod
    def of(cls, alert: Alert, **fields) -> "AlertOut":
        evidence = alert.finding
        return cls(
            **asdict(evidence), id=alert.id, customer_name=alert.customer_name,
            customer_type=alert.customer_type, status=alert.status, assignee=alert.assignee,
            severity=evidence.severity, due_at=evidence.due_at, tx_count=len(evidence.transaction_ids),
            **fields,
        )


class AlertPageOut(BaseModel):
    items: list[AlertOut]
    total: int


class AlertDetailOut(AlertOut):
    transactions: list[TransactionOut]


class AlertSummaryOut(BaseModel):
    total: int
    by_status: dict[str, int]
    by_severity: dict[str, int]
    by_typology: dict[str, int]


class AlertPatchIn(BaseModel):
    status: SkipValidation[str | None] = None
    assignee: str | None = Field(default=None, max_length=63)
    note: str | None = Field(default=None, min_length=1, max_length=4000)
