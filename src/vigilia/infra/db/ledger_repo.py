"""Postgres implementation of domain.ledger.LedgerReader.

Read-only by construction: every pooled connection starts with
default_transaction_read_only=on, so even a bug here cannot write to the
event log. statement_timeout caps a pathological filter instead of letting
it hold a connection for minutes.

SQL is assembled only from fixed fragments; every caller value travels as a
bound parameter.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC
from typing import Any

import psycopg2
import psycopg2.pool
from psycopg2 import sql

from vigilia.domain.ledger import (
    CustomerFilter,
    CustomerRow,
    CustomerSummary,
    LedgerUnavailable,
    Page,
    TransactionFilter,
    TransactionRow,
    TransactionSummary,
    check_page_size,
    customer_cursor,
    parse_customer_cursor,
    parse_transaction_cursor,
    transaction_cursor,
)

STATEMENT_TIMEOUT_MS = 15_000
_SESSION_OPTIONS = (
    f"-c default_transaction_read_only=on -c statement_timeout={STATEMENT_TIMEOUT_MS} -c timezone=UTC"
)

_TX_SELECT = """
SELECT t.tx_id, t.ts, t.amount_cents, t.currency, t.channel,
       s.account_id, s.customer_id, s.is_internal, s.account_type, s.country, cs.customer_type,
       d.account_id, d.customer_id, d.is_internal, d.account_type, d.country, cd.customer_type
FROM transactions t
JOIN accounts s ON s.account_id = t.src_account_id
JOIN accounts d ON d.account_id = t.dst_account_id
LEFT JOIN customers cs ON cs.customer_id = s.customer_id
LEFT JOIN customers cd ON cd.customer_id = d.customer_id
"""

_TX_FROM_FOR_SUMMARY = """
FROM transactions t
JOIN accounts s ON s.account_id = t.src_account_id
JOIN accounts d ON d.account_id = t.dst_account_id
"""

_DIRECTION_SQL = {
    "outbound": "s.is_internal AND NOT d.is_internal",
    "inbound": "NOT s.is_internal AND d.is_internal",
    "internal": "s.is_internal AND d.is_internal",
}


# The owning side (see domain/ledger): the sender when ours, else the receiver.
_OWNER_COUNTRY = "(CASE WHEN s.is_internal THEN s.country ELSE d.country END)"


def transaction_where(
    flt: TransactionFilter,
    customer_accounts: list[int] | None,
    search_accounts: list[int] | None,
) -> tuple[list[str], list[Any]]:
    """WHERE clauses + params for a transaction filter.

    customer_accounts / search_accounts are the account IDs already resolved
    for flt.customer_id / flt.search_id (see PostgresLedgerReader._resolve).
    """
    clauses: list[str] = []
    params: list[Any] = []
    if flt.start is not None:
        clauses.append("t.ts >= %s")
        params.append(flt.start)
    if flt.end is not None:
        clauses.append("t.ts < %s")
        params.append(flt.end)
    if flt.channels:
        clauses.append("t.channel = ANY(%s)")
        params.append(list(flt.channels))
    if flt.direction is not None:
        clauses.append(_DIRECTION_SQL[flt.direction])
    if flt.min_amount_cents is not None:
        clauses.append("t.amount_cents >= %s")
        params.append(flt.min_amount_cents)
    if flt.max_amount_cents is not None:
        clauses.append("t.amount_cents <= %s")
        params.append(flt.max_amount_cents)
    if flt.cross_border is not None:
        clauses.append("s.country <> d.country" if flt.cross_border else "s.country = d.country")
    if customer_accounts is not None:
        clauses.append("(t.src_account_id = ANY(%s) OR t.dst_account_id = ANY(%s))")
        params += [customer_accounts, customer_accounts]
    if flt.search_id is not None:
        clauses.append("(t.tx_id = %s OR t.src_account_id = ANY(%s) OR t.dst_account_id = ANY(%s))")
        params += [flt.search_id, search_accounts or [], search_accounts or []]
    if flt.customer_type is not None:
        clauses.append(
            "(CASE WHEN s.is_internal THEN s.customer_id ELSE d.customer_id END) "
            "IN (SELECT customer_id FROM customers WHERE customer_type = %s)"
        )
        params.append(flt.customer_type)
    if flt.country is not None:
        clauses.append(f"{_OWNER_COUNTRY} = %s")
        params.append(flt.country)
    return clauses, params


def _where_sql(clauses: list[str]) -> sql.Composable:
    return sql.SQL("WHERE {}").format(sql.SQL(" AND ").join(map(sql.SQL, clauses))) if clauses else sql.SQL("")


def _utc_midnight(ts) -> bool:
    u = ts.astimezone(UTC)
    return (u.hour, u.minute, u.second, u.microsecond) == (0, 0, 0, 0)


def rollup_eligible(flt: TransactionFilter) -> bool:
    """True if tx_daily_rollup answers this summary exactly.

    The rollup is keyed by (UTC day, channel, direction, cross_border), so it
    can only serve filters on those dimensions, with date bounds on whole UTC
    days. Anything finer (amount, customer, search, a mid-day bound) must
    aggregate the ledger itself.
    """
    return (
        flt.min_amount_cents is None
        and flt.max_amount_cents is None
        and flt.customer_id is None
        and flt.search_id is None
        and flt.customer_type is None
        and flt.country is None
        and (flt.start is None or _utc_midnight(flt.start))
        and (flt.end is None or _utc_midnight(flt.end))
    )


def rollup_where(flt: TransactionFilter) -> tuple[list[str], list[Any]]:
    """WHERE clauses + params over tx_daily_rollup r (rollup_eligible filters only)."""
    clauses: list[str] = []
    params: list[Any] = []
    if flt.start is not None:
        clauses.append("r.day >= %s")
        params.append(flt.start.astimezone(UTC).date())
    if flt.end is not None:
        clauses.append("r.day < %s")
        params.append(flt.end.astimezone(UTC).date())
    if flt.channels:
        clauses.append("r.channel = ANY(%s)")
        params.append(list(flt.channels))
    if flt.direction is not None:
        clauses.append("r.direction = %s")
        params.append(flt.direction)
    if flt.cross_border is not None:
        clauses.append("r.cross_border = %s")
        params.append(flt.cross_border)
    return clauses, params


_ROLLUP_SUMMARY = """
SELECT coalesce(sum(r.tx_count), 0), coalesce(sum(r.volume_cents), 0),
       coalesce(sum(r.tx_count) FILTER (WHERE r.cross_border), 0),
       coalesce(sum(r.volume_cents) FILTER (WHERE r.cross_border), 0),
       min(r.first_ts), max(r.last_ts)
