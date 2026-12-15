"""Unit tests for domain.ledger: filter validation, cursors, page size."""

from datetime import UTC, date, datetime

import pytest

from vigilia.domain.ledger import (
    MAX_PAGE_SIZE,
    CustomerFilter,
    CustomerRow,
    InvalidLedgerQuery,
    TransactionFilter,
    TransactionRow,
    check_page_size,
    customer_cursor,
    decode_cursor,
    encode_cursor,
    from_micros,
    parse_customer_cursor,
    parse_transaction_cursor,
    risk_rank,
    to_micros,
    transaction_cursor,
)

TS = datetime(2024, 3, 5, 12, 30, 1, 123000, tzinfo=UTC)


def tx(ts=TS, tx_id=42, origin="US", dest="US"):
    return TransactionRow(
        tx_id=tx_id, ts=ts, amount_cents=100, currency="USD", channel="ach", direction="outbound",
        customer_id=1, customer_type="individual", account_id=10, counterparty_account_id=20,
        counterparty_account_type="checking", counterparty_internal=False,
        origin_country=origin, destination_country=dest,
    )  # fmt: skip


def cust(tier="high", cid=7):
    return CustomerRow(
        customer_id=cid, customer_type="individual", business_unit="retail", industry=None,
        income_band="mid", onboard_date=date(2020, 1, 1), close_date=None, home_branch=3,
        risk_tier=tier, account_count=1, tx_count=0, last_tx_ts=None,
    )  # fmt: skip


class TestCursor:
    def test_roundtrip(self):
        assert decode_cursor(encode_cursor(1, -5, 2**62), 3) == (1, -5, 2**62)

    def test_no_padding_in_cursor(self):
        assert "=" not in encode_cursor(1, 2)

    @pytest.mark.parametrize("bad", ["!!!", "bm90LWludA", "", encode_cursor(1, 2)])
    def test_malformed_or_wrong_arity(self, bad):
        with pytest.raises(InvalidLedgerQuery):
            decode_cursor(bad, 3)

    def test_non_utf8_payload(self):
        import base64

        with pytest.raises(InvalidLedgerQuery):
            decode_cursor(base64.urlsafe_b64encode(b"\xff\xfe").decode(), 1)

    def test_micros_roundtrip(self):
        assert from_micros(to_micros(TS)) == TS
        assert to_micros(datetime(1970, 1, 1, 0, 0, 0, 1, tzinfo=UTC)) == 1

    def test_naive_timestamp_rejected(self):
        with pytest.raises(InvalidLedgerQuery):
            to_micros(datetime(2024, 1, 1))

    @pytest.mark.parametrize("newest", [True, False])
    def test_transaction_cursor_roundtrip(self, newest):
        assert parse_transaction_cursor(transaction_cursor(tx(), newest), newest) == (TS, 42)

    def test_transaction_cursor_other_order_rejected(self):
        with pytest.raises(InvalidLedgerQuery, match="other sort order"):
            parse_transaction_cursor(transaction_cursor(tx(), True), False)

    def test_customer_cursor_roundtrip(self):
        assert parse_customer_cursor(customer_cursor(cust("medium", 99))) == (2, 99)

    @pytest.mark.parametrize("rank", [0, 4])
    def test_customer_cursor_rank_out_of_range(self, rank):
        with pytest.raises(InvalidLedgerQuery):
            parse_customer_cursor(encode_cursor(rank, 1))

    @pytest.mark.parametrize("rank", [1, 3])
    def test_customer_cursor_rank_bounds_ok(self, rank):
        assert parse_customer_cursor(encode_cursor(rank, 1)) == (rank, 1)


class TestTransactionFilter:
    def test_defaults_valid(self):
        TransactionFilter()

    def test_naive_start_rejected(self):
        with pytest.raises(InvalidLedgerQuery):
            TransactionFilter(start=datetime(2024, 1, 1))

    def test_naive_end_rejected(self):
        with pytest.raises(InvalidLedgerQuery):
            TransactionFilter(end=datetime(2024, 1, 1))

    def test_start_must_precede_end(self):
        with pytest.raises(InvalidLedgerQuery):
            TransactionFilter(start=TS, end=TS)
        TransactionFilter(start=TS, end=datetime(2025, 1, 1, tzinfo=UTC))

    def test_unknown_channel(self):
        with pytest.raises(InvalidLedgerQuery, match="bitcoin"):
            TransactionFilter(channels=("ach", "bitcoin"))
        TransactionFilter(channels=("ach", "wire_international"))

    def test_unknown_direction(self):
        with pytest.raises(InvalidLedgerQuery):
            TransactionFilter(direction="sideways")

    @pytest.mark.parametrize("field", ["min_amount_cents", "max_amount_cents"])
    def test_negative_amount(self, field):
        with pytest.raises(InvalidLedgerQuery):
            TransactionFilter(**{field: -1})
        TransactionFilter(**{field: 0})

    def test_min_above_max(self):
        with pytest.raises(InvalidLedgerQuery):
            TransactionFilter(min_amount_cents=10, max_amount_cents=9)
        TransactionFilter(min_amount_cents=10, max_amount_cents=10)


class TestCustomerFilter:
    def test_unknown_type(self):
        with pytest.raises(InvalidLedgerQuery):
            CustomerFilter(customer_types=("alien",))
        CustomerFilter(customer_types=("msb", "corporate"))

    def test_unknown_tier(self):
        with pytest.raises(InvalidLedgerQuery):
            CustomerFilter(risk_tiers=("extreme",))
        CustomerFilter(risk_tiers=("low",))


def test_risk_rank_matches_migration():
    # customers.risk_rank: high=3, medium=2, low=1
    assert (risk_rank("high"), risk_rank("medium"), risk_rank("low")) == (3, 2, 1)


def test_cross_border():
    assert tx(origin="US", dest="MX").cross_border
    assert not tx().cross_border


@pytest.mark.parametrize("limit", [0, MAX_PAGE_SIZE + 1])
def test_page_size_bounds(limit):
    with pytest.raises(InvalidLedgerQuery):
        check_page_size(limit)


@pytest.mark.parametrize("limit", [1, MAX_PAGE_SIZE])
def test_page_size_ok(limit):
    assert check_page_size(limit) == limit


class TestScopeFilters:
    """unit/country from the dashboard scope narrow both ledger lists."""

    def test_transaction_scope_ok(self):
        f = TransactionFilter(customer_type="msb", country="US")
        assert (f.customer_type, f.country) == ("msb", "US")

    def test_transaction_unknown_customer_type(self):
        with pytest.raises(InvalidLedgerQuery, match="Unknown customer type: bank"):
            TransactionFilter(customer_type="bank")

    @pytest.mark.parametrize("country", ["us", "USA", "U", "1A", ""])
    def test_country_must_be_iso2_upper(self, country):
        with pytest.raises(InvalidLedgerQuery, match="two-letter ISO code"):
            TransactionFilter(country=country)
        with pytest.raises(InvalidLedgerQuery, match="two-letter ISO code"):
            CustomerFilter(country=country)

    def test_customer_country_ok(self):
        assert CustomerFilter(country="MX").country == "MX"
