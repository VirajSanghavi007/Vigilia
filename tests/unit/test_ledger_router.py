"""Unit tests for the /v1 ledger endpoints: a fake LedgerReader via
dependency_overrides, no Postgres."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from vigilia.api.main import app
from vigilia.api.v1.routers.ledger import parse_search
from vigilia.domain.ledger import (
    CustomerFilter,
    CustomerRow,
    CustomerSummary,
    InvalidLedgerQuery,
    LedgerUnavailable,
    Page,
    TransactionFilter,
    TransactionRow,
    TransactionSummary,
)
from vigilia.infra.db import get_ledger_reader

BIG = 2**62 + 1  # above 2**53: must survive as a string, not a JS number

TX = TransactionRow(
    tx_id=BIG, ts=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC), amount_cents=12345, currency="USD",
    channel="wire_international", direction="outbound", customer_id=-7, customer_type="msb",
    account_id=11, counterparty_account_id=99, counterparty_account_type="external_bank",
    counterparty_internal=False, origin_country="US", destination_country="MX",
)  # fmt: skip
CUSTOMER = CustomerRow(
    customer_id=BIG, customer_type="corporate", business_unit="commercial", industry=None,
    income_band="band_3", onboard_date=date(2024, 1, 2), close_date=None, home_branch=4,
    risk_tier="high", account_count=2, tx_count=10, last_tx_ts=None,
)  # fmt: skip


class FakeReader:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple] = []

    def _call(self, *args):
        self.calls.append(args)
        if self.error:
            raise self.error

    def list_transactions(self, flt, limit, cursor=None, newest_first=True):
        self._call("list_transactions", flt, limit, cursor, newest_first)
        return Page([TX], "next-tx")

    def summarize_transactions(self, flt):
        self._call("summarize_transactions", flt)
        return TransactionSummary(5, 900, 1, 300, TX.ts, None)

    def list_customers(self, flt, limit, cursor=None):
        self._call("list_customers", flt, limit, cursor)
        return Page([CUSTOMER], None)

    def summarize_customers(self, flt):
        self._call("summarize_customers", flt)
        return CustomerSummary(3, {"high": 1, "low": 2}, {"msb": 3})


@pytest.fixture
def reader(signed_in):
    r = FakeReader()
    app.dependency_overrides[get_ledger_reader] = lambda: r
    yield r
    app.dependency_overrides.clear()


@pytest.fixture
def client(reader):
    return TestClient(app)


class TestParseSearch:
    @pytest.mark.parametrize(("q", "expected"), [(None, None), ("", None), ("   ", None), (" 42 ", 42), ("-7", -7)])
    def test_ok(self, q, expected):
        assert parse_search(q) == expected

    @pytest.mark.parametrize("q", ["abc", "1.5", "1 2", "0x10"])
    def test_rejects_non_ids(self, q):
        with pytest.raises(InvalidLedgerQuery, match="numeric transaction, account or customer ID"):
            parse_search(q)


class TestTransactions:
    def test_list_maps_rows_and_passes_paging(self, client, reader):
        r = client.get("/v1/transactions", params={"limit": 25, "cursor": "abc", "order": "oldest"})
        assert r.status_code == 200
        body = r.json()
        assert body["next_cursor"] == "next-tx"
        assert body["items"] == [{
            "tx_id": str(BIG), "ts": "2026-01-02T03:04:05Z", "amount_cents": 12345, "currency": "USD",
            "channel": "wire_international", "direction": "outbound", "customer_id": "-7",
            "customer_type": "msb", "account_id": "11", "counterparty_account_id": "99",
            "counterparty_account_type": "external_bank", "counterparty_internal": False,
            "origin_country": "US", "destination_country": "MX", "cross_border": True,
        }]  # fmt: skip
        _, flt, limit, cursor, newest_first = reader.calls[0]
        assert (flt, limit, cursor, newest_first) == (TransactionFilter(), 25, "abc", False)

    def test_defaults(self, client, reader):
        assert client.get("/v1/transactions").status_code == 200
        assert reader.calls[0][2:] == (50, None, True)

    def test_filters_are_parsed(self, client, reader):
        r = client.get("/v1/transactions", params=[
            ("channel", "ach"), ("channel", "card"), ("direction", "inbound"), ("cross_border", "false"),
            ("customer_id", "-5"), ("q", " 77 "), ("min_amount_cents", "10"), ("max_amount_cents", "20"),
            ("start", "2026-01-01T00:00:00Z"), ("end", "2026-02-01T00:00:00+00:00"),
        ])  # fmt: skip
        assert r.status_code == 200
        assert reader.calls[0][1] == TransactionFilter(
            start=datetime(2026, 1, 1, tzinfo=UTC), end=datetime(2026, 2, 1, tzinfo=UTC),
            channels=("ach", "card"), direction="inbound", min_amount_cents=10, max_amount_cents=20,
            cross_border=False, customer_id=-5, search_id=77,
        )  # fmt: skip

    @pytest.mark.parametrize(
        ("params", "detail"),
        [
            ({"q": "abc"}, "Search takes a numeric transaction, account or customer ID"),
            ({"channel": "teleport"}, "Unknown channel(s): teleport"),
            ({"start": "2026-01-01T00:00:00"}, "Timestamps must be timezone-aware (UTC)"),
            ({"min_amount_cents": "5", "max_amount_cents": "1"}, "min amount is above max amount"),
        ],
    )
    def test_bad_filters_are_400_and_never_reach_the_reader(self, client, reader, params, detail):
        for path in ("/v1/transactions", "/v1/transactions/summary"):
            r = client.get(path, params=params)
            assert (r.status_code, r.json()["detail"]) == (400, detail)
        assert reader.calls == []

    @pytest.mark.parametrize(
        "params", [{"direction": "sideways"}, {"order": "random"}, {"q": "1" * 41}, {"cursor": "c" * 201}, {"limit": "x"}]
    )
    def test_malformed_params_are_422(self, client, reader, params):
        assert client.get("/v1/transactions", params=params).status_code == 422
        assert reader.calls == []

    def test_summary(self, client, reader):
        r = client.get("/v1/transactions/summary", params={"cross_border": "true"})
        assert r.json() == {
            "count": 5, "volume_cents": 900, "cross_border_count": 1, "cross_border_volume_cents": 300,
            "first_ts": "2026-01-02T03:04:05Z", "last_ts": None,
        }  # fmt: skip
        assert reader.calls == [("summarize_transactions", TransactionFilter(cross_border=True))]


class TestCustomers:
    def test_list(self, client, reader):
        r = client.get("/v1/customers", params=[("risk_tier", "high"), ("customer_type", "msb"), ("q", "9"),
                                                ("limit", "3"), ("cursor", "k")])  # fmt: skip
        assert r.status_code == 200
        assert r.json() == {"items": [{
            "customer_id": str(BIG), "customer_type": "corporate", "business_unit": "commercial",
            "industry": None, "income_band": "band_3", "onboard_date": "2024-01-02", "close_date": None,
            "home_branch": 4, "risk_tier": "high", "account_count": 2, "tx_count": 10, "last_tx_ts": None,
        }], "next_cursor": None}  # fmt: skip
        assert reader.calls == [
            ("list_customers", CustomerFilter(customer_types=("msb",), risk_tiers=("high",), search_id=9), 3, "k")
        ]

    def test_summary(self, client, reader):
        r = client.get("/v1/customers/summary")
        assert r.json() == {"count": 3, "by_risk_tier": {"high": 1, "low": 2}, "by_type": {"msb": 3}}
        assert reader.calls == [("summarize_customers", CustomerFilter())]

    @pytest.mark.parametrize(
        ("params", "detail"),
        [
            ({"risk_tier": "extreme"}, "Unknown risk tier(s): extreme"),
            ({"customer_type": "alien"}, "Unknown customer type(s): alien"),
            ({"q": "bob"}, "Search takes a numeric transaction, account or customer ID"),
        ],
    )
    def test_bad_filters_are_400(self, client, reader, params, detail):
        for path in ("/v1/customers", "/v1/customers/summary"):
            r = client.get(path, params=params)
            assert (r.status_code, r.json()["detail"]) == (400, detail)
        assert reader.calls == []


ALL_ENDPOINTS = ["/v1/transactions", "/v1/transactions/summary", "/v1/customers", "/v1/customers/summary"]


@pytest.mark.parametrize("path", ALL_ENDPOINTS)
@pytest.mark.parametrize(
    ("error", "status"),
    [(InvalidLedgerQuery("Malformed page cursor"), 400), (LedgerUnavailable("Cannot connect to Postgres"), 503)],
)
def test_reader_errors_map_to_status(client, reader, path, error, status):
    reader.error = error
    r = client.get(path)
    assert (r.status_code, r.json()) == (status, {"detail": str(error)})


class TestScopeParams:
    """unit/country carry the dashboard scope onto the ledger pages."""

    def test_transactions_scope(self, client, reader):
        assert (
            client.get("/v1/transactions", params={"unit": " corporate ", "country": "us"}).status_code == 200
        )
        assert reader.calls[0][1] == TransactionFilter(customer_type="corporate", country="US")

    def test_blank_scope_means_all(self, client, reader):
        assert client.get("/v1/transactions/summary", params={"unit": " ", "country": ""}).status_code == 200
        assert reader.calls[0][1] == TransactionFilter()

    def test_customers_unit_narrows_types(self, client, reader):
        r = client.get("/v1/customers", params=[("unit", "msb"), ("customer_type", "msb"),
                                                ("customer_type", "corporate"), ("country", "mx")])  # fmt: skip
        assert r.status_code == 200
        assert reader.calls[0][1] == CustomerFilter(customer_types=("msb",), country="MX")

    def test_customers_unit_alone(self, client, reader):
        assert client.get("/v1/customers/summary", params={"unit": "individual"}).status_code == 200
        assert reader.calls[0][1] == CustomerFilter(customer_types=("individual",))

    @pytest.mark.parametrize(
        ("path", "params", "detail"),
        [
            ("/v1/customers", [("unit", "msb"), ("customer_type", "corporate")], "do not overlap"),
            ("/v1/customers", [("country", "U1")], "two-letter"),
            ("/v1/transactions", [("unit", "bank")], "Unknown customer type"),
            ("/v1/transactions/summary", [("country", "1X")], "two-letter"),
        ],
    )
    def test_bad_scope_is_400(self, client, reader, path, params, detail):
        r = client.get(path, params=params)
        assert r.status_code == 400 and detail in r.json()["detail"]
        assert reader.calls == []
