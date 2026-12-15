from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg2
import pytest
from psycopg2 import sql

from vigilia.domain.alerts import Severity, Typology
from vigilia.domain.alerts.rules import RULE_NAMES
from vigilia.domain.audit import NewAuditEvent
from vigilia.domain.governance import (
    DuplicateRule,
    InvalidReport,
    ReportPatch,
    ReportStatus,
    RuleDraft,
    RulePatch,
    RuleStatus,
)
from vigilia.infra.db import pool as pool_module
from vigilia.infra.db.audit_repo import PostgresAuditLog
from vigilia.infra.db.config import database_url
from vigilia.infra.db.governance_repo import PostgresGovernanceStore
from vigilia.infra.db.migrate import downgrade_to, upgrade_to_head
from vigilia.infra.db.pool import WritePool

NOW = datetime(2026, 2, 1, tzinfo=UTC)
EVENT = NewAuditEvent(NOW, "rule.create", "success", actor_username="alice")
A, B, C = "ALT-000001", "ALT-000002", "ALT-000003"


@pytest.fixture
def postgres_available(monkeypatch):
    url = database_url()
    try:
        admin = psycopg2.connect(url, connect_timeout=3)
    except psycopg2.OperationalError:
        pytest.skip("Postgres is not reachable")
    schema = "governance_test_" + uuid4().hex
    with closing(admin):
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query))
        query["options"] = f"-c search_path={schema}"
        isolated_url = urlunsplit(parts._replace(query=urlencode(query)))
        monkeypatch.setattr(pool_module, "_SESSION_OPTIONS", f"-c statement_timeout=5000 -c timezone=UTC -c search_path={schema}")
        pool = WritePool(isolated_url)
        try:
            upgrade_to_head(isolated_url)
            yield pool, isolated_url
        finally:
            pool.close()
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_rule_counts_workflow_and_downgrade(postgres_available):
    pool, url = postgres_available
    repo = PostgresGovernanceStore(pool)
    rules = repo.list_rules()
    assert {row.key: (row.name, row.typology) for row in rules} == RULE_NAMES
    assert all(row.status == "active" and row.severity == "medium" and row.open_alert_count == 0 for row in rules)
    with pool.transaction(RuntimeError) as cur:
        cur.execute("""
            INSERT INTO alerts (fingerprint, rule, rule_name, typology, severity, score, status,
                                customer_id, amount_cents, detected_at, due_at, narrative)
            SELECT n, rule, rule, 'Fan-in', 'medium', 60, status, 1, 100, now(), now(), n
            FROM (VALUES ('a', 'fan_in', 'new'), ('b', 'fan_in', 'closed'),
                         ('c', 'fan_in', 'in_review'), ('d', 'fan_out', 'escalated')) seed(n, rule, status)
        """)
    assert (repo.get_rule("fan_in").alert_count, repo.get_rule("fan_in").open_alert_count) == (3, 2)
    assert (repo.get_rule("fan_out").alert_count, repo.get_rule("fan_out").open_alert_count) == (1, 1)
    assert repo.get_rule("cycle").alert_count == 0
    draft = RuleDraft("custom", "Custom", Typology.FAN_IN, Severity.HIGH, "Initial")
    rule = repo.create_rule(draft, EVENT)
    assert (rule.status, rule.created_by, rule.created_at, rule.alert_count) == ("testing", "alice", NOW, 0)
    with pytest.raises(DuplicateRule):
        repo.create_rule(draft, EVENT)
    edit = replace(EVENT, action="rule.update", occurred_at=NOW + timedelta(seconds=1))
    rule = repo.patch_rule(rule.key, RulePatch(RuleStatus.DISABLED, ""), edit)
    assert repo.get_rule("custom") == rule
    assert (rule.status, rule.description, rule.updated_at) == ("disabled", "", edit.occurred_at)
    assert repo.patch_rule("missing", RulePatch(RuleStatus.ACTIVE), edit) is None
    log = PostgresAuditLog(pool)
    created, _ = log.get_with_previous(1)
    updated, previous = log.get_with_previous(2)
    assert (created.action, created.target, updated.action, updated.target, previous.event_id) == (
        "rule.create", "custom", "rule.update", "custom", 1,
    )
    assert updated.details == {"status_from": "testing", "status_to": "disabled", "description_changed": True}
    assert log.get_with_previous(3) is None
    downgrade_to("0005", url)
    with pool.transaction(RuntimeError) as cur:
        cur.execute("SELECT to_regclass('sar_reports'), to_regclass('detection_rules'), to_regclass('alerts_rule_status_idx')")
        assert cur.fetchone() == (None, None, None)


def test_sar_evidence_concurrency_and_atomic_audit(postgres_available):
    pool, _ = postgres_available
    repo = PostgresGovernanceStore(pool)
    with pool.transaction(RuntimeError) as cur:
        cur.execute("""
            INSERT INTO alerts (fingerprint, rule, rule_name, typology, severity, score,
                                customer_id, amount_cents, detected_at, due_at, narrative)
            SELECT n, 'fan_in', 'Fan-in', 'Fan-in', 'medium', 60, customer, 100, now(), now(), narrative
            FROM (VALUES ('a', 7, 'First'), ('b', 7, 'Second'), ('c', 8, 'Separate')) seed(n, customer, narrative)
        """)
    event = replace(EVENT, action="report.create")
    for ids in [[], [A, "ALT-000009"], [A, C]]:
        with pytest.raises(InvalidReport):
            repo.create_report("Invalid", ids, event)
    report = repo.create_report("SAR", [B, A, B], event)
    assert (report.id, report.alert_ids, report.customer_id, report.narrative, report.created_by, report.filed_at) == (
        "SAR-2026-0001", (B, A), 7, f"{B}: Second\n\n{A}: First", "alice", None,
    )
    edit = replace(event, action="report.update", occurred_at=NOW + timedelta(minutes=2))
    with pytest.raises(psycopg2.Error):
        repo.patch_report(report.id, ReportPatch(status=ReportStatus.FILED), replace(edit, session_id="invalid"))
    assert repo.get_report(report.id) == report
    filed = repo.patch_report(report.id, ReportPatch(ReportStatus.FILED, "Filed", "Edited"), edit)
    assert filed.filed_at == edit.occurred_at
    assert repo.patch_report("SAR-2026-0000", ReportPatch(status=ReportStatus.FILED), edit) is None
    log = PostgresAuditLog(pool)
    audit, previous = log.get_with_previous(2)
    assert (audit.action, audit.target, previous.details) == (
        "report.update", report.id, {"alert_count": 2, "status": "draft"},
    )
    assert audit.details == {"status_from": "draft", "status_to": "filed", "title_changed": True, "narrative_changed": True}
    assert log.get_with_previous(3) is None
    with ThreadPoolExecutor(max_workers=2) as threads:
        first = threads.submit(repo.create_report, "One", [A], event)
        second = threads.submit(repo.create_report, "Two", [A], event)
        assert {first.result().id, second.result().id} == {"SAR-2026-0002", "SAR-2026-0003"}
    assert {row.id for row in repo.list_reports()} == {"SAR-2026-0001", "SAR-2026-0002", "SAR-2026-0003"}
