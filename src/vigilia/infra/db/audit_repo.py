"""PostgresAuditLog: domain.audit.AuditLog on the audit_events table.

Appends are serialized by a transaction-scoped advisory lock: the writer
reads the newest row's ID and hash, seals the new row against them and
inserts it before anyone else can read the same tail. Under READ COMMITTED
each statement sees what committed before it, so after the lock the tail
read is current. The lock is released at commit or rollback.

append_in() runs inside a caller's transaction, so auth state changes and
their audit rows commit together (infra/db/auth_repo.py).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from psycopg2.extras import Json

from vigilia.domain.audit import (
    GENESIS_HASH,
    AuditEvent,
    AuditFilter,
    AuditPage,
    AuditUnavailable,
    ChainReport,
    NewAuditEvent,
    decode_cursor,
    encode_cursor,
    seal,
    validate_query,
    verify_chain,
)

from .pool import WritePool

# Arbitrary fixed key for pg_advisory_xact_lock ("VIGAUDIT" in ASCII, < 2**63).
AUDIT_LOCK_KEY = 0x5649474155444954
VERIFY_BATCH = 5000

_COLUMNS = (
    "event_id, occurred_at, actor_user_id, actor_username, action, result, target, "
    "ip, user_agent, session_id::text, details, prev_hash, row_hash"
)


def _event(row: tuple) -> AuditEvent:
    return AuditEvent(
        event_id=row[0], occurred_at=row[1], actor_user_id=row[2], actor_username=row[3], action=row[4],
        result=row[5], target=row[6], ip=row[7], user_agent=row[8], session_id=row[9], details=row[10],
        prev_hash=bytes(row[11]), row_hash=bytes(row[12]),
    )  # fmt: skip


def append_in(cur: Any, e: NewAuditEvent) -> AuditEvent:
    cur.execute("SELECT pg_advisory_xact_lock(%s)", (AUDIT_LOCK_KEY,))
    cur.execute("SELECT event_id, row_hash FROM audit_events ORDER BY event_id DESC LIMIT 1")
    tail = cur.fetchone()
    last_id, prev_hash = (tail[0], bytes(tail[1])) if tail else (0, GENESIS_HASH)
    sealed = seal(last_id + 1, e, prev_hash)
    cur.execute(
        """
        INSERT INTO audit_events (event_id, occurred_at, actor_user_id, actor_username, action, result,
                                  target, ip, user_agent, session_id, details, prev_hash, row_hash)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::uuid, %s, %s, %s)
        """,
        (
            sealed.event_id, sealed.occurred_at, sealed.actor_user_id, sealed.actor_username, sealed.action,
            sealed.result, sealed.target, sealed.ip, sealed.user_agent, sealed.session_id, Json(sealed.details),
            sealed.prev_hash, sealed.row_hash,
        ),
    )  # fmt: skip
    return sealed


class PostgresAuditLog:
    def __init__(self, pool: WritePool) -> None:
        self._pool = pool

    def _tx(self):
        return self._pool.transaction(AuditUnavailable)

    def append(self, event: NewAuditEvent) -> AuditEvent:
        with self._tx() as cur:
            return append_in(cur, event)

    def list_events(self, flt: AuditFilter, limit: int, cursor: str | None = None) -> AuditPage:
        validate_query(flt, limit)
        where, args = [], []
        if flt.actions:
            where.append("action = ANY(%s)")
            args.append(list(flt.actions))
        if flt.result:
            where.append("result = %s")
            args.append(flt.result)
        if flt.actor:
            where.append("actor_username = %s")
            args.append(flt.actor)
        if flt.start:
            where.append("occurred_at >= %s")
            args.append(flt.start)
        if flt.end:
            where.append("occurred_at < %s")
            args.append(flt.end)
        if cursor is not None:
            where.append("event_id < %s")
            args.append(decode_cursor(cursor))
        sql = f"SELECT {_COLUMNS} FROM audit_events"  # noqa: S608 (fixed fragments; values are parameters)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY event_id DESC LIMIT %s"
        with self._tx() as cur:
            cur.execute(sql, [*args, limit + 1])
            rows = [_event(r) for r in cur.fetchall()]
        more = len(rows) > limit
        items = rows[:limit]
        return AuditPage(items, encode_cursor(items[-1].event_id) if more else None)

    def get_with_previous(self, event_id: int) -> tuple[AuditEvent, AuditEvent | None] | None:
        with self._tx() as cur:
            cur.execute(
                f"SELECT {_COLUMNS} FROM audit_events WHERE event_id IN (%s, %s) ORDER BY event_id",  # noqa: S608
                (event_id - 1, event_id),
            )
            rows = {r[0]: _event(r) for r in cur.fetchall()}
        if event_id not in rows:
            return None
        return rows[event_id], rows.get(event_id - 1)

    def _stream(self, cur: Any) -> Iterator[AuditEvent]:
        after = 0
        while True:
            cur.execute(
                f"SELECT {_COLUMNS} FROM audit_events WHERE event_id > %s ORDER BY event_id LIMIT %s",  # noqa: S608
                (after, VERIFY_BATCH),
            )
            rows = cur.fetchall()
            if not rows:
                return
            for r in rows:
                yield _event(r)
            after = rows[-1][0]

    def verify(self) -> ChainReport:
        # REPEATABLE READ: the whole walk sees one snapshot, so rows appended
        # while it runs neither appear half-way nor shift the batches.
        with self._tx() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            return verify_chain(self._stream(cur))
