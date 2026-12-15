from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock

import pytest
from psycopg2.sql import Composable

from vigilia.domain.alerts import AlertFilter, AlertPatch, Severity, Status, Typology
from vigilia.domain.audit import NewAuditEvent
from vigilia.infra.db import alerts_repo

NOW = datetime(2026, 3, 1, tzinfo=UTC)
ROW = (
    123, "large_cash", "Large cash transaction", "Large cash", 2, 87,
    2_000_000, NOW, "A large cash deposit.", "new", None, "msb", [99],
)


@pytest.fixture
def repository():
    pool = MagicMock()
    return alerts_repo.PostgresAlertRepository(pool), pool.transaction.return_value.__enter__.return_value


@pytest.mark.parametrize(("value", "expected"), [
    ("ALT-000123", 123), ("ALT-1000000", 1_000_000), ("ALT-000000", None),
    ("ALT-0000123", None), ("ALT-00023", None), ("ALT-000１２３", None),
    ("ALT-9223372036854775808", None), ("MAL-000123", None),
])
def test_alert_number(value, expected):
    assert alerts_repo.alert_number(value) == expected


def test_list_queries_and_converts_rows(repository):
    repo, cur = repository
    cur.fetchone.return_value = (7,)
    cur.fetchall.return_value = [ROW]
    filters = AlertFilter((Status.NEW,), (Severity.CRITICAL,), (Typology.LARGE_CASH,), 2)
    [alert], total = repo.list_alerts(filters, 1, 3)
    where = " WHERE a.status = ANY(%s) AND a.severity = ANY(%s) AND a.typology = ANY(%s) AND a.customer_id = %s"
    params = [["new"], ["critical"], ["Large cash"], 2]
    count_query, count_params = cur.execute.call_args_list[-2].args
    assert count_query.as_string(None) == "SELECT count(*) FROM alerts a" + where
    assert count_params == params
    query, actual_params = cur.execute.call_args.args
    assert query.as_string(None).endswith(
        where + " ORDER BY a.score DESC, a.detected_at DESC, a.id DESC LIMIT %s OFFSET %s"
    )
    assert actual_params == [*params, 1, 3]
    assert total == 7
    assert alert.id == "ALT-000123"
    assert alert.customer_name == "Corporate 2"
    assert alert.finding.transaction_ids == (99,)


def test_summary_aggregates_categories(repository):
    repo, cur = repository
    cur.fetchall.return_value = [("new", "high", "Cycle", 2), ("closed", "high", "Large cash", 3)]
    summary = repo.summary()
    assert summary.total == 5
    assert summary.by_status == {"new": 2, "closed": 3, "in_review": 0, "escalated": 0}
    assert summary.by_severity == {"critical": 0, "high": 5, "medium": 0, "low": 0}
    assert summary.by_typology["Cycle"] == 2
    assert summary.by_typology["Large cash"] == 3


def test_detail_returns_ordered_evidence(repository, monkeypatch):
    repo, cur = repository
    cur.fetchone.return_value = ROW
    cur.fetchall.return_value = [("raw",)]
    convert = Mock(return_value="transaction")
    monkeypatch.setattr(alerts_repo, "row_to_transaction", convert)
    alert, transactions = repo.detail("ALT-000123")
    assert alert.finding.transaction_ids == (99,)
    assert transactions == ["transaction"]
    assert "ORDER BY at.position" in cur.execute.call_args.args[0]
    convert.assert_called_once_with(("raw",), focus_customer=2)


def test_patch_writes_workflow_and_audit_in_one_cursor(repository, monkeypatch):
    repo, cur = repository
    cur.fetchone.return_value = ROW
    append = Mock()
    monkeypatch.setattr(alerts_repo, "append_in", append)
    audit = NewAuditEvent(NOW, "alert.update", "success")
    alert = repo.patch("ALT-000123", AlertPatch(Status.IN_REVIEW, "analyst", True, "check cash"), audit)
    cur.execute.assert_called_with("UPDATE alerts SET status = %s, assignee = %s WHERE id = %s",
                                   ("in_review", "analyst", 123))
    assert alert.status == Status.IN_REVIEW
    assert alert.assignee == "analyst"
    assert append.call_args.args[0] is cur
    assert append.call_args.args[1].details == {
        "status_from": "new", "status_to": "in_review",
        "assignee_from": None, "assignee_to": "analyst", "note": "check cash",
    }


def test_patch_note_only_audits_without_updating_alert(repository, monkeypatch):
    repo, cur = repository
    cur.fetchone.return_value = ROW
    append = Mock()
    monkeypatch.setattr(alerts_repo, "append_in", append)
    audit = NewAuditEvent(NOW, "alert.update", "success")
    assert repo.patch("ALT-000123", AlertPatch(note="check cash"), audit).status == Status.NEW
    queries = [args[0] for args, _ in cur.execute.call_args_list]
    assert all(
        "UPDATE alerts" not in (query.as_string(None) if isinstance(query, Composable) else query)
        for query in queries
    )
    assert append.call_args.args[1].details == {"note": "check cash"}
    append.reset_mock()
    assert repo.patch("ALT-000123", AlertPatch(), audit).status == Status.NEW
    append.assert_not_called()


def test_refresh_deduplicates_findings_and_saves_evidence(monkeypatch):
    cur = Mock()
    finding = alerts_repo.alert_row(ROW).finding
    fingerprint = alerts_repo.fingerprint(finding)
    execute = Mock(side_effect=[[(123, fingerprint)], None])
    monkeypatch.setattr(alerts_repo, "execute_values", execute)
    assert alerts_repo.save_findings(cur, [finding, finding]) == {"large_cash": 1}
    assert cur.execute.call_args.args[1] == ([fingerprint],)
    assert "status = 'new'" in cur.execute.call_args.args[0]
    assert "WHERE alerts.status = 'new'" in execute.call_args_list[0].args[1]
    assert execute.call_args_list[0].args[2][0][0] == fingerprint
    assert execute.call_args_list[1].args[2] == [(123, 99, 0)]
