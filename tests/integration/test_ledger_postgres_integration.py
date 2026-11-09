"""Integration tests: migrations, loader, rollups, PostgresLedgerReader and
the /v1 ledger API against a real Postgres.

Requires `docker compose up -d postgres` locally (CI starts a postgres:16
container). An unreachable server fails loudly, never skips: a skip would
let the suite pass without exercising any SQL.

Each test module run gets its own throwaway databases named after the
configured one (`vigilia` -> `vigilia_test_<worker>_load` / `_read`), dropped
and recreated, so the dev ledger is never touched and xdist workers never
share state.

The dataset is eight hand-written transactions chosen to hit the edge cases:
an internal transfer between two accounts of one customer (counts once in
customer_activity), two transactions in different shards sharing one
rollup key (accumulation across shards), two transactions with equal
timestamps (tx_id tiebreak in keyset paging), and negative IDs.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg2
import psycopg2.errors
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from psycopg2 import sql

from vigilia.api.main import app
from vigilia.domain.ledger import CustomerFilter, TransactionFilter
from vigilia.infra.db import PostgresLedgerReader, get_ledger_reader
from vigilia.infra.db.config import database_url
from vigilia.infra.db.ledger_repo import rollup_eligible
from vigilia.infra.db.loader import DatasetMismatch, load
from vigilia.infra.db.migrate import downgrade_to, upgrade_to_head

WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")


def _with_db(url: str, db: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path="/" + db))


def _base_db(url: str) -> str:
    return urlsplit(url).path.lstrip("/") or "postgres"


def fresh_database(suffix: str) -> str:
    """Drop and recreate a scratch database; return its URL."""
    url = database_url()
    name = f"{_base_db(url)}_test_{WORKER}_{suffix}"
    admin = psycopg2.connect(url, connect_timeout=5)
    admin.autocommit = True
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    finally:
        admin.close()
    return _with_db(url, name)


@pytest.fixture(scope="module")
def postgres_available() -> bool:
    try:
        psycopg2.connect(database_url(), connect_timeout=5).close()
        return True
    except psycopg2.OperationalError:
        return False


@pytest.fixture(scope="module")
def require_postgres(postgres_available):
    if not postgres_available:
        pytest.fail(
            f"Postgres not reachable at {urlsplit(database_url()).hostname}:{urlsplit(database_url()).port}. "
            "Start it with `docker compose up -d postgres` before running integration tests."
        )


# ---------- tiny dataset ----------


def _ts(month: int, day: int, hour: int) -> datetime:
    return datetime(2026, month, day, hour, tzinfo=UTC)


CUSTOMERS = [
    # id, type, tier
    (1, "individual", "low"),
    (2, "corporate", "high"),
    (3, "msb", "medium"),
    (4, "individual", "high"),  # has an account, never transacts
    (-42, "individual", "low"),
]
ACCOUNTS = [
    # id, customer, internal, type, country
    (101, 1, True, "checking", "US"),
    (102, 1, True, "savings", "US"),
    (201, 2, True, "business", "US"),
    (301, 3, True, "business", "US"),
    (401, 4, True, "checking", "US"),
    (-4201, -42, True, "checking", "US"),
    (901, None, False, "external_bank", "US"),
    (902, None, False, "external_bank", "MX"),
    (903, None, False, "external_bank", "GB"),
]
SHARD_1 = [
    # id, ts, src, dst, cents, channel
    (1, _ts(1, 5, 10), 101, 901, 1_000, "card"),  # outbound, domestic
    (2, _ts(1, 6, 11), 902, 201, 50_000, "wire_international"),  # inbound MX -> US
    (3, _ts(1, 7, 12), 101, 102, 2_000, "internal_transfer"),  # C1 to C1: counts once
    (4, _ts(1, 31, 9), 301, 201, 3_000, "ach"),  # internal C3 -> C2
]
SHARD_2 = [
    (5, _ts(1, 31, 18), 301, 201, 4_000, "ach"),  # same rollup key as tx 4
    (6, _ts(2, 3, 8), 102, 903, 7_000, "wire_international"),  # outbound US -> GB
    (7, _ts(2, 10, 12), 901, -4201, 500, "p2p"),  # equal ts with -8
    (-8, _ts(2, 10, 12), 901, 101, 600, "p2p"),
]
ALL_TX = SHARD_1 + SHARD_2
TS = {t[0]: t[1] for t in ALL_TX}


def _write_shard(path: Path, rows) -> None:
    ids, ts, src, dst, cents, channel = zip(*rows, strict=True)
    pq.write_table(
        pa.table({
            "tx_id": pa.array(ids, pa.int64()),
            "ts": pa.array(ts, pa.timestamp("us", tz="UTC")),
            "src_account_id": pa.array(src, pa.int64()),
            "dst_account_id": pa.array(dst, pa.int64()),
            "amount_cents": pa.array(cents, pa.int64()),
            "currency": pa.array(["USD"] * len(rows)),
            "channel": pa.array(channel).dictionary_encode(),
        }),
        path,
    )  # fmt: skip


def write_dataset(root: Path, shards: list[tuple[str, list]], seed: int = 7) -> Path:
    root.mkdir(parents=True)
    (root / "manifest.json").write_text(
        json.dumps({"config_fingerprint": "tiny", "seed": seed, "generator_version": "test"})
    )
    n = len(CUSTOMERS)
    ids, types, tiers = zip(*CUSTOMERS, strict=True)
    pq.write_table(
        pa.table({
            "customer_id": pa.array(ids, pa.int64()),
            "customer_type": pa.array(types).dictionary_encode(),
            "business_unit": pa.array(["retail"] * n),
            "industry": pa.array([None] * n, pa.string()),
            "income_band": pa.array(["band_2"] * n),
            "onboard_date": pa.array([datetime(2024, 1, 2)] * n, pa.timestamp("us")),
            "close_date": pa.array([None] * n, pa.timestamp("us")),
            "home_branch": pa.array([1] * n, pa.int32()),
            "risk_tier": pa.array(tiers).dictionary_encode(),
        }),
        root / "customers.parquet",
    )  # fmt: skip
    a_ids, a_cust, a_int, a_type, a_country = zip(*ACCOUNTS, strict=True)
    pq.write_table(
        pa.table({
            "account_id": pa.array(a_ids, pa.int64()),
            "customer_id": pa.array(a_cust, pa.int64()),
            "is_internal": pa.array(a_int),
            "account_type": pa.array(a_type),
            "country": pa.array(a_country),
            "opened_date": pa.array([date(2024, 1, 3) if i else None for i in a_int], pa.date32()),
        }),
        root / "accounts.parquet",
    )  # fmt: skip
    (root / "transactions").mkdir()
    for name, rows in shards:
        _write_shard(root / "transactions" / name, rows)
    return root


FULL = [("2026-01.parquet", SHARD_1), ("2026-02.parquet", SHARD_2)]

# Independent restatement of what the rollups must hold, computed from the
# ledger itself (not imported from rollups.py or the migration).
DAILY_TRUTH = """
SELECT (t.ts AT TIME ZONE 'UTC')::date, t.channel,
       CASE WHEN s.is_internal AND d.is_internal THEN 'internal'
            WHEN s.is_internal THEN 'outbound' ELSE 'inbound' END,
       s.country <> d.country, count(*)::bigint, sum(t.amount_cents)::bigint, min(t.ts), max(t.ts)
