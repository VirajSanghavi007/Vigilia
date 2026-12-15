from fastapi.testclient import TestClient

from vigilia.api.main import app
from vigilia.domain.alerts import AlertRepository
from vigilia.domain.auth import ALERTS_READ, ALERTS_WRITE
from vigilia.domain.investigators import InvestigatorRepository, InvestigatorsWorkload
from vigilia.infra.db import (
    PostgresAlertRepository,
    PostgresInvestigatorRepository,
    get_alert_repository,
    get_investigator_repository,
)
from vigilia.infra.db.pool import WritePool


class EmptyInvestigators(InvestigatorRepository):
    def workload(self, now):
        return InvestigatorsWorkload(items=(), unassigned_open_alerts=0)


class EmptyAlerts(AlertRepository):
    def list_alerts(self, filters, limit, offset):
        return [], 0

    def summary(self):
        raise NotImplementedError

    def detail(self, alert_id):
        return None

    def patch(self, alert_id, patch, audit):
        return None


def test_investigators_endpoints_answer(sign_in):
    sign_in(ALERTS_READ, ALERTS_WRITE)
    app.dependency_overrides[get_investigator_repository] = lambda: EmptyInvestigators()
    app.dependency_overrides[get_alert_repository] = lambda: EmptyAlerts()
    try:
        with TestClient(app) as client:
            assert client.get("/v1/investigators").json() == {"items": [], "unassigned_open_alerts": 0}
            assert client.post("/v1/investigators/auto-assign").json() == {"assigned": [], "assigned_count": 0}
    finally:
        app.dependency_overrides.pop(get_investigator_repository, None)
        app.dependency_overrides.pop(get_alert_repository, None)


def test_investigators_postgres_down_is_503(sign_in):
    sign_in(ALERTS_READ, ALERTS_WRITE)
    pool = WritePool("postgresql://nobody@127.0.0.1:1/none?connect_timeout=1")
    app.dependency_overrides[get_investigator_repository] = lambda: PostgresInvestigatorRepository(pool)
    app.dependency_overrides[get_alert_repository] = lambda: PostgresAlertRepository(pool)
    try:
        with TestClient(app) as client:
            assert client.get("/v1/investigators").status_code == 503
            assert client.post("/v1/investigators/auto-assign").status_code == 503
            assert client.get("/health").status_code == 200
    finally:
        app.dependency_overrides.pop(get_investigator_repository, None)
        app.dependency_overrides.pop(get_alert_repository, None)
        pool.close()
