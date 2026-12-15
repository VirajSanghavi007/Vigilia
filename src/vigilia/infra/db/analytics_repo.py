"""Postgres implementation of domain.analytics.LedgerAnalytics.

Raw aggregates over a bounded period (option A in
docs/FRONTEND_INTEGRATION_PLAN.md): a period is at most 31 days, so every
query is a range scan on transactions_ts_idx joined to accounts and
customers in memory. No rollup carries customer type or country, so a
scoped aggregate cannot use one.

Connections come from a PostgresLedgerReader, so the same read-only
session settings apply (read-only transactions, statement timeout, UTC).
SQL is built from fixed fragments only; every caller value is a bound
parameter.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

from psycopg2 import sql

from vigilia.domain.analytics import (
    MAX_SEARCH_HITS,
    UNIT_LABELS,
    AlertPanels,
    AnalyticsScope,
    HourBucket,
    JurisdictionRow,
    Kpis,
    ScopeOptions,
    SearchHit,
    TopAlert,
    TrendPoint,
    fill_days,
)

from .ledger_repo import PostgresLedgerReader

# The owning side of a transaction (see domain/analytics): the sender's
# account when it is ours, otherwise the receiver's.
_OWNED_FROM = """
FROM transactions t
JOIN accounts s ON s.account_id = t.src_account_id
JOIN accounts d ON d.account_id = t.dst_account_id
JOIN customers c ON c.customer_id = CASE WHEN s.is_internal THEN s.customer_id ELSE d.customer_id END
"""
OWNER_COUNTRY = "CASE WHEN s.is_internal THEN s.country ELSE d.country END"

_KPIS = """
SELECT count(*), coalesce(sum(t.amount_cents), 0),
       count(*) FILTER (WHERE s.country <> d.country),
       count(DISTINCT c.customer_id)
"""
_HOURS = """
SELECT extract(hour FROM t.ts AT TIME ZONE 'UTC')::int AS hour, count(*), coalesce(sum(t.amount_cents), 0)
"""
_JURISDICTIONS = f"""
SELECT {OWNER_COUNTRY} AS country, count(*), coalesce(sum(t.amount_cents), 0),
       count(DISTINCT c.customer_id),
       count(DISTINCT c.customer_id) FILTER (WHERE c.risk_tier = 'high')
"""
_TREND = """
SELECT (t.ts AT TIME ZONE 'UTC')::date AS day,
       coalesce(sum(t.amount_cents) FILTER (WHERE c.risk_tier = 'high'), 0),
       coalesce(sum(t.amount_cents) FILTER (WHERE c.risk_tier = 'medium'), 0),
       coalesce(sum(t.amount_cents) FILTER (WHERE c.risk_tier = 'low'), 0)
"""
_ALERT_PANELS = """
SELECT
    (SELECT count(DISTINCT evidence.tx_id)
     FROM alert_transactions evidence JOIN scoped a ON a.id = evidence.alert_id),
    count(*) FILTER (WHERE status <> 'closed' AND severity IN ('critical', 'high')),
    count(*) FILTER (WHERE status = 'escalated'),
    count(*) FILTER (WHERE status <> 'closed' AND due_at < %s),
    coalesce((SELECT json_object_agg(severity, n) FROM (
        SELECT severity, count(*) AS n FROM scoped GROUP BY severity
    ) counts), '{}'),
    coalesce((SELECT json_object_agg(typology, n) FROM (
        SELECT typology, count(*) AS n FROM scoped GROUP BY typology
    ) counts), '{}'),
    coalesce((SELECT json_agg(json_build_array(id, customer_name, typology, severity, score, amount_cents)
                              ORDER BY score DESC, detected_at DESC, id DESC)
              FROM (SELECT * FROM scoped WHERE status <> 'closed'
                    ORDER BY score DESC, detected_at DESC, id DESC LIMIT 5) ranked), '[]')
