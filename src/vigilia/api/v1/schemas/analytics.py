"""Response schemas for the dashboard analytics endpoints.

Money is integer cents; IDs are strings (int64 loses precision in JavaScript).
Days are UTC calendar days; a period's end is exclusive.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel

from vigilia.domain.analytics import (
    AnalyticsScope,
    DashboardSummary,
    HourBucket,
    JurisdictionRow,
    Kpis,
    Period,
    ScopeOptions,
    SearchHit,
    TrendPoint,
    TrendSummary,
)


class PeriodOut(BaseModel):
    start: date
    end: date

    @classmethod
    def of(cls, p: Period) -> PeriodOut:
        return cls(start=p.start, end=p.end)


class ScopeOut(BaseModel):
    period: PeriodOut
    unit: str | None
    country: str | None

    @classmethod
    def of(cls, s: AnalyticsScope) -> ScopeOut:
        return cls(period=PeriodOut.of(s.period), unit=s.customer_type, country=s.country)


class KpisOut(BaseModel):
    tx_count: int
    volume_cents: int
    cross_border_count: int
    active_customers: int

    @classmethod
    def of(cls, k: Kpis) -> KpisOut:
        return cls(
            tx_count=k.tx_count, volume_cents=k.volume_cents,
            cross_border_count=k.cross_border_count, active_customers=k.active_customers,
        )  # fmt: skip


class HourOut(BaseModel):
    hour: int
    tx_count: int
    volume_cents: int

    @classmethod
    def of(cls, b: HourBucket) -> HourOut:
        return cls(hour=b.hour, tx_count=b.tx_count, volume_cents=b.volume_cents)


class JurisdictionOut(BaseModel):
    country: str
    tx_count: int
    volume_cents: int
    customers: int
    high_risk_customers: int
    high_risk_share: float

    @classmethod
    def of(cls, j: JurisdictionRow) -> JurisdictionOut:
        return cls(
            country=j.country, tx_count=j.tx_count, volume_cents=j.volume_cents, customers=j.customers,
            high_risk_customers=j.high_risk_customers, high_risk_share=j.high_risk_share,
        )  # fmt: skip


class DashboardOut(BaseModel):
    as_of: date | None
    scope: ScopeOut
    previous: PeriodOut
    kpis: KpisOut
    previous_kpis: KpisOut
    volume_by_hour: list[HourOut]
    jurisdictions: list[JurisdictionOut]
    unavailable: list[str]

    @classmethod
    def of(cls, d: DashboardSummary) -> DashboardOut:
        return cls(
            as_of=d.as_of, scope=ScopeOut.of(d.scope), previous=PeriodOut.of(d.previous),
            kpis=KpisOut.of(d.kpis), previous_kpis=KpisOut.of(d.previous_kpis),
            volume_by_hour=[HourOut.of(b) for b in d.volume_by_hour],
            jurisdictions=[JurisdictionOut.of(j) for j in d.jurisdictions],
            unavailable=list(d.unavailable),
        )  # fmt: skip


class JurisdictionsOut(BaseModel):
    as_of: date | None
    scope: ScopeOut
    items: list[JurisdictionOut]


class TrendPointOut(BaseModel):
    day: date
    high_cents: int
    medium_cents: int
    low_cents: int

    @classmethod
    def of(cls, p: TrendPoint) -> TrendPointOut:
        return cls(day=p.day, high_cents=p.high_cents, medium_cents=p.medium_cents, low_cents=p.low_cents)


class TrendSummaryOut(BaseModel):
    peak_day: date | None
    first_to_last_change: float | None

    @classmethod
    def of(cls, s: TrendSummary) -> TrendSummaryOut:
        return cls(peak_day=s.peak_day, first_to_last_change=s.first_to_last_change)


class RiskTrendOut(BaseModel):
    as_of: date | None
    scope: ScopeOut
    points: list[TrendPointOut]
    summary: TrendSummaryOut


class UnitOut(BaseModel):
    value: str  # the customer_type to send back as ?unit=
    label: str


class ScopeOptionsOut(BaseModel):
    as_of: date | None
    countries: list[str]
    units: list[UnitOut]

    @classmethod
    def of(cls, o: ScopeOptions) -> ScopeOptionsOut:
        return cls(
            as_of=o.as_of, countries=list(o.countries), units=[UnitOut(value=v, label=lb) for v, lb in o.units]
        )


class SearchHitOut(BaseModel):
    kind: str
    id: str
    label: str

    @classmethod
    def of(cls, h: SearchHit) -> SearchHitOut:
        return cls(kind=h.kind, id=str(h.id), label=h.label)


class SearchOut(BaseModel):
    items: list[SearchHitOut]
