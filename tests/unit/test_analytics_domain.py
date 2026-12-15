"""Unit tests for domain/analytics: periods, scope, fill/summary helpers,
search parsing and dashboard composition. Pure, no I/O."""

from __future__ import annotations

from datetime import date

import pytest

from vigilia.domain.analytics import (
    INT64_MAX,
    INT64_MIN,
    MAX_SPAN_DAYS,
    AlertPanels,
    AnalyticsScope,
    HourBucket,
    JurisdictionRow,
    Kpis,
    NoLedgerData,
    Period,
    ScopeOptions,
    TrendPoint,
    build_dashboard,
    build_scope,
    fill_days,
    fill_hours,
    normalize_country,
    parse_search_id,
    resolve_period,
    summarize_trend,
)
from vigilia.domain.ledger import InvalidLedgerQuery

LAST = date(2026, 1, 15)


class TestPeriod:
    def test_days_and_previous(self):
        p = Period(date(2026, 1, 10), date(2026, 1, 13))
        assert p.days == 3
        assert p.previous() == Period(date(2026, 1, 7), date(2026, 1, 10))

    def test_start_must_be_before_end(self):
        with pytest.raises(InvalidLedgerQuery, match="start must be before end"):
            Period(LAST, LAST)

    def test_span_bounds(self):
        start = date(2026, 1, 1)
        assert Period(start, date(2026, 2, 1)).days == MAX_SPAN_DAYS
        with pytest.raises(InvalidLedgerQuery, match="at most 31 days"):
            Period(start, date(2026, 2, 2))

    def test_previous_of_a_max_span_is_valid(self):
        p = Period(date(2026, 1, 1), date(2026, 2, 1))
        assert p.previous() == Period(date(2025, 12, 1), date(2026, 1, 1))


class TestResolvePeriod:
    def test_today(self):
        assert resolve_period("today", LAST) == Period(LAST, date(2026, 1, 16))

    def test_7d(self):
        assert resolve_period("7d", LAST) == Period(date(2026, 1, 9), date(2026, 1, 16))

    def test_mtd(self):
        assert resolve_period("mtd", LAST) == Period(date(2026, 1, 1), date(2026, 1, 16))

    def test_mtd_on_the_first_is_one_day(self):
        assert resolve_period("mtd", date(2026, 1, 1)).days == 1

    def test_mtd_on_the_31st_is_31_days(self):
        assert resolve_period("mtd", date(2025, 12, 31)).days == 31

    def test_unknown(self):
        with pytest.raises(InvalidLedgerQuery, match="Unknown range: 30d"):
            resolve_period("30d", LAST)


class TestScope:
    def test_defaults_to_today(self):
        assert build_scope(LAST) == AnalyticsScope(Period(LAST, date(2026, 1, 16)))

    def test_unit_and_country_are_normalised(self):
        s = build_scope(LAST, "7d", " corporate ", " us ")
        assert (s.customer_type, s.country) == ("corporate", "US")

    def test_blank_unit_and_country_mean_all(self):
        s = build_scope(LAST, "today", "  ", "")
        assert (s.customer_type, s.country) == (None, None)

    def test_explicit_dates_win_and_need_no_ledger_day(self):
        s = build_scope(None, "today", start=date(2025, 12, 1), end=date(2026, 1, 1))
        assert s.period == Period(date(2025, 12, 1), date(2026, 1, 1))

    @pytest.mark.parametrize(("start", "end"), [(date(2026, 1, 1), None), (None, date(2026, 1, 1))])
    def test_start_and_end_come_together(self, start, end):
        with pytest.raises(InvalidLedgerQuery, match="both start and end"):
            build_scope(LAST, start=start, end=end)

    def test_empty_ledger(self):
        with pytest.raises(NoLedgerData):
            build_scope(None, "today")

    def test_unknown_unit(self):
        with pytest.raises(InvalidLedgerQuery, match="Unknown unit: bank"):
            build_scope(LAST, unit="bank")

    @pytest.mark.parametrize("country", ["USA", "U", "1A", "u s"])
    def test_bad_country(self, country):
        with pytest.raises(InvalidLedgerQuery, match="two-letter"):
            build_scope(LAST, country=country)

    def test_with_period_keeps_filters(self):
        s = AnalyticsScope(Period(LAST, date(2026, 1, 16)), "msb", "MX")
        p = Period(date(2026, 1, 1), date(2026, 1, 2))
        assert s.with_period(p) == AnalyticsScope(p, "msb", "MX")

    def test_normalize_country(self):
        assert normalize_country(None) is None
        assert normalize_country(" gb ") == "GB"


