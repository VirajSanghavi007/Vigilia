import re
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from time import monotonic
from typing import NamedTuple

import psycopg2
from neo4j import GraphDatabase
from neo4j.exceptions import DriverError, Neo4jError

from vigilia.domain.graph.ledger import SyncResult, TransferGraph
from vigilia.domain.graph.query import GraphEdge, GraphNode, GraphUnavailable, QueryResult

BATCH_SIZE = 50_000
WRITE_SIZE = 2_000
SYNC_LOCK = 928001708

_HEAD = """
SELECT (SELECT max(tx_id) FROM transactions), (SELECT max(ts) FROM transactions),
       current_database() || ':' || pg_relation_filenode('transactions'::regclass)::text,
       (SELECT count(*) FROM ledger_loads)
"""
_SELECT = """
SELECT t.tx_id, t.ts, t.src_account_id, t.dst_account_id, s.customer_id, d.customer_id,
       t.amount_cents, t.currency, t.channel
FROM transactions t
JOIN accounts s ON s.account_id = t.src_account_id
JOIN accounts d ON d.account_id = t.dst_account_id
"""
_COUNT = "SELECT count(*) FROM transactions WHERE ts >= %s AND tx_id <= %s"
_STAMP = "MATCH (c:@LedgerSync {id: 1}) RETURN properties(c)"
_SAVE = "MERGE (c:@LedgerSync {id: 1}) SET c += $state"
_ACCOUNTS = """
UNWIND $accounts AS row
MERGE (a:@Account {id: row.id})
SET a.customerId = row.customer
FOREACH (id IN CASE WHEN row.customer IS NULL THEN [] ELSE [row.customer] END |
    MERGE (c:@Customer {id: id})
    MERGE (c)-[:@OWNS]->(a)
)
"""
_TRANSFERS = """
UNWIND $transfers AS row
MATCH (s:@Account {id: row.src_id}), (d:@Account {id: row.dst_id})
MERGE (s)-[r:@TRANSFER {id: row.tx_id}]->(d)
SET r.ts = row.ts, r.amountCents = row.amount_cents, r.currency = row.currency, r.channel = row.channel
"""
_EVICT = """
MATCH (:@Account)-[r:@TRANSFER]->(:@Account)
WHERE $reset OR r.ts < $start OR r.ts >= $end
WITH r LIMIT $limit
DELETE r RETURN count(*)
"""
_ORPHAN_ACCOUNTS = """
MATCH (a:@Account) WHERE NOT (a)-[:@TRANSFER]-()
WITH a LIMIT $limit
DETACH DELETE a RETURN count(*)
"""
_ORPHAN_CUSTOMERS = """
MATCH (c:@Customer) WHERE NOT (c)-[:@OWNS]->()
WITH c LIMIT $limit
DELETE c RETURN count(*)
"""
_HOT_READ = """
MATCH (s:@Account)-[r:@TRANSFER]->(d:@Account)
WHERE r.ts >= $start AND r.ts < $end
RETURN r.id, r.ts, s.id, d.id, s.customerId, d.customerId, r.amountCents, r.currency, r.channel
ORDER BY r.ts DESC, r.id DESC LIMIT $limit
"""


class Transfer(NamedTuple):
    tx_id: int
    ts: str
    src_id: int
    dst_id: int
    src_customer: int | None
    dst_customer: int | None
    amount_cents: int
    currency: str
    channel: str


@dataclass(frozen=True)
class Checkpoint:
    generation: str
    upper_id: int | None
    latest: str | None
    shards: int
    start: str | None
    end: str | None
    total: int
    last_id: int | None
    ready: bool
    reset_pending: bool


def _iso(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat(timespec="microseconds")


def _transfer(row: tuple) -> Transfer:
    return Transfer(row[0], _iso(row[1]), *row[2:])


def _midnight(day: date) -> str:
    return _iso(datetime.combine(day, time.min, UTC))


@contextmanager
def _snapshot(dsn: str, *, lock: bool = False) -> Iterator:
    with closing(psycopg2.connect(dsn, connect_timeout=3)) as conn:
        if lock:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_try_advisory_lock(%s, hashtext('transactions'::regclass::oid::text))", (SYNC_LOCK,)
                )
                if not cur.fetchone()[0]:
                    raise RuntimeError("A ledger graph sync is already running")
        conn.set_session(isolation_level="REPEATABLE READ", readonly=True, autocommit=False)
        with conn:
            if not lock:
                with conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout = '10s'")
            yield conn


