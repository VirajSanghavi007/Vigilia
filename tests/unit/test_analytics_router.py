"""Unit tests for the /v1 analytics endpoints: a fake LedgerAnalytics via
dependency_overrides, no Postgres."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from tests.auth_fakes import FakeAuditLog

from vigilia.api.main import app
from vigilia.domain.analytics import (
    INT64_MAX,
    AlertPanels,
    AnalyticsScope,
    HourBucket,
    JurisdictionRow,
    Kpis,
    Period,
    ScopeOptions,
    SearchHit,
    TopAlert,
    TrendPoint,
)
from vigilia.domain.audit import ACCESS_DENIED
from vigilia.domain.ledger import LedgerUnavailable
from vigilia.infra.db import get_audit_log, get_ledger_analytics

LAST = date(2026, 1, 15)
BIG = 2**62 + 1


class FakeAnalytics:
    def __init__(self, last: date | None = LAST, error: Exception | None = None):
        self.last = last
        self.error = error
        self.scopes: list[tuple[str, AnalyticsScope]] = []
        self.searched: list[int] = []

    def _check(self):
        if self.error:
            raise self.error

    def last_day(self):
        self._check()
        return self.last

    def kpis(self, scope):
        self.scopes.append(("kpis", scope))
        return Kpis(10, 5000, 2, 4) if len(self.scopes) == 1 else Kpis(8, 4000, 1, 3)

    def volume_by_hour(self, scope):
        return [HourBucket(9, 3, 300)]

    def jurisdictions(self, scope):
        self.scopes.append(("jurisdictions", scope))
        return [JurisdictionRow("US", 10, 5000, 4, 1)]

    def alert_panels(self, scope):
        self.scopes.append(("alerts", scope))
        return AlertPanels(
            7, 3, 2, 1, {"high": 3, "low": 4}, {"Fan-in": 7},
            [TopAlert("ALT-000123", "Individual 2", "Fan-in", "high", 90, 12_345)],
        )

    def risk_trend(self, scope):
        self.scopes.append(("trend", scope))
        return [TrendPoint(date(2026, 1, 14), 100, 1, 1), TrendPoint(date(2026, 1, 15), 150, 2, 2)]

    def scope_options(self):
        self._check()
        return ScopeOptions(
            as_of=self.last, countries=["MX", "US"], customer_types=["corporate", "individual"]
        )

    def search(self, search_id):
        self.searched.append(search_id)
        return [SearchHit("transaction", BIG, "Transaction x"), SearchHit("customer", -3, "Customer -3")]


@pytest.fixture
def fake(signed_in):
    f = FakeAnalytics()
    app.dependency_overrides[get_ledger_analytics] = lambda: f
    yield f
    app.dependency_overrides.clear()


@pytest.fixture
def client(fake):
    return TestClient(app)


def use(fake_obj):
    app.dependency_overrides[get_ledger_analytics] = lambda: fake_obj
    return fake_obj


class TestDashboard:
    @pytest.mark.parametrize("path", ["/v1/dashboard", "/v1/analytics/dashboard"])
    def test_default_is_today_with_previous_day(self, client, fake, path):
        r = client.get(path)
        assert r.status_code == 200
        b = r.json()
        assert b["as_of"] == "2026-01-15"
        assert b["scope"] == {
            "period": {"start": "2026-01-15", "end": "2026-01-16"},
            "unit": None,
            "country": None,
        }
        assert b["previous"] == {"start": "2026-01-14", "end": "2026-01-15"}
        assert b["kpis"] == {
            "tx_count": 10,
            "volume_cents": 5000,
            "cross_border_count": 2,
            "active_customers": 4,
        }
        assert b["previous_kpis"]["tx_count"] == 8
        assert len(b["volume_by_hour"]) == 24 and b["volume_by_hour"][9] == {
            "hour": 9, "tx_count": 3, "volume_cents": 300,
        }  # fmt: skip
        assert b["jurisdictions"] == [{
            "country": "US", "tx_count": 10, "volume_cents": 5000, "customers": 4,
            "high_risk_customers": 1, "high_risk_share": 0.25,
        }]  # fmt: skip
        assert b["flagged_transactions"] == 7
        assert b["high_risk_alerts"] == 3
        assert b["open_cases"] == 2
        assert b["sla_breaches"] == 1
        assert b["alert_severity"] == {"high": 3, "low": 4}
        assert b["typology_breakdown"] == {"Fan-in": 7}
        assert b["top_alerts"] == [{
            "id": "ALT-000123", "customer_name": "Individual 2", "typology": "Fan-in",
            "severity": "high", "score": 90, "amount_cents": 12_345,
        }]
        assert b["unavailable"] == ["false_positive_rate"]

    def test_scope_params(self, client, fake):
        r = client.get("/v1/dashboard", params={"range": "7d", "unit": "corporate", "country": "us"})
        assert r.status_code == 200
        assert fake.scopes[0][1] == AnalyticsScope(
            Period(date(2026, 1, 9), date(2026, 1, 16)), "corporate", "US"
        )
        assert r.json()["scope"]["unit"] == "corporate" and r.json()["scope"]["country"] == "US"
        assert fake.scopes[-1] == ("alerts", fake.scopes[0][1])

    def test_explicit_dates(self, client, fake):
        r = client.get("/v1/dashboard", params={"start": "2025-12-01", "end": "2026-01-01"})
        assert r.status_code == 200
        assert r.json()["previous"] == {"start": "2025-10-31", "end": "2025-12-01"}

    @pytest.mark.parametrize(
        ("params", "detail"),
        [
            ({"range": "year"}, "Unknown range"),
            ({"unit": "bank"}, "Unknown unit"),
            ({"country": "U1"}, "two-letter"),
            ({"start": "2026-01-01"}, "both start and end"),
            ({"start": "2026-01-01", "end": "2026-03-01"}, "at most 31 days"),
        ],
    )
    def test_bad_scope_is_400(self, client, params, detail):
        r = client.get("/v1/dashboard", params=params)
        assert r.status_code == 400 and detail in r.json()["detail"]

    def test_param_length_caps_are_422(self, client):
        assert client.get("/v1/dashboard", params={"country": "ABCDE"}).status_code == 422

    def test_empty_ledger_is_404(self, client):
        use(FakeAnalytics(last=None))
        assert client.get("/v1/dashboard").status_code == 404

    def test_postgres_down_is_503(self, client):
        use(FakeAnalytics(error=LedgerUnavailable("db down")))
        r = client.get("/v1/dashboard")
        assert r.status_code == 503 and r.json()["detail"] == "db down"


class TestPermissions:
    @pytest.mark.parametrize(
        "path",
        ["/v1/dashboard", "/v1/analytics/dashboard", "/v1/analytics/risk-by-jurisdiction", "/v1/analytics/risk-trend",
         "/v1/scope-options", "/v1/search?q=1"],
    )  # fmt: skip
    def test_needs_ledger_read(self, sign_in, path):
        audit = FakeAuditLog()
        f = use(FakeAnalytics())
        app.dependency_overrides[get_audit_log] = lambda: audit
        try:
            sign_in("audit:read")
            r = TestClient(app).get(path)
        finally:
            app.dependency_overrides.pop(get_ledger_analytics, None)
            app.dependency_overrides.pop(get_audit_log, None)
        assert r.status_code == 403
        assert f.scopes == [] and f.searched == []
        assert audit.actions() == [ACCESS_DENIED]

    def test_signed_out_is_401(self):
        f = use(FakeAnalytics())
        try:
            r = TestClient(app).get("/v1/dashboard")
        finally:
            app.dependency_overrides.pop(get_ledger_analytics, None)
        assert r.status_code == 401 and f.scopes == []


class TestRiskEndpoints:
    def test_jurisdictions(self, client, fake):
        r = client.get("/v1/analytics/risk-by-jurisdiction", params={"range": "mtd"})
        assert r.status_code == 200
        b = r.json()
        assert b["scope"]["period"] == {"start": "2026-01-01", "end": "2026-01-16"}
        assert b["items"][0]["country"] == "US" and b["items"][0]["high_risk_share"] == 0.25

    def test_trend(self, client, fake):
        r = client.get("/v1/analytics/risk-trend", params={"range": "7d"})
        assert r.status_code == 200
        b = r.json()
        assert b["points"][1] == {"day": "2026-01-15", "high_cents": 150, "medium_cents": 2, "low_cents": 2}
        assert b["summary"] == {"peak_day": "2026-01-15", "first_to_last_change": 0.5}

    @pytest.mark.parametrize("path", ["/v1/analytics/risk-by-jurisdiction", "/v1/analytics/risk-trend"])
    def test_errors(self, client, path):
        assert client.get(path, params={"range": "x"}).status_code == 400
        use(FakeAnalytics(error=LedgerUnavailable("timeout")))
        assert client.get(path).status_code == 503


class TestScopeOptions:
    def test_units_only_for_types_present(self, client):
        r = client.get("/v1/scope-options")
        assert r.status_code == 200
        assert r.json() == {
            "as_of": "2026-01-15",
            "countries": ["MX", "US"],
            "units": [
                {"value": "individual", "label": "Retail banking"},
                {"value": "corporate", "label": "Corporate banking"},
            ],
        }

    def test_503(self, client):
        use(FakeAnalytics(error=LedgerUnavailable("x")))
        assert client.get("/v1/scope-options").status_code == 503


class TestSearch:
    def test_ids_are_strings(self, client, fake):
        r = client.get("/v1/search", params={"q": " 42 "})
        assert r.status_code == 200
        assert r.json()["items"] == [
            {"kind": "transaction", "id": str(BIG), "label": "Transaction x"},
            {"kind": "customer", "id": "-3", "label": "Customer -3"},
        ]
        assert fake.searched == [42]

    def test_negative_and_max_ids(self, client, fake):
        assert client.get("/v1/search", params={"q": "-9"}).status_code == 200
        assert client.get("/v1/search", params={"q": str(INT64_MAX)}).status_code == 200
        assert fake.searched == [-9, INT64_MAX]

    @pytest.mark.parametrize(
        ("q", "detail"),
        [("", "Type a transaction"), ("bob", "IDs only"), (str(INT64_MAX + 1), "out of range")],
    )
    def test_400(self, client, fake, q, detail):
        r = client.get("/v1/search", params={"q": q})
        assert r.status_code == 400 and detail in r.json()["detail"]
        assert fake.searched == []

    def test_missing_q_is_400(self, client):
        assert client.get("/v1/search").status_code == 400
