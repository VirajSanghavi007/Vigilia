from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import Mock

import psycopg2
import pytest
from neo4j.exceptions import ServiceUnavailable

from vigilia.domain.graph.query import GraphUnavailable
from vigilia.infra.graph import ledger_sync as sync

START = datetime(2025, 1, 1, tzinfo=UTC)
END = datetime(2025, 1, 4, tzinfo=UTC)
RAW = (1, START, 10, 20, 100, None, 123, "USD", "wire")
HEAD = dict(generation="db:1", upper_id=3, latest="2025-01-03T00:00:00.000000+00:00", shards=1)


@pytest.fixture
def clients(monkeypatch):
    conn, session = Mock(), Mock()
    cur = Mock()
    conn.cursor.return_value = nullcontext(cur)
    cur.__iter__ = lambda _: iter([RAW])
    driver = Mock()
    driver.session.return_value = nullcontext(session)
    snapshot = Mock(return_value=nullcontext(conn))
    monkeypatch.setattr(sync, "_snapshot", snapshot)
    monkeypatch.setattr(sync, "GraphDatabase", Mock(driver=Mock(return_value=driver)))
    return sync.MemgraphLedger("dsn", "uri", prefix="Unit_"), conn, cur, session, snapshot, driver


def test_checkpoint_uses_ledger_utc_day_and_replays_on_backfill_or_widening(monkeypatch):
    monkeypatch.setattr(sync, "_head", Mock(return_value=HEAD))
    count = Mock(return_value=3)
    monkeypatch.setattr(sync, "_count", count)
    state, reset = sync._checkpoint(Mock(), None, 2)
    assert (state.start, state.end, reset) == (sync._iso(datetime(2025, 1, 2, tzinfo=UTC)), sync._iso(END), False)
    old = sync.Checkpoint(**{**vars(state), "last_id": 2})
    assert sync._checkpoint(Mock(), old, 2)[0].last_id == 2
    assert sync._checkpoint(Mock(), old, 3)[0].last_id is None
    count.return_value = 4
    assert sync._checkpoint(Mock(), old, 2)[0].last_id is None
    old_generation = sync.Checkpoint(**{**vars(old), "generation": "db:0"})
    rebuilt, reset = sync._checkpoint(Mock(), old_generation, 2)
    assert (rebuilt.last_id, rebuilt.ready, reset, rebuilt.reset_pending) == (None, False, True, True)


def test_stream_fetches_at_most_50000_and_writes_before_publishing(clients, monkeypatch):
    graph, conn, cur, session, snapshot, _ = clients
    monkeypatch.setattr(sync, "_head", Mock(return_value=HEAD))
    monkeypatch.setattr(sync, "_count", lambda _, start, upper: int(start is not None and upper is not None))
    cur.fetchmany.side_effect = [[RAW], []]
    session.execute_read.return_value = None
    session.run.return_value.single.return_value = [0]
    actions = []
    session.execute_write.side_effect = lambda fn, arg: actions.append((fn, arg))
    updates = []
    report = graph.run(3, updates.append)
    snapshot.assert_called_once_with("dsn", lock=True)
    conn.cursor.assert_called_with(name="ledger_graph_sync")
    assert "ORDER BY t.tx_id" in cur.execute.call_args.args[0]
    assert [call.args for call in cur.fetchmany.call_args_list] == [(50_000,), (50_000,)]
    assert actions[0][1]["ready"] is False
    assert actions[1] == (graph._write, [sync._transfer(RAW)])
    assert actions[2] == (graph._save, {"ready": True})
    assert report.last_id == 1
    assert updates[0].startswith("1/1 (100%)")


def test_write_uses_namespace_and_advances_watermark_in_same_transaction(clients):
    graph, *_ = clients
    tx = Mock()
    graph._write(tx, [sync._transfer(RAW)])
    create, transfer, save = tx.run.call_args_list
    assert "MERGE (a:Unit_Account" in create.args[0]
    assert create.kwargs["accounts"] == [{"id": 10, "customer": 100}, {"id": 20, "customer": None}]
    assert "MERGE (s)-[r:Unit_TRANSFER {id: row.tx_id}]" in transfer.args[0]
    assert save.kwargs == {"state": {"last_id": 1}}


def test_hot_filter_and_projection_are_consistent_with_cold(clients, monkeypatch):
    graph, _, cur, session, _, _ = clients
    monkeypatch.setattr(sync, "_head", Mock(return_value=HEAD))
    tx = Mock()
    checkpoint = dict(**HEAD, start=sync._iso(START), end=sync._iso(END), ready=True)
    record = Mock()
    record.values.return_value = list(sync._transfer(RAW))
    tx.run.side_effect = [Mock(single=Mock(return_value=[checkpoint])), [record]]
    session.execute_read.side_effect = lambda fn, *args: fn(tx, *args)
    hot = graph.transfers(START, END, 1)
    assert hot.tier == "hot"
    assert tx.run.call_args.kwargs == {"start": sync._iso(START), "end": sync._iso(END), "limit": 1}
    session.execute_read.side_effect = ServiceUnavailable
    cold = graph.transfers(START, END, 1)
    assert cold.tier == "cold"
    assert cold.graph == hot.graph
    assert cur.execute.call_args.args[1] == (START, END, 1)
    assert [node.id for node in cold.graph.nodes] == ["account:10", "customer:100", "account:20"]
    assert [edge.id for edge in cold.graph.edges] == ["owns:10", "transfer:1"]


def test_validation_and_postgres_availability(clients):
    graph, _, _, _, snapshot, driver = clients
    with pytest.raises(ValueError, match="prefix"):
        sync.MemgraphLedger("dsn", "uri", prefix="unsafe-name")
    with pytest.raises(ValueError, match="days"):
        graph.run(0, list().append)
    snapshot.side_effect = psycopg2.OperationalError
    with pytest.raises(GraphUnavailable, match="Postgres"):
        graph.transfers(START, END, 10)
    graph.close()
    driver.close.assert_called_once()
