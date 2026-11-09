"""Smoke test: the app starts and every ledger endpoint answers.

No Postgres needed. With a stub reader each endpoint returns 200; with a
real PostgresLedgerReader pointed at a closed port each returns a clean 503
(not a 500 or a hang) while /health stays up, which is how the dashboard
behaves when someone forgets `docker compose up -d postgres`.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vigilia.api.main import app
from vigilia.domain.ledger import CustomerSummary, Page, TransactionSummary
from vigilia.infra.db import PostgresLedgerReader, get_ledger_reader

ENDPOINTS = ["/v1/transactions", "/v1/transactions/summary", "/v1/customers", "/v1/customers/summary"]


class EmptyReader:
    def list_transactions(self, flt, limit, cursor=None, newest_first=True):
        return Page([], None)

    def summarize_transactions(self, flt):
        return TransactionSummary(0, 0, 0, 0, None, None)

    def list_customers(self, flt, limit, cursor=None):
        return Page([], None)

    def summarize_customers(self, flt):
        return CustomerSummary(0, {}, {})


@pytest.fixture
def override(signed_in):
    def _set(reader):
        app.dependency_overrides[get_ledger_reader] = lambda: reader

    yield _set
    app.dependency_overrides.clear()


def test_ledger_endpoints_answer(override):
    override(EmptyReader())
    with TestClient(app) as client:
        for path in ENDPOINTS:
            assert client.get(path).status_code == 200, path


def test_database_down_is_503_and_health_stays_up(override):
    reader = PostgresLedgerReader("postgresql://nobody:nothing@127.0.0.1:1/none")
    override(reader)
    with TestClient(app) as client:
        for path in ENDPOINTS:
            r = client.get(path)
            assert r.status_code == 503, path
            assert r.json()["detail"].startswith("Cannot connect to Postgres")
        assert client.get("/health").status_code == 200
    reader.close()