FROM tx_daily_rollup r
"""


def row_to_transaction(r: tuple, focus_customer: int | None = None) -> TransactionRow:
    """Map one _TX_SELECT row to the bank-side view (see domain/ledger).

    focus_customer: when the list is filtered to one customer, an internal
    transfer that customer *received* is shown from their side, not the
    sender's.
    """
    (tx_id, ts, amount, currency, channel,
     s_id, s_cust, s_int, s_type, s_country, s_ctype,
     d_id, d_cust, d_int, d_type, d_country, d_ctype) = r  # fmt: skip
    src = (s_id, s_cust, s_type, s_country, s_ctype, s_int)
    dst = (d_id, d_cust, d_type, d_country, d_ctype, d_int)
    if s_int and d_int:
        direction = "internal"
        ours, other = (dst, src) if focus_customer is not None and d_cust == focus_customer != s_cust else (src, dst)
    elif s_int:
        direction, ours, other = "outbound", src, dst
    elif d_int:
        direction, ours, other = "inbound", dst, src
    else:
        # The schema allows it; the dataset contract says it never happens.
        raise ValueError(f"transaction {tx_id} touches no internal account")
    return TransactionRow(
        tx_id=tx_id,
        ts=ts.astimezone(UTC),
        amount_cents=amount,
        currency=currency,
        channel=channel,
        direction=direction,
        customer_id=ours[1],
        customer_type=ours[4],
        account_id=ours[0],
        counterparty_account_id=other[0],
        counterparty_account_type=other[2],
        counterparty_internal=other[5],
        origin_country=s_country,
        destination_country=d_country,
    )


class PostgresLedgerReader:
    def __init__(self, dsn: str, max_connections: int = 8) -> None:
        self._dsn = dsn
        self._max = max_connections
        self._pool: psycopg2.pool.ThreadedConnectionPool | None = None
        self._lock = threading.Lock()

    # ---------- connections ----------

    def _get_pool(self) -> psycopg2.pool.ThreadedConnectionPool:
        # Lazy: the API must start (and /health answer) with Postgres down.
        with self._lock:
            if self._pool is None:
                try:
                    self._pool = psycopg2.pool.ThreadedConnectionPool(
                        1, self._max, self._dsn, options=_SESSION_OPTIONS, connect_timeout=5
                    )
                except psycopg2.OperationalError as exc:
                    raise LedgerUnavailable(f"Cannot connect to Postgres: {exc}".strip()) from exc
            return self._pool

    @contextmanager
    def _cursor(self) -> Iterator[Any]:
        pool = self._get_pool()
        try:
            conn = pool.getconn()
        except psycopg2.pool.PoolError as exc:
            raise LedgerUnavailable("All ledger connections are busy") from exc
        broken = False
        try:
            with conn.cursor() as cur:
                yield cur
            conn.rollback()  # end the read-only transaction; nothing to commit
        except psycopg2.extensions.QueryCanceledError as exc:
            conn.rollback()
            raise LedgerUnavailable(
                f"Ledger query exceeded {STATEMENT_TIMEOUT_MS // 1000}s; narrow the filters"
            ) from exc
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
            broken = True
            raise LedgerUnavailable(f"Lost connection to Postgres: {exc}".strip()) from exc
        finally:
            pool.putconn(conn, close=broken or bool(conn.closed))

    def close(self) -> None:
        with self._lock:
            if self._pool is not None:
                self._pool.closeall()
                self._pool = None

    # ---------- transactions ----------

    def _resolve(self, cur: Any, flt: TransactionFilter) -> tuple[list[int] | None, list[int] | None]:
        customer_accounts = search_accounts = None
        if flt.customer_id is not None:
            cur.execute("SELECT account_id FROM accounts WHERE customer_id = %s", (flt.customer_id,))
            customer_accounts = [r[0] for r in cur.fetchall()]
        if flt.search_id is not None:
            cur.execute(
                "SELECT account_id FROM accounts WHERE account_id = %s OR customer_id = %s",
                (flt.search_id, flt.search_id),
            )
            search_accounts = [r[0] for r in cur.fetchall()]
        return customer_accounts, search_accounts

    def list_transactions(
        self, flt: TransactionFilter, limit: int, cursor: str | None = None, newest_first: bool = True
    ) -> Page[TransactionRow]:
        check_page_size(limit)
        after = parse_transaction_cursor(cursor, newest_first) if cursor else None
        with self._cursor() as cur:
            customer_accounts, search_accounts = self._resolve(cur, flt)
            if customer_accounts == []:
                return Page([], None)
            clauses, params = transaction_where(flt, customer_accounts, search_accounts)
            if after is not None:
                clauses.append("(t.ts, t.tx_id) < (%s, %s)" if newest_first else "(t.ts, t.tx_id) > (%s, %s)")
                params += [after[0], after[1]]
            order = sql.SQL("DESC") if newest_first else sql.SQL("ASC")
            query = sql.SQL("{} {} ORDER BY t.ts {order}, t.tx_id {order} LIMIT %s").format(
                sql.SQL(_TX_SELECT), _where_sql(clauses), order=order
            )
            cur.execute(query, [*params, limit + 1])
            rows = cur.fetchall()
        items = [row_to_transaction(r, flt.customer_id) for r in rows[:limit]]
        nxt = transaction_cursor(items[-1], newest_first) if len(rows) > limit else None
        return Page(items, nxt)

    def summarize_transactions(self, flt: TransactionFilter) -> TransactionSummary:
        with self._cursor() as cur:
            if rollup_eligible(flt):
                clauses, params = rollup_where(flt)
                cur.execute(sql.SQL(_ROLLUP_SUMMARY) + _where_sql(clauses), params)
            else:
                customer_accounts, search_accounts = self._resolve(cur, flt)
                if customer_accounts == []:
                    return TransactionSummary(0, 0, 0, 0, None, None)
                clauses, params = transaction_where(flt, customer_accounts, search_accounts)
                query = sql.SQL("""
                    SELECT count(*), coalesce(sum(t.amount_cents), 0),
                           count(*) FILTER (WHERE s.country <> d.country),
                           coalesce(sum(t.amount_cents) FILTER (WHERE s.country <> d.country), 0),
                           min(t.ts), max(t.ts)
                    {} {}
                """).format(sql.SQL(_TX_FROM_FOR_SUMMARY), _where_sql(clauses))
                cur.execute(query, params)
            n, vol, xb_n, xb_vol, first, last = cur.fetchone()
        # sum() over BIGINT returns NUMERIC (Decimal): normalise to int.
        return TransactionSummary(
            count=int(n),
            volume_cents=int(vol),
            cross_border_count=int(xb_n),
            cross_border_volume_cents=int(xb_vol),
            first_ts=first.astimezone(UTC) if first else None,
            last_ts=last.astimezone(UTC) if last else None,
        )

    # ---------- customers ----------

    @staticmethod
    def _customer_where(flt: CustomerFilter) -> tuple[list[str], list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if flt.customer_types:
            clauses.append("c.customer_type = ANY(%s)")
            params.append(list(flt.customer_types))
        if flt.risk_tiers:
            clauses.append("c.risk_tier = ANY(%s)")
            params.append(list(flt.risk_tiers))
        if flt.search_id is not None:
            clauses.append(
                "(c.customer_id = %s OR c.customer_id = (SELECT customer_id FROM accounts WHERE account_id = %s))"
            )
            params += [flt.search_id, flt.search_id]
        if flt.country is not None:
            clauses.append("EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.country = %s)")
            params.append(flt.country)
        return clauses, params

    def list_customers(self, flt: CustomerFilter, limit: int, cursor: str | None = None) -> Page[CustomerRow]:
        check_page_size(limit)
        clauses, params = self._customer_where(flt)
        if cursor:
            rank, cid = parse_customer_cursor(cursor)
            clauses.append("(c.risk_rank < %s OR (c.risk_rank = %s AND c.customer_id > %s))")
            params += [rank, rank, cid]
        # The account count runs per returned row only (nested loop under the
        # LIMIT); transaction activity comes from the customer_activity rollup
        # (no row = no transactions yet).
        query = sql.SQL("""
            SELECT c.customer_id, c.customer_type, c.business_unit, c.industry, c.income_band,
                   c.onboard_date, c.close_date, c.home_branch, c.risk_tier,
                   a.n, coalesce(x.tx_count, 0), x.last_tx_ts
            FROM (
                SELECT * FROM customers c {}
                ORDER BY c.risk_rank DESC, c.customer_id ASC LIMIT %s
            ) c
            CROSS JOIN LATERAL (
                SELECT count(*) AS n FROM accounts WHERE customer_id = c.customer_id
            ) a
            LEFT JOIN customer_activity x ON x.customer_id = c.customer_id
            ORDER BY c.risk_rank DESC, c.customer_id ASC
        """).format(_where_sql(clauses))
        with self._cursor() as cur:
            cur.execute(query, [*params, limit + 1])
            rows = cur.fetchall()
        items = [
            CustomerRow(
                customer_id=r[0], customer_type=r[1], business_unit=r[2], industry=r[3], income_band=r[4],
                onboard_date=r[5], close_date=r[6], home_branch=r[7], risk_tier=r[8],
                account_count=r[9], tx_count=r[10], last_tx_ts=r[11].astimezone(UTC) if r[11] else None,
            )  # fmt: skip
            for r in rows[:limit]
        ]
        nxt = customer_cursor(items[-1]) if len(rows) > limit else None
        return Page(items, nxt)

    def summarize_customers(self, flt: CustomerFilter) -> CustomerSummary:
        clauses, params = self._customer_where(flt)
        query = sql.SQL("SELECT c.risk_tier, c.customer_type, count(*) FROM customers c {} GROUP BY 1, 2").format(
            _where_sql(clauses)
        )
        with self._cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
        by_tier: dict[str, int] = {}
        by_type: dict[str, int] = {}
        for tier, ctype, n in rows:
            by_tier[tier] = by_tier.get(tier, 0) + n
            by_type[ctype] = by_type.get(ctype, 0) + n
        return CustomerSummary(count=sum(by_tier.values()), by_risk_tier=by_tier, by_type=by_type)
