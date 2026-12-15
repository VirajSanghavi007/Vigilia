from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from heapq import heapify, heappop, heappush
from typing import Protocol

from vigilia.domain.alerts import Alert, Status


@dataclass(frozen=True, slots=True)
class InvestigatorSummary:
    user_id: int
    username: str
    display_name: str
    roles: tuple[str, ...]
    open_alerts: int
    breached_slas: int
    closed_alerts: int


@dataclass(frozen=True, slots=True)
class InvestigatorsWorkload:
    items: tuple[InvestigatorSummary, ...]
    unassigned_open_alerts: int


class InvestigatorRepository(Protocol):
    def workload(self, now: datetime) -> InvestigatorsWorkload: ...


def plan_auto_assign(
    unassigned_open: Sequence[Alert],
    investigators: Sequence[InvestigatorSummary],
    limit: int,
) -> list[tuple[Alert, str]]:
    if limit <= 0 or not investigators:
        return []
    candidates = [
        alert for alert in unassigned_open if alert.status != Status.CLOSED and alert.assignee is None
    ]
    candidates.sort(key=lambda alert: (alert.finding.score, alert.finding.detected_at, alert.id), reverse=True)
    heap = [(item.open_alerts, item.username) for item in investigators]
    heapify(heap)
    assignments: list[tuple[Alert, str]] = []
    for alert in candidates[:limit]:
        open_count, username = heappop(heap)
        assignments.append((alert, username))
        heappush(heap, (open_count + 1, username))
    return assignments
