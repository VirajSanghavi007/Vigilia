"""Ledger analytics: the Overview, risk map and risk trend read side.

What the dashboard may ask of the ledger, independent of where it is
stored. infra/db/analytics_repo.py implements LedgerAnalytics on Postgres.

Scope. A query is bounded by a period of whole UTC days, resolved against
the ledger's last day (the synthetic ledger's dates are not "now"), and
optionally narrowed to one customer type (the dashboard's business unit)
and one country. Both narrow the *owning* side of a transaction, the same
side domain/ledger shows: the sender's account for outbound and internal
transfers, the receiver's for inbound.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, Protocol

from vigilia.domain.ledger import CUSTOMER_TYPES, InvalidLedgerQuery

RangeName = Literal["today", "7d", "mtd"]
RANGES: tuple[RangeName, ...] = ("today", "7d", "mtd")
MAX_SPAN_DAYS = 31
MAX_SEARCH_HITS = 10
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1

# The dashboard's business units, one per customer type (unitOf() in the frontend).
UNIT_LABELS: dict[str, str] = {
    "corporate": "Corporate banking",
    "individual": "Retail banking",
    "msb": "Payments & remittance",
}

UNAVAILABLE_PANELS = ("false_positive_rate",)

_COUNTRY = re.compile(r"[A-Z]{2}")


class NoLedgerData(Exception):
    """The ledger holds no transactions, so there is no last day to scope against."""


# ---------- periods ----------


@dataclass(frozen=True)
class Period:
    """Whole UTC days: start inclusive, end exclusive."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.start >= self.end:
            raise InvalidLedgerQuery("start must be before end")
        if self.days > MAX_SPAN_DAYS:
            raise InvalidLedgerQuery(f"A period can span at most {MAX_SPAN_DAYS} days")

    @property
    def days(self) -> int:
        return (self.end - self.start).days

    def previous(self) -> Period:
        """The period of the same length immediately before this one."""
        return Period(self.start - timedelta(days=self.days), self.start)


def resolve_period(range_name: str, last_day: date) -> Period:
    """today = the last day; 7d = the last 7 days; mtd = the last day's month so far."""
    end = last_day + timedelta(days=1)
    if range_name == "today":
        return Period(last_day, end)
    if range_name == "7d":
        return Period(last_day - timedelta(days=6), end)
    if range_name == "mtd":
        return Period(last_day.replace(day=1), end)
    raise InvalidLedgerQuery(f"Unknown range: {range_name} (use one of {', '.join(RANGES)})")


# ---------- scope ----------


@dataclass(frozen=True)
class AnalyticsScope:
    period: Period
    customer_type: str | None = None
    country: str | None = None

    def __post_init__(self) -> None:
        if self.customer_type is not None and self.customer_type not in CUSTOMER_TYPES:
            raise InvalidLedgerQuery(f"Unknown unit: {self.customer_type}")
        if self.country is not None and not _COUNTRY.fullmatch(self.country):
            raise InvalidLedgerQuery("country must be a two-letter ISO code")

    def with_period(self, period: Period) -> AnalyticsScope:
        return AnalyticsScope(period, self.customer_type, self.country)


def normalize_country(country: str | None) -> str | None:
    if country is None or not country.strip():
        return None
    return country.strip().upper()


def build_scope(
    last_day: date | None,
    range_name: str = "today",
    unit: str | None = None,
    country: str | None = None,
    start: date | None = None,
    end: date | None = None,
) -> AnalyticsScope:
    """The scope for one request. Explicit start/end win over range_name;
    both must be given together. end is exclusive."""
    if (start is None) != (end is None):
        raise InvalidLedgerQuery("Give both start and end, or neither")
    if start is not None and end is not None:
        period = Period(start, end)
    else:
        if last_day is None:
            raise NoLedgerData("The ledger holds no transactions yet")
        period = resolve_period(range_name, last_day)
    unit = unit.strip() if unit and unit.strip() else None
    return AnalyticsScope(period, unit, normalize_country(country))


# ---------- results ----------


@dataclass(frozen=True)
class Kpis:
    tx_count: int
    volume_cents: int
    cross_border_count: int
    active_customers: int


@dataclass(frozen=True)
class HourBucket:
    hour: int  # 0-23, UTC
    tx_count: int
    volume_cents: int


@dataclass(frozen=True)
class JurisdictionRow:
    country: str
    tx_count: int
    volume_cents: int
    customers: int  # distinct owning customers active in the period
    high_risk_customers: int  # of those, KYC tier high

    @property
    def high_risk_share(self) -> float:
        return self.high_risk_customers / self.customers if self.customers else 0.0


