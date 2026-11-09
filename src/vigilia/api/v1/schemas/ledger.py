"""Response schemas for the ledger endpoints (Transactions / Customers pages).

IDs are int64 in the database and are sent as strings: JavaScript numbers
lose precision above 2**53. Money is integer cents, never floats.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel

from vigilia.domain.ledger import CustomerRow, CustomerSummary, TransactionRow, TransactionSummary


class TransactionOut(BaseModel):
    tx_id: str
    ts: datetime
    amount_cents: int
    currency: str
    channel: str
    direction: str
    customer_id: str
    customer_type: str
    account_id: str
    counterparty_account_id: str
    counterparty_account_type: str
    counterparty_internal: bool
    origin_country: str
    destination_country: str
    cross_border: bool

    @classmethod
    def of(cls, r: TransactionRow) -> TransactionOut:
        return cls(
            tx_id=str(r.tx_id), ts=r.ts, amount_cents=r.amount_cents, currency=r.currency,
            channel=r.channel, direction=r.direction, customer_id=str(r.customer_id),
            customer_type=r.customer_type, account_id=str(r.account_id),
            counterparty_account_id=str(r.counterparty_account_id),
            counterparty_account_type=r.counterparty_account_type,
            counterparty_internal=r.counterparty_internal, origin_country=r.origin_country,
            destination_country=r.destination_country, cross_border=r.cross_border,
        )  # fmt: skip


class TransactionPageOut(BaseModel):
    items: list[TransactionOut]
    next_cursor: str | None


class TransactionSummaryOut(BaseModel):
    count: int
    volume_cents: int
    cross_border_count: int
    cross_border_volume_cents: int
    first_ts: datetime | None
    last_ts: datetime | None

    @classmethod
    def of(cls, s: TransactionSummary) -> TransactionSummaryOut:
        return cls(**s.__dict__)


class CustomerOut(BaseModel):
    customer_id: str
    customer_type: str
    business_unit: str
    industry: str | None
    income_band: str
    onboard_date: date
    close_date: date | None
    home_branch: int
    risk_tier: str
    account_count: int
    tx_count: int
    last_tx_ts: datetime | None

    @classmethod
    def of(cls, r: CustomerRow) -> CustomerOut:
        return cls(**{**r.__dict__, "customer_id": str(r.customer_id)})


class CustomerPageOut(BaseModel):
    items: list[CustomerOut]
    next_cursor: str | None


class CustomerSummaryOut(BaseModel):
    count: int
    by_risk_tier: dict[str, int]
    by_type: dict[str, int]

    @classmethod
    def of(cls, s: CustomerSummary) -> CustomerSummaryOut:
        return cls(count=s.count, by_risk_tier=s.by_risk_tier, by_type=s.by_type)
