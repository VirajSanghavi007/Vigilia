from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import psycopg2
import pytest
from psycopg2 import sql
from psycopg2.extensions import make_dsn
from psycopg2.extras import execute_values

from vigilia.domain.alerts import AlertFilter, AlertPatch, Severity, Status, Typology
from vigilia.domain.analytics import AlertPanels, AnalyticsScope, Period, TopAlert
from vigilia.domain.audit import NewAuditEvent
from vigilia.infra.db import PostgresLedgerAnalytics, PostgresLedgerReader
from vigilia.infra.db.alerts_repo import PostgresAlertRepository, run_detection
from vigilia.infra.db.audit_repo import PostgresAuditLog
from vigilia.infra.db.config import database_url
from vigilia.infra.db.migrate import downgrade_to, upgrade_to_head
from vigilia.infra.db.pool import WritePool

START = datetime(2026, 3, 1, tzinfo=UTC)


@pytest.fixture
def postgres_available():
    url = database_url()
    try:
        admin = psycopg2.connect(url, connect_timeout=3)
    except psycopg2.OperationalError:
        pytest.skip("Postgres is not reachable")
    name = f"alerts_test_{uuid4().hex}"
    with closing(admin):
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        dsn = make_dsn(url, dbname=name)
        from urllib.parse import urlsplit, urlunsplit

        migration_url = urlunsplit(urlsplit(url)._replace(path="/" + name))
        pool = WritePool(dsn)
        try:
            upgrade_to_head(migration_url)
            yield dsn, migration_url, pool
        finally:
            pool.close()
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def seed(dsn):
    with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
        execute_values(
            cur, "INSERT INTO customers (customer_id, customer_type, business_unit, income_band, onboard_date,"
                 " home_branch, risk_tier) VALUES %s",
            [(i, "individual" if i != 2 else "msb", "retail", "band_1", "2025-01-01", 1, "low")
             for i in range(1, 7)],
        )
        execute_values(
            cur, "INSERT INTO accounts (account_id, customer_id, is_internal, account_type, country) VALUES %s",
            [(i, i, True, "checking", "US") for i in range(1, 7)]
            + [(i, None, False, "external_bank", "US") for i in range(90, 112)],
        )
        data = [
            (90, 1, 300_000, "cash_deposit", "USD"),
            (90, 1, 420_000, "cash_deposit", "USD"),
            (90, 1, 650_000, "cash_deposit", "USD"),
            (90, 2, 3_000_000, "cash_deposit", "USD"),
            (2, 91, 2_400_000, "ach", "USD"),
            (3, 4, 10_000, "ach", "USD"),
            (4, 5, 10_000, "ach", "USD"),
            (5, 3, 10_000, "ach", "USD"),
            (90, 6, 8_000_000, "cash_deposit", "EUR"),
        ]
        data += [(sender, 6, 1000, "ach", "USD") for sender in range(100, 110)]
        data += [(6, receiver, 1000, "ach", "USD") for receiver in range(100, 110)]
        execute_values(cur, "INSERT INTO transactions (tx_id, ts, src_account_id, dst_account_id, amount_cents,"
                            " channel, currency) VALUES %s",
                       [(i, START + timedelta(minutes=i), *row) for i, row in enumerate(data, 1)])


def run(dsn):
    phases = []
    counts = run_detection(dsn, list, phases.append)
    assert phases == ["Cash structuring", "Account flows", "Internal cycles", "Large cash", "Saving alerts"]
    return counts


