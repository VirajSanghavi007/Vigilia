"""Integration tests: PostgresLedgerAnalytics, the scoped ledger filters and
the /v1 analytics API against a real Postgres.

Requires `docker compose up -d postgres` locally (CI starts a postgres:16
container). An unreachable server fails loudly, never skips.

Reuses the eight-transaction dataset from the ledger integration tests,
loaded into its own throwaway database (`<db>_test_<worker>_analytics`), so
the dev ledger is never touched. Expected values below are worked out by
hand from that dataset, not from the code under test. The owning side is
the source account when it is internal, else the destination:

    tx  day    hour  owner (type, tier)    cents   cross-border
    1   01-05  10    C1  individual low     1000   no
    2   01-06  11    C2  corporate  high   50000   yes (MX -> US)
    3   01-07  12    C1  individual low     2000   no
    4   01-31  09    C3  msb        medium  3000   no
    5   01-31  18    C3  msb        medium  4000   no
    6   02-03  08    C1  individual low     7000   yes (US -> GB)
    7   02-10  12    -42 individual low      500   no
    -8  02-10  12    C1  individual low      600   no

Every internal account is in the US, so every owner country is US.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from tests.integration.test_ledger_postgres_integration import (  # noqa: F401 (fixtures)
    FULL,
    fresh_database,
    postgres_available,
    quiet,
    require_postgres,
    write_dataset,
)

from vigilia.api.main import app
from vigilia.domain.analytics import (
    AnalyticsScope,
    HourBucket,
    JurisdictionRow,
    Kpis,
    Period,
    SearchHit,
    TrendPoint,
)
from vigilia.domain.ledger import CustomerFilter, TransactionFilter
from vigilia.infra.db import PostgresLedgerAnalytics, PostgresLedgerReader, get_ledger_analytics
from vigilia.infra.db.loader import load
from vigilia.infra.db.migrate import upgrade_to_head

JAN = Period(date(2026, 1, 1), date(2026, 2, 1))
LAST = date(2026, 2, 10)


@pytest.fixture(scope="module")
def ledger(require_postgres, tmp_path_factory):  # noqa: F811 (imported fixture)
    url = fresh_database("analytics")
    load(write_dataset(tmp_path_factory.mktemp("analytics") / "d", FULL), url=url, workers=2, log=quiet)
    reader = PostgresLedgerReader(url)
    yield reader
    reader.close()


@pytest.fixture(scope="module")
def analytics(ledger):
    return PostgresLedgerAnalytics(ledger)


def jan(unit=None, country=None):
    return AnalyticsScope(JAN, unit, country)


def test_last_day_is_the_newest_transaction_day(analytics):
    assert analytics.last_day() == LAST


class TestKpis:
    def test_january(self, analytics):
        assert analytics.kpis(jan()) == Kpis(5, 60_000, 1, 3)

    @pytest.mark.parametrize(
        ("unit", "expected"),
        [
            ("corporate", Kpis(1, 50_000, 1, 1)),
            ("msb", Kpis(2, 7_000, 0, 1)),
            ("individual", Kpis(2, 3_000, 0, 1)),
        ],
    )
    def test_by_unit(self, analytics, unit, expected):
        assert analytics.kpis(jan(unit)) == expected

    def test_by_country(self, analytics):
        assert analytics.kpis(jan(country="US")) == Kpis(5, 60_000, 1, 3)
        assert analytics.kpis(jan(country="MX")) == Kpis(0, 0, 0, 0)  # MX is only a counterparty

    def test_last_day_and_its_previous(self, analytics):
        day = Period(LAST, date(2026, 2, 11))
        assert analytics.kpis(AnalyticsScope(day)) == Kpis(2, 1_100, 0, 2)
        assert analytics.kpis(AnalyticsScope(day.previous())) == Kpis(0, 0, 0, 0)

    def test_month_to_date(self, analytics):
        assert analytics.kpis(AnalyticsScope(Period(date(2026, 2, 1), date(2026, 2, 11)))) == Kpis(
            3, 8_100, 1, 2
        )


def test_volume_by_hour(analytics):
    assert analytics.volume_by_hour(jan()) == [
        HourBucket(9, 1, 3_000), HourBucket(10, 1, 1_000), HourBucket(11, 1, 50_000),
        HourBucket(12, 1, 2_000), HourBucket(18, 1, 4_000),
    ]  # fmt: skip


def test_jurisdictions(analytics):
    assert analytics.jurisdictions(jan()) == [JurisdictionRow("US", 5, 60_000, 3, 1)]
    assert analytics.jurisdictions(jan("msb")) == [JurisdictionRow("US", 2, 7_000, 1, 0)]


def test_risk_trend(analytics):
    points = analytics.risk_trend(jan())
    assert len(points) == 31
    nonzero = [p for p in points if p.total_cents]
    assert nonzero == [
        TrendPoint(date(2026, 1, 5), 0, 0, 1_000),
        TrendPoint(date(2026, 1, 6), 50_000, 0, 0),
        TrendPoint(date(2026, 1, 7), 0, 0, 2_000),
        TrendPoint(date(2026, 1, 31), 0, 7_000, 0),
    ]


def test_scope_options(analytics):
    o = analytics.scope_options()
    assert (o.as_of, o.countries, o.customer_types) == (LAST, ["US"], ["corporate", "individual", "msb"])


@pytest.mark.parametrize(
    ("search_id", "hits"),
    [
        (7, [SearchHit("transaction", 7, "Transaction 7 (p2p, 5.00)")]),
        (1, [SearchHit("transaction", 1, "Transaction 1 (card, 10.00)"),
             SearchHit("customer", 1, "Customer 1 (individual, KYC low)")]),
        (-8, [SearchHit("transaction", -8, "Transaction -8 (p2p, 6.00)")]),
        (-42, [SearchHit("customer", -42, "Customer -42 (individual, KYC low)")]),
        (-4201, [SearchHit("account", -4201, "Account -4201 (customer -42)")]),
        (901, [SearchHit("account", 901, "External account 901")]),
        (2**63 - 1, []),
    ],
)  # fmt: skip
def test_search(analytics, search_id, hits):
    assert analytics.search(search_id) == hits


class TestScopedLedger:
    def _ids(self, ledger, flt):
        return sorted(r.tx_id for r in ledger.list_transactions(flt, 50).items)

    def test_transactions_by_unit(self, ledger):
        assert self._ids(ledger, TransactionFilter(customer_type="msb")) == [4, 5]
        assert self._ids(ledger, TransactionFilter(customer_type="corporate")) == [2]

    def test_transactions_by_country(self, ledger):
        assert len(self._ids(ledger, TransactionFilter(country="US"))) == 8
        assert self._ids(ledger, TransactionFilter(country="MX")) == []

    def test_summary_agrees_with_the_list(self, ledger):
        s = ledger.summarize_transactions(TransactionFilter(customer_type="individual"))
        assert (s.count, s.volume_cents) == (5, 11_100)

    def test_customers_by_country(self, ledger):
        assert ledger.summarize_customers(CustomerFilter(country="US")).count == 5
        assert ledger.summarize_customers(CustomerFilter(country="GB")).count == 0  # GB is external only


def test_api_end_to_end(analytics, signed_in):
    app.dependency_overrides[get_ledger_analytics] = lambda: analytics
    try:
        with TestClient(app) as client:
            d = client.get("/v1/dashboard").json()
            assert d["as_of"] == "2026-02-10" and d["kpis"]["tx_count"] == 2
            assert sum(h["tx_count"] for h in d["volume_by_hour"]) == 2
            d = client.get(
                "/v1/dashboard", params={"start": "2026-01-01", "end": "2026-02-01", "unit": "corporate"}
            )
            assert d.json()["kpis"]["volume_cents"] == 50_000
            t = client.get(
                "/v1/analytics/risk-trend", params={"start": "2026-01-01", "end": "2026-02-01"}
            ).json()
            assert t["summary"] == {"peak_day": "2026-01-06", "first_to_last_change": None}
            s = client.get("/v1/search", params={"q": "-4201"}).json()
            assert s["items"] == [{"kind": "account", "id": "-4201", "label": "Account -4201 (customer -42)"}]
            u = client.get("/v1/scope-options").json()["units"]
            assert [x["value"] for x in u] == ["individual", "corporate", "msb"]
    finally:
        app.dependency_overrides.clear()


def test_empty_ledger_is_404(require_postgres, signed_in):  # noqa: F811 (imported fixture)
    url = fresh_database("analytics_empty")
    upgrade_to_head(url)
    reader = PostgresLedgerReader(url)
    app.dependency_overrides[get_ledger_analytics] = lambda: PostgresLedgerAnalytics(reader)
    try:
        with TestClient(app) as client:
            assert client.get("/v1/dashboard").status_code == 404
            assert client.get("/v1/scope-options").json() == {"as_of": None, "countries": [], "units": []}
    finally:
        app.dependency_overrides.clear()
        reader.close()
