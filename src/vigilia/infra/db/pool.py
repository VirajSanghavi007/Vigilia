"""Read-write Postgres connections for auth and the audit log.

Separate from the ledger reader's pool on purpose: that one opens every
connection read-only with a 15 s statement timeout; these write (sessions,
audit rows) and run small indexed statements, so 5 s is already generous.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg2
import psycopg2.extensions
import psycopg2.pool

_SESSION_OPTIONS = "-c statement_timeout=5000 -c timezone=UTC"


class WritePool:
    def __init__(self, dsn: str, max_connections: int = 8) -> None:
        self._dsn = dsn
        self._max = max_connections
        self._pool: psycopg2.pool.ThreadedConnectionPool | None = None
        self._lock = threading.Lock()

    def _get_pool(self, unavailable: type[Exception]) -> psycopg2.pool.ThreadedConnectionPool:
        # Lazy, like the ledger reader: the API must start with Postgres down.
        with self._lock:
            if self._pool is None:
                try:
                    self._pool = psycopg2.pool.ThreadedConnectionPool(
                        1, self._max, self._dsn, options=_SESSION_OPTIONS, connect_timeout=5
                    )
                except psycopg2.OperationalError as exc:
                    raise unavailable(f"Cannot connect to Postgres: {exc}".strip()) from exc
            return self._pool

    @contextmanager
    def transaction(self, unavailable: type[Exception]) -> Iterator[Any]:
        """One transaction: commit if the block returns, roll back if it raises.
        Connection-level failures become `unavailable` (the API's 503)."""
        pool = self._get_pool(unavailable)
        try:
            conn = pool.getconn()
        except psycopg2.pool.PoolError as exc:
            raise unavailable("All database connections are busy") from exc
        broken = False
        try:
            with conn.cursor() as cur:
                yield cur
            conn.commit()
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
            broken = True
            raise unavailable(f"Lost connection to Postgres: {exc}".strip()) from exc
        except BaseException:
            conn.rollback()
            raise
        finally:
            pool.putconn(conn, close=broken or bool(conn.closed))

    def close(self) -> None:
        with self._lock:
            if self._pool is not None:
                self._pool.closeall()
                self._pool = None