def _head(conn) -> dict:
    with conn.cursor() as cur:
        cur.execute(_HEAD)
        upper_id, latest, generation, shards = cur.fetchone()
    return dict(generation=generation, upper_id=upper_id, latest=_iso(latest) if latest else None, shards=shards)


def _count(conn, start: str | None, upper_id: int | None) -> int:
    if start is None or upper_id is None:
        return 0
    with conn.cursor() as cur:
        cur.execute(_COUNT, (start, upper_id))
        return cur.fetchone()[0]


def _checkpoint(conn, old: Checkpoint | None, days: int) -> tuple[Checkpoint, bool]:
    head = _head(conn)
    reset = old is not None and (old.generation != head["generation"] or old.reset_pending)
    start = end = None
    if head["latest"]:
        day = date.fromisoformat(head["latest"][:10])
        start = _midnight(date.fromordinal(max(1, day.toordinal() - days + 1)))
        end = _midnight(day + timedelta(days=1))
    total = _count(conn, start, head["upper_id"])
    last_id = None
    if old and not reset and old.start and start and start >= old.start:
        if _count(conn, old.start, old.upper_id) == old.total:
            last_id = old.last_id
    return Checkpoint(**head, start=start, end=end, total=total, last_id=last_id,
                      ready=False, reset_pending=reset), reset


def _projection(rows: list[Transfer]) -> QueryResult:
    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    table = []
    for row in rows:
        endpoints = []
        for account, customer in ((row.src_id, row.src_customer), (row.dst_id, row.dst_customer)):
            account_id = f"account:{account}"
            endpoints.append(account_id)
            nodes[account_id] = GraphNode(account_id, ["Account"], {"id": account})
            if customer is not None:
                customer_id = f"customer:{customer}"
                nodes[customer_id] = GraphNode(customer_id, ["Customer"], {"id": customer})
                ownership = f"owns:{account}"
                edges[ownership] = GraphEdge(ownership, "OWNS", customer_id, account_id)
        transfer_id = f"transfer:{row.tx_id}"
        edges[transfer_id] = GraphEdge(transfer_id, "TRANSFER", *endpoints)
        table.append([row.tx_id, row.ts, row.src_id, row.dst_id, row.amount_cents, row.currency, row.channel])
    columns = ["tx_id", "ts", "src_account_id", "dst_account_id", "amount_cents", "currency", "channel"]
    return QueryResult(columns, table, list(nodes.values()), list(edges.values()))