@dataclass(frozen=True)
class TrendPoint:
    day: date
    high_cents: int
    medium_cents: int
    low_cents: int

    @property
    def total_cents(self) -> int:
        return self.high_cents + self.medium_cents + self.low_cents


@dataclass(frozen=True)
class TrendSummary:
    peak_day: date | None  # day with the most high-tier volume
    first_to_last_change: float | None  # relative change in high-tier volume, first to last day


@dataclass(frozen=True)
class TopAlert:
    id: str
    customer_name: str
    typology: str
    severity: str
    score: int
    amount_cents: int


@dataclass(frozen=True)
class AlertPanels:
    flagged_transactions: int
    high_risk_alerts: int
    open_cases: int
    sla_breaches: int
    alert_severity: dict[str, int]
    typology_breakdown: dict[str, int]
    top_alerts: list[TopAlert]


@dataclass(frozen=True)
class DashboardSummary:
    as_of: date | None
    scope: AnalyticsScope
    previous: Period
    kpis: Kpis
    previous_kpis: Kpis
    volume_by_hour: list[HourBucket]
    jurisdictions: list[JurisdictionRow]
    alerts: AlertPanels
    unavailable: tuple[str, ...] = UNAVAILABLE_PANELS


@dataclass(frozen=True)
class ScopeOptions:
    as_of: date | None
    countries: list[str]
    customer_types: list[str]  # only types that have customers

    @property
    def units(self) -> list[tuple[str, str]]:
        """(customer_type, label) for each unit that exists in the ledger."""
        return [(t, UNIT_LABELS[t]) for t in CUSTOMER_TYPES if t in self.customer_types]


SearchKind = Literal["transaction", "account", "customer"]


@dataclass(frozen=True)
class SearchHit:
    kind: SearchKind
    id: int
    label: str


# ---------- pure helpers ----------


def fill_hours(buckets: list[HourBucket]) -> list[HourBucket]:
    """All 24 UTC hours in order; hours with no transactions are zero."""
    by_hour = {b.hour: b for b in buckets}
    return [by_hour.get(h, HourBucket(h, 0, 0)) for h in range(24)]


def fill_days(points: list[TrendPoint], period: Period) -> list[TrendPoint]:
    """One point per day of the period; days with no transactions are zero."""
    by_day = {p.day: p for p in points}
    days = [period.start + timedelta(days=i) for i in range(period.days)]
    return [by_day.get(d, TrendPoint(d, 0, 0, 0)) for d in days]


def summarize_trend(points: list[TrendPoint]) -> TrendSummary:
    if not points:
        return TrendSummary(None, None)
    peak = max(points, key=lambda p: (p.high_cents, -p.day.toordinal()))
    first, last = points[0].high_cents, points[-1].high_cents
    change = (last - first) / first if first else None
    return TrendSummary(peak.day if peak.high_cents else None, change)


def parse_search_id(q: str | None) -> int:
    """The header search takes one numeric ID; the ledger stores no names."""
    text = (q or "").strip()
    if not text:
        raise InvalidLedgerQuery("Type a transaction, account or customer ID")
    try:
        value = int(text)
    except ValueError as exc:
        raise InvalidLedgerQuery("IDs only for now: type a transaction, account or customer ID") from exc
    if not INT64_MIN <= value <= INT64_MAX:
        raise InvalidLedgerQuery("ID is out of range")
    return value


class LedgerAnalytics(Protocol):
    def last_day(self) -> date | None: ...

    def kpis(self, scope: AnalyticsScope) -> Kpis: ...

    def volume_by_hour(self, scope: AnalyticsScope) -> list[HourBucket]: ...

    def jurisdictions(self, scope: AnalyticsScope) -> list[JurisdictionRow]: ...

    def alert_panels(self, scope: AnalyticsScope) -> AlertPanels: ...

    def risk_trend(self, scope: AnalyticsScope) -> list[TrendPoint]: ...

    def scope_options(self) -> ScopeOptions: ...

    def search(self, search_id: int) -> list[SearchHit]: ...


def build_dashboard(src: LedgerAnalytics, scope: AnalyticsScope, as_of: date | None) -> DashboardSummary:
    previous = scope.period.previous()
    return DashboardSummary(
        as_of=as_of,
        scope=scope,
        previous=previous,
        kpis=src.kpis(scope),
        previous_kpis=src.kpis(scope.with_period(previous)),
        volume_by_hour=fill_hours(src.volume_by_hour(scope)),
        jurisdictions=src.jurisdictions(scope),
        alerts=src.alert_panels(scope),
    )
