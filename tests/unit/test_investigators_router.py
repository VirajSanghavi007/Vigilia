from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from tests.auth_fakes import FakeAuditLog

from vigilia.api.main import app
from vigilia.domain.alerts import (
    Alert,
    AlertFilter,
    AlertPatch,
    AlertRepository,
    AlertsUnavailable,
    Finding,
    Status,
    Typology,
)
from vigilia.domain.audit import AuditUnavailable
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE, LEDGER_READ
from vigilia.domain.investigators import InvestigatorRepository, InvestigatorSummary, InvestigatorsWorkload
from vigilia.infra.db import get_alert_repository, get_audit_log, get_investigator_repository

NOW = datetime(2026, 3, 4, 10, 22, tzinfo=UTC)


def make_alert(number: int, score: int) -> Alert:
    return Alert(
        id=f"ALT-{number:06d}",
        finding=Finding(
            "large_cash", "Large cash", Typology.LARGE_CASH, number, score,
            2_000_000, (number,), NOW, "Large cash deposit.",
        ),
        customer_name=f"Corporate {number}",
        customer_type="Corporate",
        status=Status.NEW,
        assignee=None,
    )


@pytest.fixture
def api():
    inv_repo = Mock(spec=InvestigatorRepository)
    alert_repo = Mock(spec=AlertRepository)
    audit = FakeAuditLog()
    app.dependency_overrides.update({
        get_investigator_repository: lambda: inv_repo,
        get_alert_repository: lambda: alert_repo,
        get_audit_log: lambda: audit,
    })
    with TestClient(app) as client:
        yield client, inv_repo, alert_repo
    app.dependency_overrides.pop(get_investigator_repository)
    app.dependency_overrides.pop(get_alert_repository)
    app.dependency_overrides.pop(get_audit_log)


def test_list_investigators_returns_exact_json(api, sign_in):
    client, inv_repo, _ = api
    sign_in(ALERTS_READ)
    inv_repo.workload.return_value = InvestigatorsWorkload(
        items=(
            InvestigatorSummary(7, "amina", "Amina Patel", ("analyst",), 3, 1, 5),
            InvestigatorSummary(8, "ben", "Ben Chen", ("auditor",), 0, 0, 2),
        ),
        unassigned_open_alerts=4,
    )
    response = client.get("/v1/investigators")
    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "user_id": "7",
                "username": "amina",
                "display_name": "Amina Patel",
                "roles": ["analyst"],
                "open_alerts": 3,
                "breached_slas": 1,
                "closed_alerts": 5,
            },
            {
                "user_id": "8",
                "username": "ben",
                "display_name": "Ben Chen",
                "roles": ["auditor"],
                "open_alerts": 0,
                "breached_slas": 0,
                "closed_alerts": 2,
            },
        ],
        "unassigned_open_alerts": 4,
    }


def test_auto_assign_balances_by_open_alerts_and_audits_via_patch(api, sign_in):
    client, inv_repo, alert_repo = api
    principal = sign_in(ALERTS_WRITE)
    inv_repo.workload.return_value = InvestigatorsWorkload(
        items=(
            InvestigatorSummary(7, "amina", "Amina Patel", ("analyst",), 2, 0, 0),
            InvestigatorSummary(8, "ben", "Ben Chen", ("analyst",), 0, 0, 0),
        ),
        unassigned_open_alerts=3,
    )
    a1 = make_alert(1, 95)
    a2 = make_alert(2, 80)
    alert_repo.list_alerts.return_value = ([a1, a2], 3)
    alert_repo.patch.side_effect = [
        replace(a1, assignee="ben"),
        replace(a2, assignee="ben"),
    ]
    response = client.post("/v1/investigators/auto-assign", json={"limit": 2})
    assert response.status_code == 200
    payload = response.json()
    assert payload["assigned_count"] == 2
    assert [(item["id"], item["assignee"]) for item in payload["assigned"]] == [
        ("ALT-000001", "ben"),
        ("ALT-000002", "ben"),
    ]
    alert_repo.list_alerts.assert_called_once_with(
        AlertFilter(statuses=(Status.NEW, Status.IN_REVIEW, Status.ESCALATED), unassigned_only=True), 2, 0,
    )
    assert len(alert_repo.patch.call_args_list) == 2
    for expected_id, call_args in zip(["ALT-000001", "ALT-000002"], alert_repo.patch.call_args_list, strict=True):
        alert_id, patch, audit = call_args.args
        assert alert_id == expected_id
        assert patch == AlertPatch(assignee="ben", set_assignee=True)
        assert audit.action == "alert.update"
        assert audit.target == expected_id
        assert (audit.actor_user_id, audit.actor_username, audit.session_id) == (
            principal.user_id, principal.username, principal.session_id,
        )


def test_auto_assign_no_body_returns_empty_when_no_unassigned(api, sign_in):
    client, inv_repo, alert_repo = api
    sign_in(ALERTS_WRITE)
    inv_repo.workload.return_value = InvestigatorsWorkload(
        items=(InvestigatorSummary(7, "amina", "Amina Patel", ("analyst",), 1, 0, 0),),
        unassigned_open_alerts=0,
    )
    response = client.post("/v1/investigators/auto-assign")
    assert response.status_code == 200
    assert response.json() == {"assigned": [], "assigned_count": 0}
    alert_repo.list_alerts.assert_not_called()
    alert_repo.patch.assert_not_called()


def test_investigators_permissions_and_503(api, sign_in):
    client, inv_repo, alert_repo = api
    assert client.get("/v1/investigators").status_code == 401
    assert client.post("/v1/investigators/auto-assign").status_code == 401
    sign_in(LEDGER_READ)
    assert client.get("/v1/investigators").status_code == 403
    sign_in(ALERTS_READ)
    assert client.post("/v1/investigators/auto-assign").status_code == 403
    sign_in(ALERTS_WRITE)
    assert client.get("/v1/investigators").status_code == 403

    sign_in(ALERTS_READ, ALERTS_WRITE)
    inv_repo.workload.side_effect = AlertsUnavailable("db down")
    assert client.get("/v1/investigators").status_code == 503
    assert client.post("/v1/investigators/auto-assign").status_code == 503

    inv_repo.workload.side_effect = None
    inv_repo.workload.return_value = InvestigatorsWorkload(
        items=(InvestigatorSummary(7, "amina", "Amina Patel", ("analyst",), 0, 0, 0),),
        unassigned_open_alerts=1,
    )
    alert_repo.list_alerts.return_value = ([make_alert(1, 90)], 1)
    alert_repo.patch.side_effect = AuditUnavailable("audit down")
    assert client.post("/v1/investigators/auto-assign").status_code == 503
