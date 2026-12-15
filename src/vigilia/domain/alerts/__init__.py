from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from vigilia.domain.audit import NewAuditEvent
from vigilia.domain.ledger import TransactionRow


class Status(StrEnum):
    NEW = "new"
    IN_REVIEW = "in_review"
    ESCALATED = "escalated"
    CLOSED = "closed"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


SLA = {
    Severity.CRITICAL: timedelta(hours=24),
    Severity.HIGH: timedelta(hours=72),
    Severity.MEDIUM: timedelta(days=7),
    Severity.LOW: timedelta(days=14),
}


def severity_for(score: int) -> Severity:
    if score >= 85:
        return Severity.CRITICAL
    if score >= 70:
        return Severity.HIGH
    if score >= 50:
        return Severity.MEDIUM
    return Severity.LOW


def threshold_score(ratio: float) -> int:
    return max(0, min(100, int(50 + 25 * (ratio - 1))))


class Typology(StrEnum):
    STRUCTURING = "Structuring"
    RAPID = "Rapid pass-through"
    FAN_IN = "Fan-in"
    FAN_OUT = "Fan-out"
    CYCLE = "Cycle"
    LARGE_CASH = "Large cash"


@dataclass(frozen=True, slots=True)
class Transaction:
    tx_id: int
    ts: datetime
    src_account_id: int
    dst_account_id: int
    amount_cents: int
    channel: str
    src_customer_id: int | None = None
    dst_customer_id: int | None = None


@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    rule_name: str
    typology: Typology
    customer_id: int
    score: int
    amount_cents: int
    transaction_ids: tuple[int, ...]
    detected_at: datetime
    narrative: str

    @property
    def severity(self) -> Severity:
        return severity_for(self.score)

    @property
    def due_at(self) -> datetime:
        return self.detected_at.astimezone(UTC) + SLA[self.severity]

    @property
    def rank(self) -> tuple[int, datetime, int, tuple[int, ...]]:
        return self.score, self.detected_at, self.customer_id, self.transaction_ids


@dataclass(frozen=True, slots=True)
class Alert:
    id: str
    finding: Finding
    customer_name: str
    customer_type: str
    status: Status
    assignee: str | None


@dataclass(frozen=True, slots=True)
class AlertFilter:
    statuses: Sequence[Status] = ()
    severities: Sequence[Severity] = ()
    typologies: Sequence[Typology] = ()
    customer_id: int | None = None
    unassigned_only: bool = False


@dataclass(frozen=True, slots=True)
class AlertPatch:
    status: Status | None = None
    assignee: str | None = None
    set_assignee: bool = False
    note: str | None = None


@dataclass(frozen=True, slots=True)
class AlertSummary:
    total: int
    by_status: dict[str, int]
    by_severity: dict[str, int]
    by_typology: dict[str, int]


class AlertsUnavailable(RuntimeError):
    pass


class AlertRepository(Protocol):
    def list_alerts(self, filters: AlertFilter, limit: int, offset: int) -> tuple[list[Alert], int]: ...

    def summary(self) -> AlertSummary: ...

    def detail(self, alert_id: str) -> tuple[Alert, list[TransactionRow]] | None: ...

    def patch(self, alert_id: str, patch: AlertPatch, audit: NewAuditEvent) -> Alert | None: ...
