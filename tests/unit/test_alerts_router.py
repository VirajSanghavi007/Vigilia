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
    AlertSummary,
    AlertsUnavailable,
    Finding,
    Severity,
    Status,
    Typology,
)
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE, LEDGER_READ
from vigilia.domain.ledger import TransactionRow
from vigilia.infra.db import get_alert_repository, get_audit_log

NOW = datetime(2026, 3, 4, 10, 22, tzinfo=UTC)
PATH = "/v1/alerts"
ITEM = Alert(
    "ALT-000123", Finding("large_cash", "Large cash transaction", Typology.LARGE_CASH,
                          1, 87, 2_000_000, (122,), NOW, "A large cash deposit."),
    "Corporate 1", "Corporate", Status.NEW, None,
)


@pytest.fixture
def api():
    repository = Mock(spec=AlertRepository)
    audit = FakeAuditLog()
    app.dependency_overrides.update({get_alert_repository: lambda: repository, get_audit_log: lambda: audit})
    with TestClient(app) as client:
        yield client, repository
    app.dependency_overrides.pop(get_alert_repository)
    app.dependency_overrides.pop(get_audit_log)


def test_list_filters_and_exact_json(api, sign_in):
    client, repo = api
    sign_in(ALERTS_READ)
    repo.list_alerts.return_value = ([ITEM], 137)
    response = client.get(
        PATH, params={"status": ["new", "closed"], "severity": ["critical", "low"],
                      "typology": ["Large cash", "Structuring"], "customer_id": 1, "limit": 2, "offset": 3},
    )
    assert response.status_code == 200
    repo.list_alerts.assert_called_once_with(
        AlertFilter([Status.NEW, Status.CLOSED], [Severity.CRITICAL, Severity.LOW],
                    [Typology.LARGE_CASH, Typology.STRUCTURING], 1), 2, 3,
    )
    assert response.json() == {"total": 137, "items": [{
        "id": "ALT-000123", "rule": "large_cash", "rule_name": "Large cash transaction", "typology": "Large cash",
        "severity": "critical", "score": 87, "status": "new", "customer_id": 1, "customer_name": "Corporate 1",
        "customer_type": "Corporate", "amount_cents": 2_000_000, "tx_count": 1, "transaction_ids": [122],
        "detected_at": "2026-03-04T10:22:00Z", "due_at": "2026-03-05T10:22:00Z",
        "assignee": None, "narrative": "A large cash deposit.",
    }]}


def test_summary_precedes_detail_and_detail_uses_ledger_shape(api, sign_in):
    client, repo = api
    sign_in(ALERTS_READ)
    repo.summary.return_value = AlertSummary(1, {"new": 1}, {"critical": 1}, {"Large cash": 1})
    repo.detail.return_value = (ITEM, [TransactionRow(
        tx_id=122, ts=NOW, amount_cents=2_000_000, currency="USD", channel="cash_deposit",
        direction="inbound", customer_id=1, customer_type="corporate", account_id=2,
        counterparty_account_id=3, counterparty_account_type="cash", counterparty_internal=False,
        origin_country="US", destination_country="US",
    )])
    assert client.get(PATH + "/summary").json() == {
        "total": 1, "by_status": {"new": 1}, "by_severity": {"critical": 1}, "by_typology": {"Large cash": 1},
    }
    detail = client.get(PATH + "/" + ITEM.id).json()
    assert detail["transactions"][0]["tx_id"] == "122"
    assert detail["transactions"][0]["cross_border"] is False
    assert detail["transaction_ids"] == [122]
    repo.detail.assert_called_once_with(ITEM.id)


def test_patch_passes_explicit_null_and_audit_actor(api, sign_in):
    client, repo = api
    principal = sign_in(ALERTS_WRITE)
    repo.patch.return_value = ITEM
    assert client.patch(PATH + "/" + ITEM.id, json={
        "status": "in_review", "assignee": None, "note": "Review evidence",
    }).status_code == 200
    id_, patch, audit = repo.patch.call_args.args
    assert id_ == ITEM.id
    assert patch == AlertPatch(Status.IN_REVIEW, None, True, "Review evidence")
    assert audit.target == ITEM.id
    assert audit.action == "alert.update"
    assert (audit.actor_user_id, audit.actor_username, audit.session_id) == (
        principal.user_id, principal.username, principal.session_id,
    )


def test_missing_or_bad_status_and_not_found(api, sign_in):
    client, repo = api
    sign_in(ALERTS_READ, ALERTS_WRITE)
    for status in ("invalid", None, 42, ["new"], {"value": "new"}):
        assert client.patch(PATH + "/" + ITEM.id, json={"status": status}).status_code == 400
    repo.patch.assert_not_called()
    repo.patch.return_value = repo.detail.return_value = None
    assert client.patch(PATH + "/ALT-000008", json={"note": "hi"}).status_code == 404
    assert repo.patch.call_args.args[1] == AlertPatch(note="hi")
    assert client.get(PATH + "/ALT-000008").status_code == 404


def test_read_and_write_permissions_are_independent(api, sign_in):
    client, repo = api
    assert client.get(PATH).status_code == 401
    sign_in(LEDGER_READ, ALERTS_READ)
    assert client.patch(PATH + "/" + ITEM.id, json={}).status_code == 403
    sign_in(ALERTS_WRITE)
    for suffix in ("", "/summary", "/" + ITEM.id):
        assert client.get(PATH + suffix).status_code == 403
    assert repo.mock_calls == []


@pytest.mark.parametrize("method,suffix,operation", [
    ("GET", "", "list_alerts"), ("GET", "/summary", "summary"),
    ("GET", "/ALT-000123", "detail"), ("PATCH", "/ALT-000123", "patch"),
])
def test_db_unavailable_is_503(api, sign_in, method, suffix, operation):
    client, repo = api
    sign_in(ALERTS_READ, ALERTS_WRITE)
    getattr(repo, operation).side_effect = AlertsUnavailable("Test outage")
    assert client.request(method, PATH + suffix, json={}).status_code == 503
