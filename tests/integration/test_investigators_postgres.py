from contextlib import closing
from datetime import UTC, datetime
from uuid import uuid4

import psycopg2
import pytest
from fastapi.testclient import TestClient
from psycopg2 import sql
from psycopg2.extensions import make_dsn

from vigilia.api.main import app
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE
from vigilia.infra.db import (
    PostgresAlertRepository,
    PostgresAuditLog,
    PostgresInvestigatorRepository,
    get_alert_repository,
    get_audit_log,
    get_investigator_repository,
)
from vigilia.infra.db.config import database_url
from vigilia.infra.db.migrate import upgrade_to_head
from vigilia.infra.db.pool import WritePool

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def postgres_available():
    url = database_url()
    try:
        admin = psycopg2.connect(url, connect_timeout=3)
    except psycopg2.OperationalError:
        pytest.skip("Postgres is not reachable")
    name = f"investigators_test_{uuid4().hex}"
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
            yield dsn, pool
        finally:
            pool.close()
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def seed(dsn: str) -> None:
    with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO tx_daily_rollup (day, channel, direction, cross_border, tx_count, volume_cents, first_ts, last_ts)
            VALUES ('2026-01-01', 'ach', 'outbound', false, 1, 10000, '2026-01-01T10:00:00Z', '2026-01-01T10:00:00Z');
            INSERT INTO customers (customer_id, customer_type, business_unit, income_band, onboard_date, home_branch, risk_tier)
            VALUES (1, 'individual', 'retail', 'band_1', '2025-01-01', 1, 'low');
            INSERT INTO users (username, display_name, email, password_hash, disabled)
            VALUES ('amina', 'Amina Patel', 'amina@example.com', 'h', false),
                   ('ben', 'Ben Chen', 'ben@example.com', 'h', false),
                   ('carol', 'Carol Admin', 'carol@example.com', 'h', false),
                   ('dave', 'Dave Disabled', 'dave@example.com', 'h', true),
                   ('eve', 'Eve Zero', 'eve@example.com', 'h', false);
            INSERT INTO user_roles (user_id, role)
            SELECT user_id, CASE username
                WHEN 'ben' THEN 'auditor'
                WHEN 'carol' THEN 'admin'
                ELSE 'analyst'
            END FROM users;
            INSERT INTO alerts (fingerprint, rule, rule_name, typology, severity, score, status,
                                customer_id, amount_cents, detected_at, due_at, assignee, narrative)
            VALUES
                ('f1', 'large_cash', 'Large cash', 'Large cash', 'critical', 95, 'new', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-01T23:00:00Z', 'amina', 'n1'),
                ('f2', 'large_cash', 'Large cash', 'Large cash', 'critical', 90, 'in_review', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-02T00:00:00Z', 'amina', 'n2'),
                ('f3', 'large_cash', 'Large cash', 'Large cash', 'high', 85, 'closed', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-01T10:00:00Z', 'amina', 'n3'),
                ('f4', 'large_cash', 'Large cash', 'Large cash', 'high', 80, 'escalated', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-01T12:00:00Z', 'ben', 'n4'),
                ('f5', 'large_cash', 'Large cash', 'Large cash', 'critical', 99, 'new', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-03T00:00:00Z', NULL, 'n5'),
                ('f6', 'large_cash', 'Large cash', 'Large cash', 'critical', 88, 'escalated', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-01T05:00:00Z', NULL, 'n6'),
                ('f7', 'large_cash', 'Large cash', 'Large cash', 'high', 70, 'new', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-03T00:00:00Z', NULL, 'n7'),
                ('f8', 'large_cash', 'Large cash', 'Large cash', 'medium', 60, 'closed', 1, 100000, '2026-01-01T08:00:00Z', '2026-01-01T05:00:00Z', NULL, 'n8');
        """)


def test_investigators_workload_and_auto_assign_postgres(postgres_available, sign_in):
    dsn, pool = postgres_available
    seed(dsn)
    sign_in(ALERTS_READ, ALERTS_WRITE)
    inv_repo = PostgresInvestigatorRepository(pool)
    alert_repo = PostgresAlertRepository(pool)
    audit_log = PostgresAuditLog(pool)
    app.dependency_overrides.update({
        get_investigator_repository: lambda: inv_repo,
        get_alert_repository: lambda: alert_repo,
        get_audit_log: lambda: audit_log,
    })
    try:
        with TestClient(app) as client:
            res = client.get("/v1/investigators")
            assert res.status_code == 200
            data = res.json()
            assert data["unassigned_open_alerts"] == 3
            assert [(x["username"], x["open_alerts"], x["breached_slas"], x["closed_alerts"]) for x in data["items"]] == [
                ("amina", 2, 1, 1),
                ("ben", 1, 1, 0),
                ("eve", 0, 0, 0),
            ]

            assigned = client.post("/v1/investigators/auto-assign", json={"limit": 2})
            assert assigned.status_code == 200
            body = assigned.json()
            assert body["assigned_count"] == 2
            assert [(x["score"], x["assignee"]) for x in body["assigned"]] == [(99, "eve"), (88, "ben")]

            after = client.get("/v1/investigators").json()
            assert after["unassigned_open_alerts"] == 1
            assert [(x["username"], x["open_alerts"], x["breached_slas"]) for x in after["items"]] == [
                ("amina", 2, 1),
                ("ben", 2, 2),
                ("eve", 1, 0),
            ]
    finally:
        app.dependency_overrides.pop(get_investigator_repository, None)
        app.dependency_overrides.pop(get_alert_repository, None)
        app.dependency_overrides.pop(get_audit_log, None)

    report = audit_log.verify()
    assert report.ok and report.checked == 2
    ev1, _ = audit_log.get_with_previous(1)
    ev2, _ = audit_log.get_with_previous(2)
    assert ev1.action == "alert.update" and ev1.details == {"assignee_from": None, "assignee_to": "eve"}
    assert ev2.action == "alert.update" and ev2.details == {"assignee_from": None, "assignee_to": "ben"}


def test_investigators_sla_cutoff_without_rollup(postgres_available):
    dsn, pool = postgres_available
    seed(dsn)
    with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
        cur.execute("DELETE FROM tx_daily_rollup")
    workload = PostgresInvestigatorRepository(pool).workload(NOW)
    by_user = {item.username: item for item in workload.items}
    assert by_user["amina"].breached_slas == 2