class MemgraphLedger:
    def __init__(self, dsn: str, uri: str, *, prefix: str = "") -> None:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*|", prefix):
            raise ValueError("Invalid Memgraph label prefix")
        self._dsn = dsn
        self._prefix = prefix
        self._driver = GraphDatabase.driver(uri, connection_timeout=3, max_transaction_retry_time=5)

    def close(self) -> None:
        self._driver.close()

    def _query(self, template: str) -> str:
        return template.replace("@", self._prefix)

    def _read_checkpoint(self, tx) -> Checkpoint | None:
        record = tx.run(self._query(_STAMP)).single()
        if record is None:
            return None
        props = record[0]
        return Checkpoint(**{key: props.get(key) for key in Checkpoint.__dataclass_fields__})

    def _save(self, tx, state: dict) -> None:
        tx.run(self._query(_SAVE), state=state).consume()

    def _write(self, tx, rows: list[Transfer]) -> None:
        accounts = {account: customer for row in rows for account, customer in
                    ((row.src_id, row.src_customer), (row.dst_id, row.dst_customer))}
        tx.run(self._query(_ACCOUNTS), accounts=[
            {"id": account, "customer": customer} for account, customer in accounts.items()
        ]).consume()
        tx.run(self._query(_TRANSFERS), transfers=[row._asdict() for row in rows]).consume()
        self._save(tx, {"last_id": rows[-1].tx_id})

    def _delete(self, session, template: str, **params) -> int:
        deleted = 0
        while True:
            result = session.run(self._query(template), limit=WRITE_SIZE, **params)
            count = result.single()[0]
            result.consume()
            deleted += count
            if count < WRITE_SIZE:
                return deleted

    def run(self, days: int, progress: Callable[[str], None]) -> SyncResult:
        if not 1 <= days < date.max.toordinal():
            raise ValueError("Hot window days must be between 1 and 3652058")
        started = monotonic()
        with _snapshot(self._dsn, lock=True) as conn, self._driver.session() as session:
            for index in ("@Account(id)", "@Customer(id)", "@LedgerSync(id)", "@Account", "@Customer"):
                session.run("CREATE INDEX ON :" + self._query(index)).consume()
            session.run("CREATE EDGE INDEX ON :" + self._query("@TRANSFER(ts)")).consume()
            old = session.execute_read(self._read_checkpoint)
            state, reset = _checkpoint(conn, old, days)
            evict_all = reset or state.start is None
            session.execute_write(self._save, asdict(state))
            evicted = self._delete(session, _EVICT, reset=evict_all, start=state.start, end=state.end)
            self._delete(session, _ORPHAN_ACCOUNTS)
            self._delete(session, _ORPHAN_CUSTOMERS)
            if reset:
                session.execute_write(self._save, {"reset_pending": False})
            previous = _count(conn, state.start, state.last_id)
            total = state.total - previous
            written = 0
            next_percent = 5
            last_id = state.last_id
            with conn.cursor(name="ledger_graph_sync") as cur:
                cur.execute(_SELECT + """
                    WHERE t.ts >= %s AND t.tx_id <= %s AND (%s IS NULL OR t.tx_id > %s)
                    ORDER BY t.tx_id
                    """, (state.start, state.upper_id, last_id, last_id))
                while batch := cur.fetchmany(BATCH_SIZE):
                    for offset in range(0, len(batch), WRITE_SIZE):
                        rows = [_transfer(row) for row in batch[offset:offset + WRITE_SIZE]]
                        session.execute_write(self._write, rows)
                        last_id = rows[-1].tx_id
                        written += len(rows)
                        percent = 100 * written // total
                        if percent >= next_percent:
                            elapsed = monotonic() - started
                            eta = elapsed * (total - written) / written
                            progress(f"{written}/{total} ({percent}%) - {elapsed:.1f}s elapsed, eta {eta:.0f}s")
                            next_percent = (percent // 5 + 1) * 5
            if written != total:
                raise RuntimeError(f"Expected {total} transfers, wrote {written}")
            session.execute_write(self._save, {"ready": True})
        if total == 0:
            progress(f"0/0 (100%) - {monotonic() - started:.1f}s elapsed, eta 0s")
        return SyncResult(
            written, evicted, last_id,
            date.fromisoformat(state.start[:10]) if state.start else None,
            date.fromisoformat(state.end[:10]) if state.end else None,
        )

    def _hot(self, tx, head: dict, start: str, end: str, limit: int) -> list[Transfer] | None:
        state = self._read_checkpoint(tx)
        if not state or not state.ready or not state.start or start < state.start:
            return None
        if any(getattr(state, key) != value for key, value in head.items()):
            return None
        return [Transfer(*row.values()) for row in
                tx.run(self._query(_HOT_READ), start=start, end=end, limit=limit)]

    def transfers(self, start: datetime, end: datetime, limit: int) -> TransferGraph:
        first, stop = _iso(start), _iso(end)
        try:
            with _snapshot(self._dsn) as conn:
                head = _head(conn)
                try:
                    with self._driver.session() as session:
                        hot = session.execute_read(self._hot, head, first, stop, limit)
                    if hot is not None:
                        return TransferGraph("hot", _projection(hot))
                except (DriverError, Neo4jError):
                    pass
                with conn.cursor() as cur:
                    cur.execute(_SELECT + " WHERE t.ts >= %s AND t.ts < %s ORDER BY t.ts DESC, t.tx_id DESC LIMIT %s",
                                (start, end, limit))
                    return TransferGraph("cold", _projection([_transfer(row) for row in cur]))
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
            raise GraphUnavailable("Postgres ledger is unavailable") from exc
