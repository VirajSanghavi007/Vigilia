"""Unit tests for infra/db/analytics_repo: SQL builders and row mapping,
with a scripted fake cursor (no Postgres)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal

from psycopg2.sql import Composable

from vigilia.domain.analytics import (
    MAX_SEARCH_HITS,
    AlertPanels,
    AnalyticsScope,
    HourBucket,
    JurisdictionRow,
    Kpis,
    Period,
    SearchHit,
    TopAlert,
    TrendPoint,
)
from vigilia.infra.db.analytics_repo import (
    OWNER_COUNTRY,
    PostgresLedgerAnalytics,
    account_label,
    scope_where,
    scoped_sql,
    utc_midnight,
)

P = Period(date(2026, 1, 1), date(2026, 1, 3))


def test_utc_midnight():
    assert utc_midnight(date(2026, 1, 2)) == datetime(2026, 1, 2, tzinfo=UTC)


class TestScopeWhere:
    def test_period_only(self):
        where, params = scope_where(AnalyticsScope(P))
        assert where == "WHERE t.ts >= %s AND t.ts < %s"
        assert params == [datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 3, tzinfo=UTC)]

    def test_unit_and_country_are_bound(self):
        where, params = scope_where(AnalyticsScope(P, "corporate", "US"))
        assert where == f"WHERE t.ts >= %s AND t.ts < %s AND c.customer_type = %s AND {OWNER_COUNTRY} = %s"
        assert params[2:] == ["corporate", "US"]

    def test_country_only(self):
        where, params = scope_where(AnalyticsScope(P, country="GB"))
        assert where.endswith(f"AND {OWNER_COUNTRY} = %s") and "customer_type" not in where
        assert params[2:] == ["GB"]

    def test_scoped_sql_joins_select_from_where_tail(self):
        query, params = scoped_sql("SELECT 1", AnalyticsScope(P, "msb"), "GROUP BY 1")
        sql = query.as_string(None)
        assert sql.startswith("SELECT 1 ")
        assert "FROM transactions t" in sql and "JOIN customers c" in sql
        assert sql.rstrip().endswith("c.customer_type = %s GROUP BY 1")
        assert params[-1] == "msb"
        # values never land in the SQL text
        assert "msb" not in sql


def test_account_label():
    assert account_label(5, True, 9) == "Account 5 (customer 9)"
    assert account_label(5, False, None) == "External account 5"


class ScriptedCursor:
    """Returns the queued result sets in order, one per execute()."""

    def __init__(self, results):
        self.results = list(results)
        self.executed: list[tuple] = []
        self._current: list[tuple] = []

    def execute(self, sql, params=()):
        query = sql.as_string(None) if isinstance(sql, Composable) else sql
        self.executed.append((query, tuple(params)))
        self._current = self.results.pop(0)

    def fetchall(self):
        return self._current

    def fetchone(self):
        return self._current[0] if self._current else None


class FakeReader:
    def __init__(self, *results):
        self.cur = ScriptedCursor(results)

    @contextmanager
    def _cursor(self):
        yield self.cur


def repo(*results):
    r = FakeReader(*results)
    return PostgresLedgerAnalytics(r), r.cur  # type: ignore[arg-type]


class TestRepo:
    def test_alert_panels_bind_filters_and_map_ranked_rows(self):
        analytics, cursor = repo([
            (6, 3, 2, 1, {"critical": 3}, {"Fan-in": 3}, [(1234567, "Individual 1", "Fan-in", "critical", 95, 1000)]),
        ])
        assert analytics.alert_panels(AnalyticsScope(P, "individual", "US")) == AlertPanels(
            6, 3, 2, 1, {"critical": 3}, {"Fan-in": 3},
            [TopAlert("ALT-1234567", "Individual 1", "Fan-in", "critical", 95, 1000)],
        )
        sql, params = cursor.executed[0]
        assert "a.detected_at >= %s AND a.detected_at < %s" in sql
        assert "c.customer_type = %s" in sql and "acc.country = %s" in sql
        assert "due_at < %s" in sql and "now()" not in sql
        assert params == (utc_midnight(P.start), utc_midnight(P.end), "individual", "US", utc_midnight(P.end))

    def test_alert_panels_without_filters_or_matches(self):
        analytics, cursor = repo([(0, 0, 0, 0, {}, {}, [])])
        assert analytics.alert_panels(AnalyticsScope(P)) == AlertPanels(0, 0, 0, 0, {}, {}, [])
        sql, params = cursor.executed[0]
        assert "c.customer_type = %s" not in sql and "acc.country = %s" not in sql
        assert params == (utc_midnight(P.start), utc_midnight(P.end), utc_midnight(P.end))

    def test_last_day(self):
        a, cur = repo([(date(2026, 1, 1),)])
        assert a.last_day() == date(2026, 1, 1)
        assert "tx_daily_rollup" in cur.executed[0][0]

    def test_last_day_empty(self):
        a, _ = repo([(None,)])
        assert a.last_day() is None

    def test_kpis_normalise_decimals(self):
        a, cur = repo([(3, Decimal("1500"), 1, 2)])
        k = a.kpis(AnalyticsScope(P, "corporate"))
        assert k == Kpis(3, 1500, 1, 2) and type(k.volume_cents) is int
        assert cur.executed[0][1][-1] == "corporate"

    def test_volume_by_hour(self):
        a, cur = repo([(Decimal("2"), 4, Decimal("10")), (Decimal("13"), 1, Decimal("5"))])
        assert a.volume_by_hour(AnalyticsScope(P)) == [HourBucket(2, 4, 10), HourBucket(13, 1, 5)]
        assert cur.executed[0][0].rstrip().endswith("GROUP BY 1 ORDER BY 1")

    def test_jurisdictions_strip_char_padding(self):
        a, cur = repo([("US", 5, Decimal("100"), 3, 1), ("MX", 1, Decimal("9"), 1, 0)])
        assert a.jurisdictions(AnalyticsScope(P)) == [
            JurisdictionRow("US", 5, 100, 3, 1),
            JurisdictionRow("MX", 1, 9, 1, 0),
        ]
        assert cur.executed[0][0].rstrip().endswith("ORDER BY 3 DESC, 1")

    def test_risk_trend_is_zero_filled(self):
        a, _ = repo([(date(2026, 1, 2), Decimal("7"), Decimal("8"), Decimal("9"))])
        assert a.risk_trend(AnalyticsScope(P)) == [
            TrendPoint(date(2026, 1, 1), 0, 0, 0),
            TrendPoint(date(2026, 1, 2), 7, 8, 9),
        ]

    def test_scope_options_filters_unknown_types_and_sorts(self):
        a, cur = repo([(date(2026, 1, 1),)], [("US",), ("MX",)], [("msb",), ("weird",), ("corporate",)])
        o = a.scope_options()
        assert o.as_of == date(2026, 1, 1)
        assert o.countries == ["US", "MX"]  # SQL orders them
        assert o.customer_types == ["corporate", "msb"]
        assert "is_internal" in cur.executed[1][0]

    def test_search_labels_every_kind(self):
        a, cur = repo(
            [(7, 123456, "ach")],
            [(7, True, 3), (7, False, None)],
            [(7, "individual", "low")],
        )
        assert a.search(7) == [
            SearchHit("transaction", 7, "Transaction 7 (ach, 1,234.56)"),
            SearchHit("account", 7, "Account 7 (customer 3)"),
            SearchHit("account", 7, "External account 7"),
            SearchHit("customer", 7, "Customer 7 (individual, KYC low)"),
        ]
        assert [params for _, params in cur.executed] == [(7,), (7,), (7,)]

    def test_search_is_capped(self):
        a, _ = repo([(i, 1, "ach") for i in range(MAX_SEARCH_HITS + 5)], [], [])
        assert len(a.search(1)) == MAX_SEARCH_HITS

    def test_search_no_hits(self):
        a, _ = repo([], [], [])
        assert a.search(-1) == []