FROM scoped
"""


def utc_midnight(d: date) -> datetime:
    return datetime.combine(d, time(), tzinfo=UTC)


def scope_where(scope: AnalyticsScope) -> tuple[str, list[Any]]:
    """WHERE clause + params over _OWNED_FROM for one scope."""
    clauses = ["t.ts >= %s", "t.ts < %s"]
    params: list[Any] = [utc_midnight(scope.period.start), utc_midnight(scope.period.end)]
    if scope.customer_type is not None:
        clauses.append("c.customer_type = %s")
        params.append(scope.customer_type)
    if scope.country is not None:
        clauses.append(f"{OWNER_COUNTRY} = %s")
        params.append(scope.country)
    return "WHERE " + " AND ".join(clauses), params


def scoped_sql(select: str, scope: AnalyticsScope, tail: str = "") -> tuple[sql.Composed, list[Any]]:
    where, params = scope_where(scope)
    return sql.SQL(" ").join(map(sql.SQL, (select, _OWNED_FROM, where, tail))), params


def account_label(account_id: int, is_internal: bool, customer_id: int | None) -> str:
    if is_internal:
        return f"Account {account_id} (customer {customer_id})"
    return f"External account {account_id}"


class PostgresLedgerAnalytics:
    def __init__(self, reader: PostgresLedgerReader) -> None:
        self._db = reader

    def _all(self, query: str | sql.Composable, params: list[Any] | tuple = ()) -> list[tuple]:
        with self._db._cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall()

    def last_day(self) -> date | None:
        # The rollup has one row per (day, ...) with transactions: its max day
        # is the ledger's last day without scanning 8.7M rows.
        return self._all("SELECT max(day) FROM tx_daily_rollup")[0][0]

    def kpis(self, scope: AnalyticsScope) -> Kpis:
        n, vol, xb, active = self._all(*scoped_sql(_KPIS, scope))[0]
        # sum() over BIGINT is NUMERIC (Decimal): normalise to int.
        return Kpis(int(n), int(vol), int(xb), int(active))

    def volume_by_hour(self, scope: AnalyticsScope) -> list[HourBucket]:
        rows = self._all(*scoped_sql(_HOURS, scope, "GROUP BY 1 ORDER BY 1"))
        return [HourBucket(int(h), int(n), int(v)) for h, n, v in rows]

    def jurisdictions(self, scope: AnalyticsScope) -> list[JurisdictionRow]:
        rows = self._all(*scoped_sql(_JURISDICTIONS, scope, "GROUP BY 1 ORDER BY 3 DESC, 1"))
        return [JurisdictionRow(str(c).strip(), int(n), int(v), int(k), int(h)) for c, n, v, k, h in rows]

    def alert_panels(self, scope: AnalyticsScope) -> AlertPanels:
        clauses = ["a.detected_at >= %s", "a.detected_at < %s"]
        params: list[Any] = [utc_midnight(scope.period.start), utc_midnight(scope.period.end)]
        if scope.customer_type is not None:
            clauses.append("c.customer_type = %s")
            params.append(scope.customer_type)
        if scope.country is not None:
            clauses.append("""EXISTS (
                SELECT 1 FROM accounts acc
                WHERE acc.customer_id = a.customer_id AND acc.country = %s
            )""")
            params.append(scope.country)
        query = sql.SQL("""
        WITH scoped AS (
            SELECT a.id, a.typology, a.severity, a.score, a.amount_cents, a.status, a.detected_at, a.due_at,
                   (CASE WHEN c.customer_type = 'individual' THEN 'Individual'
                         WHEN c.customer_id IS NULL THEN 'Customer' ELSE 'Corporate' END)
                       || ' ' || a.customer_id AS customer_name
            FROM alerts a LEFT JOIN customers c ON c.customer_id = a.customer_id
            WHERE {}) {}""").format(sql.SQL(" AND ").join(map(sql.SQL, clauses)), sql.SQL(_ALERT_PANELS))
        params.append(utc_midnight(scope.period.end))
        flagged, high_risk, cases, breaches, severity, typologies, ranked = self._all(query, params)[0]
        return AlertPanels(
            flagged, high_risk, cases, breaches, severity, typologies,
            [TopAlert(f"ALT-{alert_id:06d}", *values) for alert_id, *values in ranked],
        )

    def risk_trend(self, scope: AnalyticsScope) -> list[TrendPoint]:
        rows = self._all(*scoped_sql(_TREND, scope, "GROUP BY 1 ORDER BY 1"))
        points = [TrendPoint(d, int(h), int(m), int(lo)) for d, h, m, lo in rows]
        return fill_days(points, scope.period)

    def scope_options(self) -> ScopeOptions:
        with self._db._cursor() as cur:
            cur.execute("SELECT max(day) FROM tx_daily_rollup")
            as_of = cur.fetchone()[0]
            cur.execute("SELECT DISTINCT country FROM accounts WHERE is_internal ORDER BY 1")
            countries = [str(r[0]).strip() for r in cur.fetchall()]
            cur.execute("SELECT DISTINCT customer_type FROM customers")
            types = [r[0] for r in cur.fetchall() if r[0] in UNIT_LABELS]
        return ScopeOptions(as_of=as_of, countries=countries, customer_types=sorted(types))

    def search(self, search_id: int) -> list[SearchHit]:
        hits: list[SearchHit] = []
        with self._db._cursor() as cur:
            cur.execute("SELECT tx_id, amount_cents, channel FROM transactions WHERE tx_id = %s", (search_id,))
            for tx_id, amount, channel in cur.fetchall():
                hits.append(SearchHit("transaction", tx_id, f"Transaction {tx_id} ({channel}, {amount / 100:,.2f})"))
            cur.execute(
                "SELECT account_id, is_internal, customer_id FROM accounts WHERE account_id = %s", (search_id,)
            )
            for account_id, internal, customer_id in cur.fetchall():
                hits.append(SearchHit("account", account_id, account_label(account_id, internal, customer_id)))
            cur.execute(
                "SELECT customer_id, customer_type, risk_tier FROM customers WHERE customer_id = %s", (search_id,)
            )
            for customer_id, ctype, tier in cur.fetchall():
                hits.append(SearchHit("customer", customer_id, f"Customer {customer_id} ({ctype}, KYC {tier})"))
        return hits[:MAX_SEARCH_HITS]