FROM transactions t JOIN accounts s ON s.account_id = t.src_account_id
JOIN accounts d ON d.account_id = t.dst_account_id GROUP BY 1, 2, 3, 4
"""
ACTIVITY_TRUTH = """
SELECT c.customer_id, count(DISTINCT t.tx_id)::bigint, max(t.ts)
FROM customers c JOIN accounts a ON a.customer_id = c.customer_id
JOIN transactions t ON a.account_id IN (t.src_account_id, t.dst_account_id)
GROUP BY c.customer_id
"""
DAILY_TABLE = (
    "SELECT day, channel, direction, cross_border, tx_count, volume_cents, first_ts, last_ts FROM tx_daily_rollup"
)
ACTIVITY_TABLE = "SELECT customer_id, tx_count, last_tx_ts FROM customer_activity"


def query(url: str, q: str, params=None) -> list[tuple]:
    conn = psycopg2.connect(url, connect_timeout=5)
    try:
        with conn, conn.cursor() as cur:
            cur.execute(q, params)
            return cur.fetchall() if cur.description else []
    finally:
        conn.close()


def assert_rollups_match_ledger(url: str) -> None:
    for table, truth in ((DAILY_TABLE, DAILY_TRUTH), (ACTIVITY_TABLE, ACTIVITY_TRUTH)):
        assert query(url, f"({table}) EXCEPT ({truth})") == [], table
        assert query(url, f"({truth}) EXCEPT ({table})") == [], table


def quiet(_msg: str) -> None:
    pass


# ---------- migrations + loader (each test gets a fresh database) ----------


@pytest.fixture
def load_db(require_postgres) -> str:
    return fresh_database("load")


def _tables(url: str) -> set[str]:
    rows = query(url, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    return {r[0] for r in rows}


LEDGER = {"customers", "accounts", "transactions", "ledger_loads", "tx_daily_rollup", "customer_activity"}


def test_migrations_upgrade_downgrade_upgrade(load_db):
    upgrade_to_head(load_db)
    assert LEDGER <= _tables(load_db)
    downgrade_to("base", load_db)
    assert not LEDGER & _tables(load_db)
    upgrade_to_head(load_db)
    assert LEDGER <= _tables(load_db)


def test_load_counts_and_rollups(load_db, tmp_path):
    result = load(write_dataset(tmp_path / "d", FULL), url=load_db, workers=2, log=quiet)
    assert result["dataset"] == "tiny-seed7"
    assert result["transaction_rows_loaded"] == 8
    assert query(load_db, "SELECT count(*) FROM customers")[0][0] == 5
    assert query(load_db, "SELECT count(*) FROM accounts")[0][0] == 9
    assert query(load_db, "SELECT count(*) FROM transactions")[0][0] == 8
    assert_rollups_match_ledger(load_db)
    # Spelled out, so a wrong truth query cannot hide a wrong rollup.
    activity = {r[0]: r[1] for r in query(load_db, ACTIVITY_TABLE)}
    assert activity == {1: 4, 2: 3, 3: 2, -42: 1}
    assert query(
        load_db, "SELECT tx_count, volume_cents FROM tx_daily_rollup WHERE day = '2026-01-31' AND channel = 'ach'"
    ) == [(2, 7_000)]
    assert query(load_db, "SELECT count(*), sum(tx_count) FROM tx_daily_rollup WHERE cross_border") == [(2, 2)]
    assert query(load_db, "SELECT relname FROM pg_stat_user_tables WHERE relname = 'transactions' AND last_vacuum IS NOT NULL")


def test_load_resumes_shard_by_shard(load_db, tmp_path):
    # The later month first: parallel workers can commit shards in any order,
    # so the rollups must not assume time order (last_tx_ts, first_ts).
    half = write_dataset(tmp_path / "half", [FULL[1]])
    full = write_dataset(tmp_path / "full", FULL)
    assert load(half, url=load_db, workers=2, log=quiet)["transaction_rows_loaded"] == len(SHARD_2)
    assert_rollups_match_ledger(load_db)
    logs: list[str] = []
    assert load(full, url=load_db, workers=2, log=logs.append)["transaction_rows_loaded"] == 4
    assert any("customers + accounts already loaded" in m for m in logs)
    assert any("1 of 2 transaction shards already loaded" in m for m in logs)
    assert query(load_db, "SELECT count(*) FROM transactions")[0][0] == 8
    assert_rollups_match_ledger(load_db)
    assert load(full, url=load_db, workers=2, log=quiet)["transaction_rows_loaded"] == 0
    assert query(load_db, "SELECT sum(tx_count) FROM customer_activity WHERE customer_id = 2")[0][0] == 3


def test_other_dataset_is_refused_until_replace(load_db, tmp_path):
    load(write_dataset(tmp_path / "a", FULL), url=load_db, workers=2, log=quiet)
    other = write_dataset(tmp_path / "b", [FULL[0]], seed=8)
    with pytest.raises(DatasetMismatch, match="tiny-seed7"):
        load(other, url=load_db, workers=2, log=quiet)
    assert query(load_db, "SELECT count(*) FROM transactions")[0][0] == 8
    load(other, url=load_db, replace=True, workers=2, log=quiet)
    assert query(load_db, "SELECT DISTINCT dataset FROM ledger_loads") == [("tiny-seed8",)]
    assert query(load_db, "SELECT count(*) FROM transactions")[0][0] == 4
    assert_rollups_match_ledger(load_db)


def test_replace_reloads_the_same_dataset(load_db, tmp_path):
    # --replace must wipe even when the dataset matches; otherwise every shard
    # counts as "already loaded" and a regenerated dataset is silently ignored.
    load(write_dataset(tmp_path / "a", FULL), url=load_db, workers=2, log=quiet)
    regenerated = write_dataset(tmp_path / "b", [FULL[0]])  # same identity, tiny-seed7
    assert load(regenerated, url=load_db, replace=True, workers=2, log=quiet)["transaction_rows_loaded"] == 4
    assert query(load_db, "SELECT count(*) FROM transactions")[0][0] == 4
    assert_rollups_match_ledger(load_db)


def test_rollup_migration_backfills_an_existing_ledger(load_db, tmp_path):
    # 0002 on a ledger that already holds data (how it ran on dev-7): the
    # backfill, not the loader, must produce rollups that match the ledger.
    load(write_dataset(tmp_path / "d", FULL), url=load_db, workers=2, log=quiet)
    downgrade_to("0001", load_db)
    assert not _tables(load_db) & {"tx_daily_rollup", "customer_activity"}
    upgrade_to_head(load_db)
    assert_rollups_match_ledger(load_db)
    assert {r[0]: r[1] for r in query(load_db, ACTIVITY_TABLE)} == {1: 4, 2: 3, 3: 2, -42: 1}


def test_transactions_are_append_only(load_db, tmp_path):
    load(write_dataset(tmp_path / "d", FULL), url=load_db, workers=2, log=quiet)
    for stmt in ("UPDATE transactions SET amount_cents = 1 WHERE tx_id = 1", "DELETE FROM transactions WHERE tx_id = 1"):
        with pytest.raises(psycopg2.errors.RaiseException, match="append-only event log"):
            query(load_db, stmt)
    assert query(load_db, "SELECT amount_cents FROM transactions WHERE tx_id = 1") == [(1_000,)]


# ---------- reader + API (one loaded database for the module) ----------


@pytest.fixture(scope="module")
def read_db(require_postgres, tmp_path_factory) -> str:
    url = fresh_database("read")
    load(write_dataset(tmp_path_factory.mktemp("ledger") / "d", FULL), url=url, workers=2, log=quiet)
    return url


@pytest.fixture(scope="module")
def reader(read_db):
    r = PostgresLedgerReader(read_db)
    yield r
    r.close()


def _all_tx(reader, flt=None, newest_first=True, limit=2) -> list[int]:
    flt = flt or TransactionFilter()
    ids, cursor = [], None
    while True:
        page = reader.list_transactions(flt, limit, cursor, newest_first)
        ids += [t.tx_id for t in page.items]
        if page.next_cursor is None:
            return ids
        cursor = page.next_cursor


class TestReaderTransactions:
    def test_keyset_paging_covers_every_row_in_both_orders(self, reader):
        expected = [t[0] for t in sorted(ALL_TX, key=lambda t: (t[1], t[0]))]
        assert _all_tx(reader, newest_first=False) == expected
        assert _all_tx(reader, newest_first=True) == expected[::-1]
        assert _all_tx(reader, newest_first=False, limit=200) == expected

    @pytest.mark.parametrize(
        ("flt", "ids"),
        [
            (TransactionFilter(direction="internal"), {3, 4, 5}),
            (TransactionFilter(direction="inbound"), {2, 7, -8}),
            (TransactionFilter(cross_border=True), {2, 6}),
            (TransactionFilter(cross_border=False), {1, 3, 4, 5, 7, -8}),
            (TransactionFilter(channels=("p2p", "card")), {1, 7, -8}),
            (TransactionFilter(min_amount_cents=3_000, max_amount_cents=7_000), {4, 5, 6}),
            (TransactionFilter(start=_ts(1, 31, 0), end=_ts(2, 1, 0)), {4, 5}),
            (TransactionFilter(customer_id=1), {1, 3, 6, -8}),
            (TransactionFilter(customer_id=4), set()),  # has an account, no transactions
            (TransactionFilter(customer_id=999), set()),  # no such customer
            (TransactionFilter(search_id=102), {3, 6}),  # an account
            (TransactionFilter(search_id=-42), {7}),  # a customer
            (TransactionFilter(search_id=5), {5}),  # a transaction
        ],
    )
    def test_filters(self, reader, flt, ids):
        assert set(_all_tx(reader, flt)) == ids
        s = reader.summarize_transactions(flt)
        assert s.count == len(ids)
        assert s.volume_cents == sum(t[4] for t in ALL_TX if t[0] in ids)

    def test_rows_are_shown_from_the_banks_side(self, reader):
        rows = {t.tx_id: t for t in reader.list_transactions(TransactionFilter(), 200).items}
        assert (rows[2].direction, rows[2].customer_id, rows[2].account_id, rows[2].counterparty_account_id) == (
            "inbound", 2, 201, 902,
        )  # fmt: skip
        assert (rows[2].origin_country, rows[2].destination_country, rows[2].cross_border) == ("MX", "US", True)
        assert (rows[6].direction, rows[6].customer_id, rows[6].counterparty_internal) == ("outbound", 1, False)
        assert rows[4].customer_id == 3  # internal: the sender's owner by default
        assert rows[-8].ts == TS[-8] and rows[-8].customer_type == "individual"

    def test_customer_focus_shows_received_internal_transfers_from_their_side(self, reader):
        rows = {t.tx_id: t for t in reader.list_transactions(TransactionFilter(customer_id=2), 200).items}
        assert (rows[4].customer_id, rows[4].account_id, rows[4].counterparty_account_id) == (2, 201, 301)
        assert rows[4].counterparty_internal is True

    @pytest.mark.parametrize(
        "flt",
        [
            TransactionFilter(),
            TransactionFilter(cross_border=True),
            TransactionFilter(channels=("ach",), direction="internal"),
            TransactionFilter(start=_ts(1, 31, 0), end=_ts(2, 4, 0)),
        ],
    )
    def test_rollup_and_ledger_summaries_agree(self, reader, flt):
        assert rollup_eligible(flt)
        forced = TransactionFilter(**{**flt.__dict__, "min_amount_cents": 0})
        assert not rollup_eligible(forced)
        assert reader.summarize_transactions(flt) == reader.summarize_transactions(forced)

    def test_whole_ledger_summary(self, reader):
        s = reader.summarize_transactions(TransactionFilter())
        assert (s.count, s.volume_cents, s.cross_border_count, s.cross_border_volume_cents) == (8, 68_100, 2, 57_000)
        assert (s.first_ts, s.last_ts) == (_ts(1, 5, 10), _ts(2, 10, 12))


class TestReaderCustomers:
    def test_risk_ordered_paging(self, reader):
        ids, cursor = [], None
        while True:
            page = reader.list_customers(CustomerFilter(), 2, cursor)
            ids += [c.customer_id for c in page.items]
            if not page.next_cursor:
                break
            cursor = page.next_cursor
        assert ids == [2, 4, 3, -42, 1]  # high, medium, low; id ascending within a tier

    def test_activity_and_accounts(self, reader):
        rows = {c.customer_id: c for c in reader.list_customers(CustomerFilter(), 200).items}
        assert (rows[1].account_count, rows[1].tx_count, rows[1].last_tx_ts) == (2, 4, _ts(2, 10, 12))
        assert (rows[4].account_count, rows[4].tx_count, rows[4].last_tx_ts) == (1, 0, None)
        assert (rows[1].onboard_date, rows[1].industry, rows[1].home_branch) == (date(2024, 1, 2), None, 1)

    @pytest.mark.parametrize(
        ("flt", "ids"),
        [
            (CustomerFilter(risk_tiers=("high",)), [2, 4]),
            (CustomerFilter(customer_types=("individual",)), [4, -42, 1]),
            (CustomerFilter(search_id=102), [1]),  # an account resolves to its owner
            (CustomerFilter(search_id=-42), [-42]),
            (CustomerFilter(search_id=903), []),  # external account: no customer
        ],
    )
    def test_filters(self, reader, flt, ids):
        assert [c.customer_id for c in reader.list_customers(flt, 200).items] == ids
        assert reader.summarize_customers(flt).count == len(ids)

    def test_summary(self, reader):
        s = reader.summarize_customers(CustomerFilter())
        assert (s.count, s.by_risk_tier, s.by_type) == (
            5, {"high": 2, "medium": 1, "low": 2}, {"individual": 3, "corporate": 1, "msb": 1},
        )  # fmt: skip


def test_reader_sessions_are_read_only(reader):
    with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction), reader._cursor() as cur:
        cur.execute("CREATE TABLE should_not_exist (x int)")
    # The connection went back to the pool cleanly and still works.
    assert reader.summarize_customers(CustomerFilter()).count == 5


def test_api_end_to_end(reader, signed_in):
    app.dependency_overrides[get_ledger_reader] = lambda: reader
    try:
        with TestClient(app) as client:
            first = client.get("/v1/transactions", params={"limit": 3}).json()
            assert [t["tx_id"] for t in first["items"]] == ["7", "-8", "6"]
            assert first["items"][0]["ts"].startswith("2026-02-10T12:00:00")
            second = client.get("/v1/transactions", params={"limit": 3, "cursor": first["next_cursor"]}).json()
            assert [t["tx_id"] for t in second["items"]] == ["5", "4", "3"]
            # A cursor from one sort order is refused in the other.
            r = client.get("/v1/transactions", params={"order": "oldest", "cursor": first["next_cursor"]})
            assert (r.status_code, r.json()["detail"]) == (400, "Page cursor belongs to the other sort order")
            s = client.get("/v1/transactions/summary", params={"customer_id": "1"}).json()
            assert (s["count"], s["volume_cents"]) == (4, 10_600)
            c = client.get("/v1/customers", params={"risk_tier": "high"}).json()
            assert [x["customer_id"] for x in c["items"]] == ["2", "4"]
            assert client.get("/v1/customers/summary").json()["count"] == 5
    finally:
        app.dependency_overrides.clear()
