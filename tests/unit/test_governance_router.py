from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from tests.auth_fakes import FakeAuditLog

from vigilia.api.main import app
from vigilia.domain.alerts import Severity, Typology
from vigilia.domain.audit import AuditUnavailable
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE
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
from vigilia.infra.db import get_audit_log, get_governance_store

NOW = datetime(2026, 1, 1, tzinfo=UTC)
RULE = DetectionRule("fan_in", "Fan-in", Typology.FAN_IN, Severity.MEDIUM, "Inbound", RuleStatus.TESTING, "alice", NOW, NOW, 8, 4)
REPORT = SarReport("SAR-2026-0001", "Review", ReportStatus.DRAFT, ("ALT-000001",), 4, "Evidence", "alice", NOW)
RULE_INPUT = {"key": RULE.key, "name": RULE.name, "typology": RULE.typology, "severity": RULE.severity}
REPORT_INPUT = {"title": REPORT.title, "alert_ids": list(REPORT.alert_ids)}


@pytest.fixture
def api():
    store = Mock(spec=GovernanceStore)
    audit = FakeAuditLog()
    app.dependency_overrides.update({get_governance_store: lambda: store, get_audit_log: lambda: audit})
    try:
        with TestClient(app) as client:
            yield client, store
    finally:
        app.dependency_overrides.pop(get_governance_store, None)
        app.dependency_overrides.pop(get_audit_log, None)


@pytest.mark.parametrize("path, record, listing, detail, missing", [
    ("/v1/rules", RULE, "list_rules", "get_rule", "unknown"),
    ("/v1/reports", REPORT, "list_reports", "get_report", "SAR-2026-0000"),
])
def test_list_detail_and_independent_permissions(api, sign_in, path, record, listing, detail, missing):
    client, store = api
    id_ = RULE.key if record is RULE else REPORT.id
    assert client.get(path).status_code == 401
    sign_in(ALERTS_WRITE)
    assert client.get(path).status_code == 403
    assert client.get(f"{path}/{id_}").status_code == 403
    sign_in(ALERTS_READ)
    assert client.post(path, json=RULE_INPUT if record is RULE else REPORT_INPUT).status_code == 403
    assert client.patch(f"{path}/{id_}", json={"status": record.status}).status_code == 403
    assert not store.mock_calls
    getattr(store, listing).return_value = [record]
    getattr(store, detail).return_value = record
    row = client.get(path).json()[0]
    assert row["status"] == record.status and row["created_by"] == "alice"
    assert client.get(f"{path}/{id_}").json() == row
    getattr(store, detail).return_value = None
    assert client.get(f"{path}/{missing}").status_code == 404
    getattr(store, listing).side_effect = GovernanceUnavailable("Database offline")
    assert client.get(path).status_code == 503


@pytest.mark.parametrize("kind, path, payload, record, args, patch_input, patch", [
    ("rule", "/v1/rules", RULE_INPUT, RULE, (RuleDraft(**RULE_INPUT, description=""),),
     {"status": "disabled", "description": ""}, RulePatch(RuleStatus.DISABLED, "")),
    ("report", "/v1/reports", REPORT_INPUT, REPORT, ("Review", ["ALT-000001"]),
     {"status": "filed", "title": "Edited", "narrative": ""}, ReportPatch(ReportStatus.FILED, "Edited", "")),
])
def test_write_payload_and_audit(api, sign_in, kind, path, payload, record, args, patch_input, patch):
    client, store = api
    principal = sign_in(ALERTS_WRITE)
    create = getattr(store, "create_" + kind)
    change = getattr(store, "patch_" + kind)
    create.return_value = change.return_value = record
    id_ = RULE.key if record is RULE else REPORT.id
    assert client.post(path, json=payload).status_code == 201
    assert client.patch(f"{path}/{id_}", json=patch_input).status_code == 200
    assert create.call_args.args[:-1] == args
    assert change.call_args.args[:-1] == (id_, patch)
    for action, event in [("create", create.call_args.args[-1]), ("update", change.call_args.args[-1])]:
        assert (event.action, event.result) == (f"{kind}.{action}", "success")
        assert (event.actor_user_id, event.actor_username, event.session_id) == (
            principal.user_id, principal.username, principal.session_id,
        )
    for bad_patch in ({}, {"status": None}, {"status": "unsupported"}, {"created_by": "other"}):
        assert client.patch(f"{path}/{id_}", json=bad_patch).status_code == 422
    assert change.call_count == 1
    change.return_value = None
    assert client.patch(f"{path}/{id_}", json=patch_input).status_code == 404
    change.side_effect = AuditUnavailable("Audit offline")
    assert client.patch(f"{path}/{id_}", json=patch_input).status_code == 503


def test_create_validation_conflict_and_invalid_evidence(api, sign_in):
    client, store = api
    sign_in(ALERTS_WRITE)
    for key in ["model", "MODEL", "with space", ""]:
        assert client.post("/v1/rules", json={**RULE_INPUT, "key": key}).status_code == 422
    for ids in [[], ["broken"], ["ALT-000001"] * 101]:
        assert client.post("/v1/reports", json={**REPORT_INPUT, "alert_ids": ids}).status_code == 422
    assert not store.mock_calls
    store.create_rule.side_effect = DuplicateRule("Duplicate")
    assert client.post("/v1/rules", json=RULE_INPUT).status_code == 409
    store.create_report.side_effect = InvalidReport("Missing evidence")
    response = client.post("/v1/reports", json=REPORT_INPUT)
    assert response.status_code == 422 and response.json()["detail"] == "Missing evidence"