class TestHelpers:
    def test_fill_hours(self):
        out = fill_hours([HourBucket(23, 2, 5), HourBucket(0, 1, 1)])
        assert [b.hour for b in out] == list(range(24))
        assert out[0] == HourBucket(0, 1, 1)
        assert out[23] == HourBucket(23, 2, 5)
        assert out[5] == HourBucket(5, 0, 0)

    def test_fill_days(self):
        period = Period(date(2026, 1, 1), date(2026, 1, 4))
        out = fill_days([TrendPoint(date(2026, 1, 2), 1, 2, 3)], period)
        assert out == [
            TrendPoint(date(2026, 1, 1), 0, 0, 0),
            TrendPoint(date(2026, 1, 2), 1, 2, 3),
            TrendPoint(date(2026, 1, 3), 0, 0, 0),
        ]

    def test_trend_point_total(self):
        assert TrendPoint(LAST, 1, 2, 4).total_cents == 7

    def test_high_risk_share(self):
        assert JurisdictionRow("US", 1, 1, 4, 1).high_risk_share == 0.25
        assert JurisdictionRow("US", 0, 0, 0, 0).high_risk_share == 0.0

    def test_summarize_empty(self):
        s = summarize_trend([])
        assert (s.peak_day, s.first_to_last_change) == (None, None)

    def test_summarize_peak_and_change(self):
        pts = [TrendPoint(date(2026, 1, d), h, 0, 0) for d, h in ((1, 100), (2, 300), (3, 300), (4, 150))]
        s = summarize_trend(pts)
        assert s.peak_day == date(2026, 1, 2)  # ties go to the earlier day
        assert s.first_to_last_change == 0.5

    def test_summarize_zero_first_day(self):
        s = summarize_trend([TrendPoint(date(2026, 1, 1), 0, 9, 9), TrendPoint(date(2026, 1, 2), 5, 0, 0)])
        assert s.first_to_last_change is None
        assert s.peak_day == date(2026, 1, 2)

    def test_summarize_no_high_volume_has_no_peak(self):
        s = summarize_trend([TrendPoint(date(2026, 1, 1), 0, 9, 9)])
        assert s.peak_day is None

    def test_scope_options_units_follow_existing_types(self):
        o = ScopeOptions(as_of=LAST, countries=["US"], customer_types=["individual", "corporate"])
        assert o.units == [("individual", "Retail banking"), ("corporate", "Corporate banking")]


class TestParseSearchId:
    @pytest.mark.parametrize(("q", "expected"), [(" 42 ", 42), ("-7", -7), ("0", 0)])
    def test_ok(self, q, expected):
        assert parse_search_id(q) == expected

    def test_int64_bounds_are_inclusive(self):
        assert parse_search_id(str(INT64_MAX)) == INT64_MAX
        assert parse_search_id(str(INT64_MIN)) == INT64_MIN

    @pytest.mark.parametrize("q", [str(INT64_MAX + 1), str(INT64_MIN - 1)])
    def test_out_of_range(self, q):
        with pytest.raises(InvalidLedgerQuery, match="out of range"):
            parse_search_id(q)

    @pytest.mark.parametrize("q", [None, "", "   "])
    def test_empty(self, q):
        with pytest.raises(InvalidLedgerQuery, match="Type a transaction"):
            parse_search_id(q)

    @pytest.mark.parametrize("q", ["alice", "1.5", "1 2"])
    def test_ids_only(self, q):
        with pytest.raises(InvalidLedgerQuery, match="IDs only for now"):
            parse_search_id(q)


class FakeAnalytics:
    def __init__(self):
        self.kpi_scopes: list[AnalyticsScope] = []
        self.alert_scopes: list[AnalyticsScope] = []

    def kpis(self, scope):
        self.kpi_scopes.append(scope)
        return Kpis(len(self.kpi_scopes), 0, 0, 0)

    def volume_by_hour(self, scope):
        return [HourBucket(3, 1, 10)]

    def jurisdictions(self, scope):
        return [JurisdictionRow("US", 1, 10, 1, 0)]

    def alert_panels(self, scope):
        self.alert_scopes.append(scope)
        return AlertPanels(3, 2, 1, 0, {"high": 2}, {"Fan-in": 2}, [])


def test_build_dashboard_compares_with_the_previous_period():
    src = FakeAnalytics()
    scope = AnalyticsScope(Period(date(2026, 1, 9), date(2026, 1, 16)), "corporate", "US")
    d = build_dashboard(src, scope, LAST)  # type: ignore[arg-type]
    prev = Period(date(2026, 1, 2), date(2026, 1, 9))
    assert src.kpi_scopes == [scope, AnalyticsScope(prev, "corporate", "US")]
    assert (d.kpis.tx_count, d.previous_kpis.tx_count) == (1, 2)
    assert d.previous == prev and d.as_of == LAST and d.scope == scope
    assert len(d.volume_by_hour) == 24 and d.volume_by_hour[3] == HourBucket(3, 1, 10)
    assert d.jurisdictions == [JurisdictionRow("US", 1, 10, 1, 0)]
    assert src.alert_scopes == [scope]
    assert d.alerts == AlertPanels(3, 2, 1, 0, {"high": 2}, {"Fan-in": 2}, [])
    assert d.unavailable == ("false_positive_rate",)
