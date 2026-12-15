from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

from vigilia.domain.alerts import Severity, Typology
from vigilia.domain.audit import NewAuditEvent


class RuleStatus(StrEnum):
    ACTIVE = "active"
    TESTING = "testing"
    DISABLED = "disabled"


class ReportStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    FILED = "filed"


@dataclass(frozen=True, slots=True)
class RuleDraft:
    key: str
    name: str
    typology: Typology
    severity: Severity
    description: str


@dataclass(frozen=True, slots=True)
class DetectionRule(RuleDraft):
    status: RuleStatus
    created_by: str
    created_at: datetime
    updated_at: datetime
    alert_count: int = 0
    open_alert_count: int = 0


@dataclass(frozen=True, slots=True)
class SarReport:
    id: str
    title: str
    status: ReportStatus
    alert_ids: tuple[str, ...]
    customer_id: int
    narrative: str
    created_by: str
    created_at: datetime
    filed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RulePatch:
    status: RuleStatus | None = None
    description: str | None = None


@dataclass(frozen=True, slots=True)
class ReportPatch:
    status: ReportStatus | None = None
    title: str | None = None
    narrative: str | None = None


class InvalidReport(ValueError):
    pass


class DuplicateRule(ValueError):
    pass


class GovernanceUnavailable(RuntimeError):
    pass


def draft_evidence(
    alert_ids: Sequence[str], evidence: Mapping[str, tuple[int, str]],
) -> tuple[tuple[str, ...], int, str]:
    ids = tuple(dict.fromkeys(alert_ids))
    if not ids or any(id_ not in evidence for id_ in ids):
        raise InvalidReport("Provide one or more existing alert IDs.")
    customers = {evidence[id_][0] for id_ in ids}
    if len(customers) != 1:
        raise InvalidReport("All alerts on a SAR must belong to the same customer.")
    return ids, customers.pop(), "\n\n".join(f"{id_}: {evidence[id_][1]}" for id_ in ids)


def report_id(now: datetime, sequence: int) -> str:
    return f"SAR-{now.astimezone(UTC).year:04d}-{sequence:04d}"


def update_report(report: SarReport, patch: ReportPatch, now: datetime) -> SarReport:
    status = patch.status if patch.status is not None else report.status
    return replace(
        report, status=status,
        title=patch.title if patch.title is not None else report.title,
        narrative=patch.narrative if patch.narrative is not None else report.narrative,
        filed_at=(report.filed_at or now) if status == ReportStatus.FILED else None,
    )


class GovernanceStore(Protocol):
    def list_rules(self) -> list[DetectionRule]: ...
    def get_rule(self, key: str) -> DetectionRule | None: ...
    def create_rule(self, draft: RuleDraft, event: NewAuditEvent) -> DetectionRule: ...
    def patch_rule(self, key: str, patch: RulePatch, event: NewAuditEvent) -> DetectionRule | None: ...
    def list_reports(self) -> list[SarReport]: ...
    def get_report(self, id_: str) -> SarReport | None: ...
    def create_report(self, title: str, alert_ids: Sequence[str], event: NewAuditEvent) -> SarReport: ...
    def patch_report(self, id_: str, patch: ReportPatch, event: NewAuditEvent) -> SarReport | None: ...
