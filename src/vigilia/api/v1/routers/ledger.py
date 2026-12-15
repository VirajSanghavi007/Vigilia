"""Ledger endpoints behind the dashboard's Transactions and Customers pages.

Read-only. Lists use keyset pagination: pass back next_cursor to get the
following page; a cursor is only valid for the same sort order.

400 for a filter, page size or cursor that makes no sense; 503 when
Postgres is down or a query hit the statement timeout.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from vigilia.api.v1.schemas.ledger import (
    CustomerOut,
    CustomerPageOut,
    CustomerSummaryOut,
    TransactionOut,
    TransactionPageOut,
    TransactionSummaryOut,
)
from vigilia.api.v1.security import require_permission
from vigilia.domain.auth import LEDGER_READ
from vigilia.domain.ledger import (
    CustomerFilter,
    InvalidLedgerQuery,
    LedgerReader,
    LedgerUnavailable,
    TransactionFilter,
)
from vigilia.infra.db import get_ledger_reader

# Every ledger route needs ledger:read; a 401/403 happens before any query.
router = APIRouter(prefix="/v1", tags=["ledger"], dependencies=[Depends(require_permission(LEDGER_READ))])


def _http(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400 if isinstance(exc, InvalidLedgerQuery) else 503, detail=str(exc))


def parse_search(q: str | None) -> int | None:
    """The search box takes one numeric ID (transaction, account or customer)."""
    if q is None or not q.strip():
        return None
    try:
        return int(q.strip())
    except ValueError as exc:
        raise InvalidLedgerQuery("Search takes a numeric transaction, account or customer ID") from exc


def _blank_to_none(v: str | None) -> str | None:
    return v.strip() if v and v.strip() else None


def _country(v: str | None) -> str | None:
    v = _blank_to_none(v)
    return v.upper() if v else None


def transaction_filter(
    start: datetime | None = None,
    end: datetime | None = None,
    channel: list[str] = Query(default=[]),  # noqa: B008
    direction: Literal["inbound", "outbound", "internal"] | None = None,
    min_amount_cents: int | None = None,
    max_amount_cents: int | None = None,
    cross_border: bool | None = None,
    customer_id: int | None = None,
    q: str | None = Query(default=None, max_length=40),
    unit: str | None = Query(default=None, max_length=20),
    country: str | None = Query(default=None, max_length=4),
) -> TransactionFilter:
    try:
        return TransactionFilter(
            start=start, end=end, channels=tuple(channel), direction=direction,
            min_amount_cents=min_amount_cents, max_amount_cents=max_amount_cents,
            cross_border=cross_border, customer_id=customer_id, search_id=parse_search(q),
            customer_type=_blank_to_none(unit), country=_country(country),
        )  # fmt: skip
    except InvalidLedgerQuery as exc:
        raise _http(exc) from exc


def customer_filter(
    customer_type: list[str] = Query(default=[]),  # noqa: B008
    risk_tier: list[str] = Query(default=[]),  # noqa: B008
    q: str | None = Query(default=None, max_length=40),
    unit: str | None = Query(default=None, max_length=20),
    country: str | None = Query(default=None, max_length=4),
) -> CustomerFilter:
    # unit is the dashboard scope's customer type; it narrows customer_type.
    types = tuple(customer_type)
    scoped = _blank_to_none(unit)
    try:
        if scoped is not None:
            if types and scoped not in types:
                raise InvalidLedgerQuery("unit and customer_type do not overlap")
            types = (scoped,)
        return CustomerFilter(
            customer_types=types, risk_tiers=tuple(risk_tier), search_id=parse_search(q), country=_country(country)
        )
    except InvalidLedgerQuery as exc:
        raise _http(exc) from exc


@router.get("/transactions")
def list_transactions(
    flt: TransactionFilter = Depends(transaction_filter),  # noqa: B008
    limit: int = 50,
    cursor: str | None = Query(default=None, max_length=200),
    order: Literal["newest", "oldest"] = "newest",
    reader: LedgerReader = Depends(get_ledger_reader),  # noqa: B008
) -> TransactionPageOut:
    try:
        page = reader.list_transactions(flt, limit, cursor, newest_first=order == "newest")
    except (InvalidLedgerQuery, LedgerUnavailable) as exc:
        raise _http(exc) from exc
    return TransactionPageOut(items=[TransactionOut.of(r) for r in page.items], next_cursor=page.next_cursor)


@router.get("/transactions/summary")
def summarize_transactions(
    flt: TransactionFilter = Depends(transaction_filter),  # noqa: B008
    reader: LedgerReader = Depends(get_ledger_reader),  # noqa: B008
) -> TransactionSummaryOut:
    try:
        return TransactionSummaryOut.of(reader.summarize_transactions(flt))
    except (InvalidLedgerQuery, LedgerUnavailable) as exc:
        raise _http(exc) from exc


@router.get("/customers")
def list_customers(
    flt: CustomerFilter = Depends(customer_filter),  # noqa: B008
    limit: int = 50,
    cursor: str | None = Query(default=None, max_length=200),
    reader: LedgerReader = Depends(get_ledger_reader),  # noqa: B008
) -> CustomerPageOut:
    try:
        page = reader.list_customers(flt, limit, cursor)
    except (InvalidLedgerQuery, LedgerUnavailable) as exc:
        raise _http(exc) from exc
    return CustomerPageOut(items=[CustomerOut.of(r) for r in page.items], next_cursor=page.next_cursor)


@router.get("/customers/summary")
def summarize_customers(
    flt: CustomerFilter = Depends(customer_filter),  # noqa: B008
    reader: LedgerReader = Depends(get_ledger_reader),  # noqa: B008
) -> CustomerSummaryOut:
    try:
        return CustomerSummaryOut.of(reader.summarize_customers(flt))
    except (InvalidLedgerQuery, LedgerUnavailable) as exc:
        raise _http(exc) from exc