def test_detector_refresh_filters_evidence_and_audit(postgres_available):
    dsn, _, pool = postgres_available
    seed(dsn)
    repo = PostgresAlertRepository(pool)
    expected = dict.fromkeys(("structuring_cash", "rapid_pass_through", "fan_in",
                              "fan_out", "cycle", "large_cash"), 1)
    assert run(dsn) == expected
    rows, total = repo.list_alerts(AlertFilter(), 50, 0)
    assert total == len(rows) == 6
    assert run(dsn) == expected
    assert repo.list_alerts(AlertFilter(), 50, 0) == (rows, total)
    assert [row.finding.score for row in rows] == sorted((row.finding.score for row in rows), reverse=True)
    assert rows == sorted(rows, key=lambda row: (row.finding.score, row.finding.detected_at, row.id), reverse=True)
    assert [row.finding.rule for row in rows[:2]] == ["rapid_pass_through", "large_cash"]
    assert rows[0].customer_name == "Corporate 2"
    assert rows[0].finding.due_at == rows[0].finding.detected_at + timedelta(hours=24)
    matching, count = repo.list_alerts(
        AlertFilter([Status.NEW], [Severity.CRITICAL, Severity.MEDIUM],
                    [Typology.LARGE_CASH, Typology.RAPID], 2), 1, 1,
    )
    assert count == 2 and matching[0].finding.rule == "large_cash"
    assert repo.list_alerts(AlertFilter(customer_id=2), 50, 50) == ([], 2)
    summary = repo.summary()
    assert summary.total == summary.by_status["new"] == 6
    assert summary.by_typology == dict.fromkeys(Typology, 1)
    large = rows[1]
    assert repo.detail("invalid") is None
    assert repo.detail("ALT-999999") is None
    alert, transactions = repo.detail(large.id)
    assert alert == large
    assert [tx.tx_id for tx in transactions] == [4]

    audit = NewAuditEvent(occurred_at=START, action="alert.update", result="success", target=alert.id)
    patched = repo.patch(alert.id, AlertPatch(Status.IN_REVIEW, "analyst", True, "check cash"), audit)
    assert patched.status == Status.IN_REVIEW and patched.assignee == "analyst"
    assert run(dsn) == expected
    assert repo.detail(alert.id)[0] == patched

    with pytest.raises(psycopg2.Error):
        repo.patch(alert.id, AlertPatch(Status.CLOSED), NewAuditEvent(
            occurred_at=START, action="alert.update", result="success", session_id="invalid",
        ))
    assert repo.detail(alert.id)[0] == patched
    event, _ = PostgresAuditLog(pool).get_with_previous(1)
    assert event.details == {
        "status_from": "new", "status_to": "in_review",
        "assignee_from": None, "assignee_to": "analyst", "note": "check cash",
    }
    assert repo.patch(alert.id, AlertPatch(set_assignee=True), audit).assignee is None
    assert repo.patch(alert.id, AlertPatch(), audit).status == Status.IN_REVIEW
    assert PostgresAuditLog(pool).get_with_previous(3) is None
    assert run_detection(dsn, lambda _: [], lambda _: None) == {}
    assert repo.summary().total == 1
    assert repo.detail(alert.id) is not None


def test_ledger_reset_and_migration_permissions(postgres_available):
    dsn, migration_url, pool = postgres_available
    seed(dsn)
    run(dsn)
    with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
        cur.execute("SELECT role, permission FROM role_permissions WHERE permission LIKE 'alerts:%'")
        assert set(cur.fetchall()) == {(role, permission) for role in ("analyst", "auditor")
                                      for permission in ("alerts:read", "alerts:write")}
        cur.execute("TRUNCATE tx_daily_rollup, customer_activity, transactions, accounts, customers, ledger_loads")
    assert PostgresAlertRepository(pool).summary().total == 0
    downgrade_to("0003", migration_url)
    with closing(psycopg2.connect(dsn)) as conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('alerts'), to_regclass('alert_transactions')")
        assert cur.fetchone() == (None, None)
        cur.execute("SELECT count(*) FROM permissions WHERE permission LIKE 'alerts:%'")
        assert cur.fetchone()[0] == 0


