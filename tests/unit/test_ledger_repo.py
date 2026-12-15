"""Unit tests for infra.db.ledger_repo: SQL assembly, row mapping, error
mapping and paging, with a fake connection pool (no Postgres)."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import psycopg2
import psycopg2.extensions
import psycopg2.pool
import pytest
from psycopg2.sql import Composable

from vigilia.domain.ledger import (
    CustomerFilter,
    InvalidLedgerQuery,
    LedgerUnavailable,
    TransactionFilter,
    customer_cursor,
    encode_cursor,
    parse_transaction_cursor,
    transaction_cursor,
)
from vigilia.infra.db import ledger_repo
from vigilia.infra.db.ledger_repo import PostgresLedgerReader, row_to_transaction, transaction_where

TS = datetime(2024, 5, 1, 10, 0, tzinfo=UTC)


def raw(tx_id=1, s_int=True, d_int=False, s_cust=100, d_cust=None, s_country="US", d_country="US", ts=TS):
    return (
        tx_id, ts, 500, "USD", "ach",
        11, s_cust, s_int, "checking", s_country, "individual" if s_cust else None,
        22, d_cust, d_int, "savings", d_country, "corporate" if d_cust else None,
    )  # fmt: skip


class TestTransactionWhere:
    def test_empty_filter(self):
        assert transaction_where(TransactionFilter(), None, None) == ([], [])

    def test_all_filters_bound_as_params(self):
        end = TS + timedelta(days=1)
        flt = TransactionFilter(
            start=TS, end=end, channels=("ach", "p2p"), direction="inbound", min_amount_cents=5,
            max_amount_cents=9, cross_border=True, customer_id=7, search_id=3,
        )  # fmt: skip
        clauses, params = transaction_where(flt, [70, 71], [30])
        assert clauses == [
            "t.ts >= %s",
            "t.ts < %s",
            "t.channel = ANY(%s)",
            "NOT s.is_internal AND d.is_internal",
            "t.amount_cents >= %s",
            "t.amount_cents <= %s",
            "s.country <> d.country",
            "(t.src_account_id = ANY(%s) OR t.dst_account_id = ANY(%s))",
            "(t.tx_id = %s OR t.src_account_id = ANY(%s) OR t.dst_account_id = ANY(%s))",
        ]
        assert params == [TS, end, ["ach", "p2p"], 5, 9, [70, 71], [70, 71], 3, [30], [30]]

    @pytest.mark.parametrize(
        ("direction", "sql"),
        [
            ("outbound", "s.is_internal AND NOT d.is_internal"),
            ("inbound", "NOT s.is_internal AND d.is_internal"),
            ("internal", "s.is_internal AND d.is_internal"),
        ],
    )
    def test_direction(self, direction, sql):
        assert transaction_where(TransactionFilter(direction=direction), None, None) == ([sql], [])

    def test_domestic_only(self):
        assert transaction_where(TransactionFilter(cross_border=False), None, None)[0] == ["s.country = d.country"]

    def test_search_with_no_matching_accounts_still_matches_tx_id(self):
        _, params = transaction_where(TransactionFilter(search_id=9), None, None)
        assert params == [9, [], []]


class TestRowMapping:
    def test_outbound(self):
        r = row_to_transaction(raw(s_int=True, d_int=False, s_country="US", d_country="MX"))
        assert (r.direction, r.customer_id, r.account_id, r.counterparty_account_id) == ("outbound", 100, 11, 22)
        assert (r.customer_type, r.counterparty_account_type, r.counterparty_internal) == (
            "individual", "savings", False,
        )  # fmt: skip
        assert (r.origin_country, r.destination_country, r.cross_border) == ("US", "MX", True)

    def test_inbound_customer_is_receiver(self):
        r = row_to_transaction(raw(s_int=False, d_int=True, s_cust=None, d_cust=200))
        assert (r.direction, r.customer_id, r.account_id, r.counterparty_account_id) == ("inbound", 200, 22, 11)
        assert r.customer_type == "corporate"
        assert r.counterparty_internal is False
        assert r.counterparty_account_type == "checking"

    def test_internal_defaults_to_sender(self):
        r = row_to_transaction(raw(s_int=True, d_int=True, s_cust=100, d_cust=200))
        assert (r.direction, r.customer_id, r.counterparty_account_id, r.counterparty_internal) == (
            "internal", 100, 22, True,
        )  # fmt: skip

    def test_internal_from_focused_receiver(self):
        r = row_to_transaction(raw(s_int=True, d_int=True, s_cust=100, d_cust=200), focus_customer=200)
        assert (r.customer_id, r.account_id, r.counterparty_account_id) == (200, 22, 11)
        assert r.customer_type == "corporate"

    def test_internal_focused_on_sender_stays_sender(self):
        r = row_to_transaction(raw(s_int=True, d_int=True, s_cust=100, d_cust=200), focus_customer=100)
        assert r.customer_id == 100

    def test_internal_own_accounts_transfer_stays_sender(self):
        r = row_to_transaction(raw(s_int=True, d_int=True, s_cust=100, d_cust=100), focus_customer=100)
        assert (r.account_id, r.counterparty_account_id) == (11, 22)

    def test_external_to_external_rejected(self):
        with pytest.raises(ValueError, match="no internal account"):
            row_to_transaction(raw(s_int=False, d_int=False, s_cust=None))

    def test_ts_normalised_to_utc(self):
        local = TS.astimezone(timezone(timedelta(hours=-5)))
        r = row_to_transaction(raw(ts=local))
        assert r.ts.tzinfo == UTC and r.ts == TS


# ---------- fake pool ----------


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        query = sql.as_string(None) if isinstance(sql, Composable) else sql
        self.conn.executed.append((query, params))
        if self.conn.error:
            raise self.conn.error
        self._rows = self.conn.results.pop(0) if self.conn.results else []

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0]


class FakeConn:
    def __init__(self, results=None, error=None):
        self.results = list(results or [])
        self.error = error
        self.executed = []
        self.rolled_back = 0
        self.closed = 0

    def cursor(self):
        return FakeCursor(self)

    def rollback(self):
        self.rolled_back += 1


class FakePool:
    instances = []

    def __init__(self, minconn, maxconn, dsn, **kw):
        self.args = (minconn, maxconn, dsn, kw)
        self.conn = FakePool.next_conn
        self.put = []
        self.closed_all = False
        FakePool.instances.append(self)

    def getconn(self):
        if FakePool.getconn_error:
            raise FakePool.getconn_error
        return self.conn

    def putconn(self, conn, close=False):
        self.put.append(close)

    def closeall(self):
        self.closed_all = True


@pytest.fixture
def pool(monkeypatch):
    FakePool.instances = []
    FakePool.getconn_error = None
    FakePool.next_conn = FakeConn()
    monkeypatch.setattr(ledger_repo.psycopg2.pool, "ThreadedConnectionPool", FakePool)
    return FakePool


def reader_with(pool, results=None, error=None):
    pool.next_conn = FakeConn(results, error)
    return PostgresLedgerReader("postgresql://x"), pool.next_conn


class TestConnections:
    def test_pool_is_lazy_and_read_only(self, pool):
        reader = PostgresLedgerReader("postgresql://x", max_connections=3)
        assert pool.instances == []
        reader.summarize_customers(CustomerFilter())
        minconn, maxconn, dsn, kw = pool.instances[0].args
        assert (minconn, maxconn, dsn) == (1, 3, "postgresql://x")
        assert "default_transaction_read_only=on" in kw["options"]
        assert "statement_timeout=15000" in kw["options"]
        assert "timezone=UTC" in kw["options"]
        assert kw["connect_timeout"] == 5

    def test_pool_created_once(self, pool):
        reader = PostgresLedgerReader("postgresql://x")
        reader.summarize_customers(CustomerFilter())
        reader.summarize_customers(CustomerFilter())
        assert len(pool.instances) == 1

    def test_connect_failure_is_unavailable(self, monkeypatch):
        def boom(*a, **k):
            raise psycopg2.OperationalError("refused")

        monkeypatch.setattr(ledger_repo.psycopg2.pool, "ThreadedConnectionPool", boom)
        with pytest.raises(LedgerUnavailable, match="Cannot connect"):
            PostgresLedgerReader("postgresql://x").summarize_customers(CustomerFilter())

    def test_pool_exhausted(self, pool):
        pool.getconn_error = psycopg2.pool.PoolError("exhausted")
        with pytest.raises(LedgerUnavailable, match="busy"):
            PostgresLedgerReader("postgresql://x").summarize_customers(CustomerFilter())

    def test_success_rolls_back_and_returns_conn_open(self, pool):
        reader, conn = reader_with(pool, [[]])
        reader.summarize_customers(CustomerFilter())
        assert conn.rolled_back == 1
        assert pool.instances[0].put == [False]

    def test_timeout_is_unavailable_and_keeps_conn(self, pool):
        reader, conn = reader_with(pool, error=psycopg2.extensions.QueryCanceledError("timeout"))
        with pytest.raises(LedgerUnavailable, match="exceeded 15s"):
            reader.summarize_customers(CustomerFilter())
        assert conn.rolled_back == 1
        assert pool.instances[0].put == [False]

    @pytest.mark.parametrize("err", [psycopg2.OperationalError("gone"), psycopg2.InterfaceError("closed")])
    def test_lost_connection_discards_conn(self, pool, err):
        reader, conn = reader_with(pool, error=err)
        with pytest.raises(LedgerUnavailable, match="Lost connection"):
            reader.summarize_customers(CustomerFilter())
        assert pool.instances[0].put == [True]

    def test_already_closed_conn_discarded(self, pool):
        reader, conn = reader_with(pool, [[]])
        conn.closed = 1
        reader.summarize_customers(CustomerFilter())
        assert pool.instances[0].put == [True]

    def test_close(self, pool):
        reader, _ = reader_with(pool, [[]])
        reader.close()  # no pool yet: no-op
        reader.summarize_customers(CustomerFilter())
        reader.close()
        assert pool.instances[0].closed_all
        reader.summarize_customers(CustomerFilter())
        assert len(pool.instances) == 2


class TestListTransactions:
    def test_page_and_next_cursor(self, pool):
        rows = [raw(tx_id=i, ts=TS - timedelta(minutes=i)) for i in (1, 2, 3)]
        reader, conn = reader_with(pool, [rows])
        page = reader.list_transactions(TransactionFilter(), limit=2)
        assert [r.tx_id for r in page.items] == [1, 2]
        assert parse_transaction_cursor(page.next_cursor, True) == (TS - timedelta(minutes=2), 2)
        sql, params = conn.executed[0]
        assert "ORDER BY t.ts DESC, t.tx_id DESC LIMIT %s" in sql
        assert "WHERE" not in sql
        assert params == [3]

    def test_last_page_has_no_cursor(self, pool):
        reader, _ = reader_with(pool, [[raw()]])
        assert reader.list_transactions(TransactionFilter(), limit=2).next_cursor is None

    def test_exactly_full_page_has_no_cursor(self, pool):
        reader, _ = reader_with(pool, [[raw(1), raw(2)]])
        assert reader.list_transactions(TransactionFilter(), limit=2).next_cursor is None

    def test_cursor_newest(self, pool):
        reader, conn = reader_with(pool, [[]])
        cur = transaction_cursor(row_to_transaction(raw(tx_id=9)), True)
        reader.list_transactions(TransactionFilter(), limit=5, cursor=cur)
        sql, params = conn.executed[0]
        assert "(t.ts, t.tx_id) < (%s, %s)" in sql
        assert params == [TS, 9, 6]

    def test_cursor_oldest(self, pool):
        reader, conn = reader_with(pool, [[]])
        cur = transaction_cursor(row_to_transaction(raw(tx_id=9)), False)
        reader.list_transactions(TransactionFilter(), limit=5, cursor=cur, newest_first=False)
        sql, _ = conn.executed[0]
        assert "(t.ts, t.tx_id) > (%s, %s)" in sql
        assert "ORDER BY t.ts ASC, t.tx_id ASC" in sql

    def test_bad_limit_and_cursor_rejected_before_db(self, pool):
        reader, conn = reader_with(pool)
        with pytest.raises(InvalidLedgerQuery):
            reader.list_transactions(TransactionFilter(), limit=0)
        with pytest.raises(InvalidLedgerQuery):
            reader.list_transactions(TransactionFilter(), limit=5, cursor="junk!")
        assert conn.executed == []

    def test_customer_filter_resolves_accounts_first(self, pool):
        reader, conn = reader_with(pool, [[(70,), (71,)], [raw(s_cust=7)]])
        page = reader.list_transactions(TransactionFilter(customer_id=7), limit=5)
        assert conn.executed[0] == ("SELECT account_id FROM accounts WHERE customer_id = %s", (7,))
        assert conn.executed[1][1][:2] == [[70, 71], [70, 71]]
        assert page.items[0].customer_id == 7

    def test_customer_with_no_accounts_is_empty_without_main_query(self, pool):
        reader, conn = reader_with(pool, [[]])
        page = reader.list_transactions(TransactionFilter(customer_id=7), limit=5)
        assert (page.items, page.next_cursor) == ([], None)
        assert len(conn.executed) == 1

    def test_search_resolves_account_or_customer(self, pool):
        reader, conn = reader_with(pool, [[(30,)], []])
        reader.list_transactions(TransactionFilter(search_id=30), limit=5)
        assert conn.executed[0] == (
            "SELECT account_id FROM accounts WHERE account_id = %s OR customer_id = %s",
            (30, 30),
        )
        assert conn.executed[1][1][:3] == [30, [30], [30]]

    def test_focus_customer_passed_to_mapping(self, pool):
        reader, _ = reader_with(pool, [[(22,)], [raw(s_int=True, d_int=True, s_cust=100, d_cust=200)]])
        page = reader.list_transactions(TransactionFilter(customer_id=200), limit=5)
        assert page.items[0].customer_id == 200


MIDNIGHT = datetime(2024, 5, 1, tzinfo=UTC)


class TestRollupRouting:
    @pytest.mark.parametrize(
        "flt",
        [
            TransactionFilter(),
            TransactionFilter(start=MIDNIGHT, end=MIDNIGHT + timedelta(days=31)),
            TransactionFilter(channels=("ach",), direction="internal", cross_border=False),
            # 2024-05-01 05:30+05:30 is UTC midnight
            TransactionFilter(start=MIDNIGHT.astimezone(timezone(timedelta(hours=5, minutes=30)))),
        ],
    )
    def test_eligible(self, flt):
        assert ledger_repo.rollup_eligible(flt)

    @pytest.mark.parametrize(
        "flt",
        [
            TransactionFilter(min_amount_cents=1),
            TransactionFilter(max_amount_cents=1),
            TransactionFilter(customer_id=1),
            TransactionFilter(search_id=1),
            TransactionFilter(start=MIDNIGHT + timedelta(microseconds=1)),
            TransactionFilter(end=MIDNIGHT + timedelta(seconds=1)),
            TransactionFilter(start=MIDNIGHT + timedelta(minutes=1)),
            TransactionFilter(end=MIDNIGHT + timedelta(hours=1)),
            # midnight in UTC-5 is 05:00 UTC: not a whole UTC day
            TransactionFilter(start=datetime(2024, 5, 1, tzinfo=timezone(timedelta(hours=-5)))),
        ],
    )
    def test_not_eligible(self, flt):
        assert not ledger_repo.rollup_eligible(flt)

    def test_rollup_where(self):
        flt = TransactionFilter(
            start=MIDNIGHT, end=MIDNIGHT + timedelta(days=2), channels=("ach", "p2p"),
            direction="inbound", cross_border=False,
        )  # fmt: skip
        clauses, params = ledger_repo.rollup_where(flt)
        assert clauses == [
            "r.day >= %s", "r.day < %s", "r.channel = ANY(%s)", "r.direction = %s", "r.cross_border = %s",
        ]  # fmt: skip
        assert params == [date(2024, 5, 1), date(2024, 5, 3), ["ach", "p2p"], "inbound", False]

    def test_rollup_where_converts_to_utc_day(self):
        ist = MIDNIGHT.astimezone(timezone(timedelta(hours=5, minutes=30)))  # local date 2024-05-01, 05:30
        prev = (MIDNIGHT - timedelta(days=1)).astimezone(timezone(timedelta(hours=-5)))  # local 2024-04-29 19:00
        assert ledger_repo.rollup_where(TransactionFilter(start=ist))[1] == [date(2024, 5, 1)]
        assert ledger_repo.rollup_where(TransactionFilter(end=prev))[1] == [date(2024, 4, 30)]

    def test_rollup_where_empty(self):
        assert ledger_repo.rollup_where(TransactionFilter()) == ([], [])


class TestSummarizeTransactions:
    def test_ledger_path(self, pool):
        first, last = TS, TS + timedelta(days=3)
        reader, conn = reader_with(pool, [[(4, Decimal(1000), 1, Decimal(300), first, last)]])
        s = reader.summarize_transactions(TransactionFilter(direction="outbound", min_amount_cents=1))
        assert (s.count, s.volume_cents, s.cross_border_count, s.cross_border_volume_cents) == (4, 1000, 1, 300)
        assert (s.first_ts, s.last_ts) == (first, last)
        assert "WHERE s.is_internal AND NOT d.is_internal" in conn.executed[0][0]
        assert "tx_daily_rollup" not in conn.executed[0][0]

    def test_rollup_path(self, pool):
        rows = [(Decimal(7), Decimal(900), Decimal(2), Decimal(50), TS, TS)]
        reader, conn = reader_with(pool, [rows])
        s = reader.summarize_transactions(TransactionFilter(direction="inbound", start=MIDNIGHT))
        assert (s.count, s.volume_cents, s.cross_border_count, s.cross_border_volume_cents) == (7, 900, 2, 50)
        assert all(type(v) is int for v in (s.count, s.volume_cents, s.cross_border_count))
        assert type(s.cross_border_volume_cents) is int
        sql, params = conn.executed[0]
        assert "FROM tx_daily_rollup r" in sql and "WHERE r.day >= %s AND r.direction = %s" in sql
        assert params == [date(2024, 5, 1), "inbound"]
        assert len(conn.executed) == 1

    def test_empty_summary(self, pool):
        reader, _ = reader_with(pool, [[(0, 0, 0, 0, None, None)]])
        s = reader.summarize_transactions(TransactionFilter())
        assert (s.count, s.first_ts, s.last_ts) == (0, None, None)

    def test_customer_without_accounts(self, pool):
        reader, conn = reader_with(pool, [[]])
        assert reader.summarize_transactions(TransactionFilter(customer_id=1)).count == 0
        assert len(conn.executed) == 1


def craw(cid, tier="high", last=TS):
    return (cid, "individual", "retail", None, "mid", date(2020, 1, 1), None, 4, tier, 2, 30, last)


class TestCustomers:
    def test_page_and_cursor(self, pool):
        reader, conn = reader_with(pool, [[craw(1), craw(2, "medium", None), craw(3, "low")]])
        page = reader.list_customers(CustomerFilter(), limit=2)
        assert [c.customer_id for c in page.items] == [1, 2]
        assert page.items[0].last_tx_ts == TS and page.items[1].last_tx_ts is None
        assert (page.items[0].account_count, page.items[0].tx_count) == (2, 30)
        assert page.next_cursor == customer_cursor(page.items[1])
        sql, params = conn.executed[0]
        assert params == [3]
        # activity from the rollup, not a per-customer scan of transactions
        assert "LEFT JOIN customer_activity x" in sql and "coalesce(x.tx_count, 0)" in sql
        assert "FROM transactions" not in sql

    def test_no_cursor_on_last_page(self, pool):
        reader, _ = reader_with(pool, [[craw(1)]])
        assert reader.list_customers(CustomerFilter(), limit=2).next_cursor is None

    def test_filters_and_cursor_params(self, pool):
        reader, conn = reader_with(pool, [[]])
        cur = encode_cursor(2, 50)  # (risk_rank medium, customer_id 50)
        reader.list_customers(CustomerFilter(customer_types=("msb",), risk_tiers=("high",), search_id=5), 10, cur)
        sql, params = conn.executed[0]
        assert "c.customer_type = ANY(%s)" in sql and "c.risk_tier = ANY(%s)" in sql
        assert "(c.risk_rank < %s OR (c.risk_rank = %s AND c.customer_id > %s))" in sql
        assert params == [["msb"], ["high"], 5, 5, 2, 2, 50, 11]

    def test_bad_limit(self, pool):
        reader, _ = reader_with(pool)
        with pytest.raises(InvalidLedgerQuery):
            reader.list_customers(CustomerFilter(), limit=500)

    def test_summary_groups(self, pool):
        rows = [("high", "individual", 3), ("high", "corporate", 2), ("low", "individual", 10)]
        reader, conn = reader_with(pool, [rows])
        s = reader.summarize_customers(CustomerFilter(risk_tiers=("high", "low")))
        assert s.count == 15
        assert s.by_risk_tier == {"high": 5, "low": 10}
        assert s.by_type == {"individual": 13, "corporate": 2}
        assert conn.executed[0][1] == [["high", "low"]]


class TestScopeFilters:
    def test_unit_and_country_clauses(self):
        clauses, params = transaction_where(
            TransactionFilter(customer_type="corporate", country="US"), None, None
        )
        assert clauses == [
            "(CASE WHEN s.is_internal THEN s.customer_id ELSE d.customer_id END)"
            " IN (SELECT customer_id FROM customers WHERE customer_type = %s)",
            "(CASE WHEN s.is_internal THEN s.country ELSE d.country END) = %s",
        ]
        assert params == ["corporate", "US"]

    @pytest.mark.parametrize("flt", [TransactionFilter(customer_type="msb"), TransactionFilter(country="US")])
    def test_scope_skips_the_rollup(self, flt):
        # the rollup has no customer type or owner country column
        assert not ledger_repo.rollup_eligible(flt)

    def test_customer_country_clause(self):
        clauses, params = ledger_repo.PostgresLedgerReader._customer_where(CustomerFilter(country="US"))
        assert clauses == [
            "EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.country = %s)"
        ]
        assert params == ["US"]
