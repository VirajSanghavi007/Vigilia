from contextlib import closing
from datetime import UTC, date, datetime
from uuid import uuid4

import psycopg2
import pytest
from neo4j import GraphDatabase
from neo4j.exceptions import DriverError, Neo4jError
from psycopg2.extensions import make_dsn

from vigilia.infra.db.config import database_url
from vigilia.infra.graph import ledger_sync
from vigilia.infra.graph.ledger_sync import MemgraphLedger

URI = "bolt://127.0.0.1:7687"


@pytest.fixture
def postgres_available():
    url = database_url()
    try:
        conn = psycopg2.connect(url, connect_timeout=3)
    except psycopg2.OperationalError:
        pytest.skip("Postgres is not reachable")
    schema = f"ledger_graph_{uuid4().hex}"
    with closing(conn):
        with conn, conn.cursor() as cur:
            cur.execute(f"CREATE SCHEMA {schema}")
        try:
            dsn = make_dsn(url, options=f"-c search_path={schema}")
            with closing(psycopg2.connect(dsn)) as test_conn, test_conn, test_conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE accounts (account_id bigint PRIMARY KEY, customer_id bigint);
                    CREATE TABLE transactions (
                        tx_id bigint PRIMARY KEY, ts timestamptz NOT NULL, src_account_id bigint,
                        dst_account_id bigint, amount_cents bigint, currency char(3), channel text
                    );
                    CREATE TABLE ledger_loads (shard text PRIMARY KEY);
                    INSERT INTO accounts VALUES (1, 10), (2, NULL), (3, 30), (4, 40), (5, 50);
                    INSERT INTO transactions VALUES
                        (1, '2025-01-01', 1, 2, 100, 'USD', 'wire'),
                        (3, '2025-01-02', 3, 2, 300, 'USD', 'wire'),
                        (5, '2025-01-03', 3, 4, 500, 'USD', 'ach'),
                        (7, '2024-12-31', 5, 4, 700, 'USD', 'ach');
                """)
            yield dsn
        finally:
            with conn, conn.cursor() as cur:
                cur.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def memgraph_available():
    with GraphDatabase.driver(URI, connection_timeout=3) as driver:
        try:
            driver.verify_connectivity()
        except (DriverError, Neo4jError):
            pytest.skip("Memgraph is not reachable")
        prefix = f"G{uuid4().hex}_"
        try:
            yield prefix, driver
        finally:
            with driver.session() as session:
                for label in ("Account", "Customer", "LedgerSync"):
                    session.run(f"MATCH (n:{prefix}{label}) DETACH DELETE n").consume()
                for index in ("Account(id)", "Customer(id)", "LedgerSync(id)", "Account", "Customer"):
                    session.run(f"DROP INDEX ON :{prefix}{index}").consume()
                session.run(f"DROP EDGE INDEX ON :{prefix}TRANSFER(ts)").consume()


def test_sync_resume_evict_and_route(postgres_available, memgraph_available, monkeypatch):
    dsn = postgres_available
    prefix, driver = memgraph_available
    monkeypatch.setattr(ledger_sync, "WRITE_SIZE", 1)

    def interrupted(_):
        raise RuntimeError("interrupted")

    with closing(MemgraphLedger(dsn, URI, prefix=prefix)) as store:
        start = datetime(2025, 1, 1, tzinfo=UTC)
        middle = datetime(2025, 1, 2, tzinfo=UTC)
        end = datetime(2025, 1, 4, tzinfo=UTC)
        cold = store.transfers(start, end, 200)
        assert cold.tier == "cold"
        with pytest.raises(RuntimeError, match="interrupted"):
            store.run(3, interrupted)
        assert store.transfers(start, end, 200) == cold

    with closing(MemgraphLedger(dsn, URI, prefix=prefix)) as store:
        updates = []
        resumed = store.run(3, updates.append)
        assert (resumed.transferred, resumed.last_id, resumed.hot_start) == (2, 5, date(2025, 1, 1))
        assert "2/2 (100%)" in updates[-1]
        hot = store.transfers(start, end, 200)
        assert hot.tier == "hot"
        assert hot.graph == cold.graph
        assert [row[0] for row in hot.graph.rows] == [5, 3, 1]
        assert store.run(3, updates.append).transferred == 0

        with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO transactions VALUES (2, '2025-01-03', 4, 2, 200, 'USD', 'wire');
                INSERT INTO ledger_loads VALUES ('backfill');
            """)
        assert store.transfers(middle, end, 200).tier == "cold"
        shortened = store.run(2, updates.append)
        assert (shortened.transferred, shortened.evicted) == (3, 1)
        with driver.session() as session:
            assert session.run(f"MATCH (a:{prefix}Account) RETURN a.id ORDER BY a.id").value() == [2, 3, 4]
            assert session.run(f"MATCH (c:{prefix}Customer) RETURN c.id ORDER BY c.id").value() == [30, 40]
            assert session.run(
                f"MATCH ()-[r:{prefix}TRANSFER]->() RETURN r.id ORDER BY r.id"
            ).value() == [2, 3, 5]
        mixed = store.transfers(start, end, 200)
        assert mixed.tier == "cold"
        assert [row[0] for row in mixed.graph.rows] == [5, 2, 3, 1]
        assert store.transfers(middle, end, 1).graph.rows[0][0] == 5
        assert store.run(3, updates.append).transferred == 4
        assert store.transfers(start, end, 200).graph == mixed.graph


def test_replace_ledger_reuses_ids_without_leaving_stale_edges(postgres_available, memgraph_available):
    dsn = postgres_available
    prefix, _ = memgraph_available
    with closing(MemgraphLedger(dsn, URI, prefix=prefix)) as store:
        store.run(3, list().append)
        with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
            cur.execute("""
                TRUNCATE transactions;
                INSERT INTO transactions VALUES (5, '2025-01-03', 4, 3, 999, 'USD', 'ach');
            """)
        report = store.run(3, list().append)
        assert (report.transferred, report.evicted, report.last_id) == (1, 3, 5)
        start = datetime(2025, 1, 3, tzinfo=UTC)
        end = datetime(2025, 1, 4, tzinfo=UTC)
        result = store.transfers(start, end, 200)
        assert result.tier == "hot"
        assert [row[2:5] for row in result.graph.rows] == [[4, 3, 999]]
