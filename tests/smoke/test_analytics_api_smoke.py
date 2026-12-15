"""Smoke test: the app starts and every analytics endpoint answers.

No Postgres needed. With a stub LedgerAnalytics each endpoint returns 200;
with the real PostgresLedgerAnalytics pointed at a closed port each returns
a clean 503 (not a 500 or a hang) while /health stays up.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from vigilia.api.main import app
from vigilia.domain.analytics import AlertPanels, Kpis, ScopeOptions, fill_days
from vigilia.infra.db import PostgresLedgerAnalytics, PostgresLedgerReader, get_ledger_analytics

ENDPOINTS = [
    "/v1/dashboard",
    "/v1/analytics/dashboard",
    "/v1/dashboard?range=7d&unit=corporate&country=US",
    "/v1/analytics/risk-by-jurisdiction?range=mtd",
    "/v1/analytics/risk-trend?range=7d",
    "/v1/scope-options",
    "/v1/search?q=1",
]


class EmptyAnalytics:
    def last_day(self):
        return date(2026, 1, 1)

    def kpis(self, scope):
        return Kpis(0, 0, 0, 0)

    def volume_by_hour(self, scope):
        return []

    def jurisdictions(self, scope):
        return []

    def alert_panels(self, scope):
        return AlertPanels(0, 0, 0, 0, {}, {}, [])

    def risk_trend(self, scope):
        return fill_days([], scope.period)

    def scope_options(self):
        return ScopeOptions(as_of=None, countries=[], customer_types=[])

    def search(self, search_id):
        return []


@pytest.fixture
def override(signed_in):
    def _set(src):
        app.dependency_overrides[get_ledger_analytics] = lambda: src

    yield _set
    app.dependency_overrides.clear()


def test_analytics_endpoints_answer(override):
    override(EmptyAnalytics())
    with TestClient(app) as client:
        for path in ENDPOINTS:
            assert client.get(path).status_code == 200, path
        dashboard = client.get("/v1/analytics/dashboard").json()
        assert len(dashboard["volume_by_hour"]) == 24
        assert dashboard["flagged_transactions"] == 0
        assert dashboard["alert_severity"] == dashboard["typology_breakdown"] == {}
        assert dashboard["top_alerts"] == [] and dashboard["unavailable"] == ["false_positive_rate"]


def test_postgres_down_is_503_not_500(override):
    reader = PostgresLedgerReader("postgresql://nobody@127.0.0.1:1/none?connect_timeout=1")
    override(PostgresLedgerAnalytics(reader))
    try:
        with TestClient(app) as client:
            for path in ENDPOINTS:
                assert client.get(path).status_code == 503, path
            assert client.get("/health").status_code == 200
    finally:
        reader.close()