def test_alert_panels_query(postgres_available):
    url, _, _ = postgres_available
    period = Period(date(2026, 1, 1), date(2026, 2, 1))
    with closing(psycopg2.connect(url)) as conn, conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO customers (customer_id, customer_type, business_unit, income_band,
                                   onboard_date, home_branch, risk_tier)
            VALUES (1, 'individual', 'retail', 'band_2', '2025-01-01', 1, 'low'),
                   (2, 'corporate', 'commercial', 'band_2', '2025-01-01', 1, 'high');
            INSERT INTO accounts (account_id, customer_id, is_internal, account_type, country)
            VALUES (1, 1, true, 'checking', 'US'), (2, 1, true, 'savings', 'US'),
                   (3, 2, true, 'checking', 'GB');
            INSERT INTO alerts (fingerprint, rule, rule_name, typology, severity, score, status,
                                customer_id, amount_cents, detected_at, due_at, narrative)
            SELECT n, 'rule', 'Rule', typology, severity, score, status, customer_id, score * 100,
                   detected_at::timestamptz, '2026-02-01 00:00Z'::timestamptz + due::interval, 'Evidence'
            FROM (VALUES
                ('1', 'Fan-in', 'high', 89, 'escalated', 1, '2026-01-01 00:00Z', '-1 hour'),
                ('2', 'Structuring', 'critical', 100, 'closed', 1, '2026-01-03 00:00Z', '-1 hour'),
                ('3', 'Fan-in', 'high', 90, 'new', 2, '2026-01-03 00:00Z', '1 hour'),
                ('4', 'Fan-in', 'medium', 60, 'in_review', 1, '2026-01-04 00:00Z', '-1 hour'),
                ('5', 'Structuring', 'low', 40, 'in_review', 1, '2026-01-05 00:00Z', '1 hour'),
                ('6', 'Fan-in', 'high', 90, 'new', 2, '2026-01-03 00:00Z', '1 hour'),
                ('7', 'Fan-in', 'high', 90, 'new', 2, '2026-01-02 00:00Z', '1 hour'),
                ('8', 'Fan-in', 'critical', 100, 'escalated', 1, '2026-02-01 00:00Z', '-1 hour'),
                ('9', 'Fan-in', 'critical', 100, 'escalated', 1, '2025-12-31 23:59Z', '-1 hour')
            ) seed(n, typology, severity, score, status, customer_id, detected_at, due);
            INSERT INTO alert_transactions (alert_id, tx_id, position)
            VALUES (1, 10, 0), (1, 11, 1), (2, 12, 0), (3, 11, 0),
                   (4, 10, 0), (5, 13, 0), (8, 99, 0), (9, 98, 0)
        """)
    reader = PostgresLedgerReader(url)
    try:
        repo = PostgresLedgerAnalytics(reader)
        result = repo.alert_panels(AnalyticsScope(period))
        assert result == AlertPanels(
            4, 4, 1, 2, {"high": 4, "critical": 1, "medium": 1, "low": 1}, {"Fan-in": 5, "Structuring": 2},
            [
                TopAlert("ALT-000006", "Corporate 2", "Fan-in", "high", 90, 9000),
                TopAlert("ALT-000003", "Corporate 2", "Fan-in", "high", 90, 9000),
                TopAlert("ALT-000007", "Corporate 2", "Fan-in", "high", 90, 9000),
                TopAlert("ALT-000001", "Individual 1", "Fan-in", "high", 89, 8900),
                TopAlert("ALT-000004", "Individual 1", "Fan-in", "medium", 60, 6000),
            ],
        )
        assert repo.alert_panels(AnalyticsScope(period, "individual", "US")) == repo.alert_panels(AnalyticsScope(period, "individual"))
        assert repo.alert_panels(AnalyticsScope(period, country="US")).flagged_transactions == 4
        assert repo.alert_panels(AnalyticsScope(period, country="GB")).high_risk_alerts == 3
        assert repo.alert_panels(AnalyticsScope(period, "corporate", "US")) == AlertPanels(0, 0, 0, 0, {}, {}, [])
    finally:
        reader.close()
