"""Dashboard analytics: the Overview, risk map, risk trend, scope options and
header search. Read-only, all behind ledger:read.

Scope params on every aggregate: range (today|7d|mtd, resolved against the
ledger's last day, not the browser clock) or explicit start/end dates (end
exclusive, at most 31 days), unit (a customer type) and country.

400 for a scope or search that makes no sense; 404 when the ledger holds no
transactions to scope against; 503 when Postgres is down or a query hit the
statement timeout.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from vigilia.api.v1.schemas.analytics import (
    DashboardOut,
    JurisdictionOut,
    JurisdictionsOut,
    RiskTrendOut,
    ScopeOptionsOut,
    ScopeOut,
    SearchHitOut,
    SearchOut,
    TrendPointOut,
    TrendSummaryOut,
)
from vigilia.api.v1.security import require_permission
from vigilia.domain.analytics import (
    AnalyticsScope,
    LedgerAnalytics,
    NoLedgerData,
    build_dashboard,
    build_scope,
    parse_search_id,
    summarize_trend,
)
from vigilia.domain.auth import LEDGER_READ
from vigilia.domain.ledger import InvalidLedgerQuery, LedgerUnavailable
from vigilia.infra.db import get_ledger_analytics

router = APIRouter(prefix="/v1", tags=["analytics"], dependencies=[Depends(require_permission(LEDGER_READ))])

_ERRORS = (InvalidLedgerQuery, NoLedgerData, LedgerUnavailable)


def http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, InvalidLedgerQuery):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, NoLedgerData):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=503, detail=str(exc))


class ScopedRequest:
    """The scope a request asked for, resolved against the ledger's last day."""

    def __init__(self, scope: AnalyticsScope, as_of: date | None) -> None:
        self.scope = scope
        self.as_of = as_of


def scoped_request(
    range: str = Query(default="today", max_length=10),  # noqa: A002 (the public param name)
    unit: str | None = Query(default=None, max_length=20),
    country: str | None = Query(default=None, max_length=4),
    start: date | None = None,
    end: date | None = None,
    src: LedgerAnalytics = Depends(get_ledger_analytics),  # noqa: B008
) -> ScopedRequest:
    try:
        as_of = src.last_day()
        return ScopedRequest(build_scope(as_of, range, unit, country, start, end), as_of)
    except _ERRORS as exc:
        raise http_error(exc) from exc


@router.get("/dashboard")
@router.get("/analytics/dashboard")
def dashboard(
    req: ScopedRequest = Depends(scoped_request),  # noqa: B008
    src: LedgerAnalytics = Depends(get_ledger_analytics),  # noqa: B008
) -> DashboardOut:
    try:
        return DashboardOut.of(build_dashboard(src, req.scope, req.as_of))
    except _ERRORS as exc:
        raise http_error(exc) from exc


@router.get("/analytics/risk-by-jurisdiction")
def risk_by_jurisdiction(
    req: ScopedRequest = Depends(scoped_request),  # noqa: B008
    src: LedgerAnalytics = Depends(get_ledger_analytics),  # noqa: B008
) -> JurisdictionsOut:
    try:
        rows = src.jurisdictions(req.scope)
    except _ERRORS as exc:
        raise http_error(exc) from exc
    return JurisdictionsOut(
        as_of=req.as_of, scope=ScopeOut.of(req.scope), items=[JurisdictionOut.of(j) for j in rows]
    )


@router.get("/analytics/risk-trend")
def risk_trend(
    req: ScopedRequest = Depends(scoped_request),  # noqa: B008
    src: LedgerAnalytics = Depends(get_ledger_analytics),  # noqa: B008
) -> RiskTrendOut:
    try:
        points = src.risk_trend(req.scope)
    except _ERRORS as exc:
        raise http_error(exc) from exc
    return RiskTrendOut(
        as_of=req.as_of,
        scope=ScopeOut.of(req.scope),
        points=[TrendPointOut.of(p) for p in points],
        summary=TrendSummaryOut.of(summarize_trend(points)),
    )


@router.get("/scope-options")
def scope_options(src: LedgerAnalytics = Depends(get_ledger_analytics)) -> ScopeOptionsOut:  # noqa: B008
    try:
        return ScopeOptionsOut.of(src.scope_options())
    except _ERRORS as exc:
        raise http_error(exc) from exc


@router.get("/search")
def search(
    q: str | None = Query(default=None, max_length=40),
    src: LedgerAnalytics = Depends(get_ledger_analytics),  # noqa: B008
) -> SearchOut:
    try:
        hits = src.search(parse_search_id(q))
    except _ERRORS as exc:
        raise http_error(exc) from exc
    return SearchOut(items=[SearchHitOut.of(h) for h in hits])
