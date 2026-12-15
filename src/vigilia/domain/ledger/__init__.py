"""Ledger read side: the bank's customers and its transaction event log.

What the Transactions and Customers pages may ask for, independent of where
it is stored. infra/db/ implements LedgerReader against Postgres.

Perspective rule. Every transaction touches at least one of our accounts
(the generator never produces external-to-external transfers). A row is
shown from the bank's side:
  - ours -> external: "outbound", customer = the sender's owner
  - external -> ours: "inbound",  customer = the receiver's owner
  - ours -> ours:     "internal", customer = the sender's owner
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Generic, Literal, Protocol, TypeVar

Direction = Literal["inbound", "outbound", "internal"]
DIRECTIONS: tuple[Direction, ...] = ("inbound", "outbound", "internal")
CHANNELS = (
    "ach",
    "card",
    "cash_deposit",
    "cash_withdrawal",
    "check",
    "internal_transfer",
    "p2p",
    "wire_domestic",
    "wire_international",
)
CUSTOMER_TYPES = ("individual", "corporate", "msb")
RISK_TIERS = ("low", "medium", "high")
MAX_PAGE_SIZE = 200

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_COUNTRY = re.compile(r"[A-Z]{2}")


def check_country(country: str | None) -> None:
    if country is not None and not _COUNTRY.fullmatch(country):
        raise InvalidLedgerQuery("country must be a two-letter ISO code")


class LedgerUnavailable(Exception):
    """The ledger store cannot be reached."""


class InvalidLedgerQuery(ValueError):
    """A filter, page size or cursor the caller sent makes no sense."""


T = TypeVar("T")


@dataclass(frozen=True)
class Page(Generic[T]):
    items: list[T]
    next_cursor: str | None


# ---------- cursor ----------
# Keyset pagination: the cursor carries the sort key of the last row served.
# Opaque to clients; integers only, so it cannot smuggle SQL.


def encode_cursor(*parts: int) -> str:
    raw = ":".join(str(int(p)) for p in parts).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, n_parts: int) -> tuple[int, ...]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        parts = tuple(int(p) for p in raw.split(":"))
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise InvalidLedgerQuery("Malformed page cursor") from exc
    if len(parts) != n_parts:
        raise InvalidLedgerQuery("Malformed page cursor")
    return parts


def to_micros(ts: datetime) -> int:
    if ts.tzinfo is None:
        raise InvalidLedgerQuery("Timestamps must be timezone-aware (UTC)")
    return (ts - _EPOCH) // timedelta(microseconds=1)


def from_micros(us: int) -> datetime:
    return _EPOCH + timedelta(microseconds=us)


# ---------- transactions ----------


@dataclass(frozen=True)
class TransactionRow:
    tx_id: int
    ts: datetime
    amount_cents: int
    currency: str
    channel: str
    direction: Direction
    customer_id: int
    customer_type: str
    account_id: int
    counterparty_account_id: int
    counterparty_account_type: str
    counterparty_internal: bool
    origin_country: str
    destination_country: str

    @property
    def cross_border(self) -> bool:
        return self.origin_country != self.destination_country


@dataclass(frozen=True)
class TransactionFilter:
    start: datetime | None = None  # inclusive
    end: datetime | None = None  # exclusive
    channels: tuple[str, ...] = ()
    direction: Direction | None = None
    min_amount_cents: int | None = None
    max_amount_cents: int | None = None
    cross_border: bool | None = None
    customer_id: int | None = None
    # One numeric ID matched against transaction, account and customer IDs.
    search_id: int | None = None
    # Dashboard scope: the owning side's customer type and account country.
    customer_type: str | None = None
    country: str | None = None

    def __post_init__(self) -> None:
        if self.customer_type is not None and self.customer_type not in CUSTOMER_TYPES:
            raise InvalidLedgerQuery(f"Unknown customer type: {self.customer_type}")
        check_country(self.country)
        for ts in (self.start, self.end):
            if ts is not None and ts.tzinfo is None:
                raise InvalidLedgerQuery("Timestamps must be timezone-aware (UTC)")
        if self.start and self.end and self.start >= self.end:
            raise InvalidLedgerQuery("start must be before end")
        unknown = sorted(set(self.channels) - set(CHANNELS))
        if unknown:
            raise InvalidLedgerQuery(f"Unknown channel(s): {', '.join(unknown)}")
        if self.direction is not None and self.direction not in DIRECTIONS:
            raise InvalidLedgerQuery(f"Unknown direction: {self.direction}")
        for v in (self.min_amount_cents, self.max_amount_cents):
            if v is not None and v < 0:
                raise InvalidLedgerQuery("Amounts cannot be negative")
        if (
            self.min_amount_cents is not None
            and self.max_amount_cents is not None
            and self.min_amount_cents > self.max_amount_cents
        ):
            raise InvalidLedgerQuery("min amount is above max amount")


@dataclass(frozen=True)
class TransactionSummary:
    count: int
    volume_cents: int
    cross_border_count: int
    cross_border_volume_cents: int
    first_ts: datetime | None
    last_ts: datetime | None


# Cursor layout: (newest_first flag, ts in microseconds, tx_id). The flag stops
# a cursor taken in one sort order being replayed in the other.
def transaction_cursor(row: TransactionRow, newest_first: bool) -> str:
    return encode_cursor(int(newest_first), to_micros(row.ts), row.tx_id)


def parse_transaction_cursor(cursor: str, newest_first: bool) -> tuple[datetime, int]:
    flag, us, tx_id = decode_cursor(cursor, 3)
    if flag != int(newest_first):
        raise InvalidLedgerQuery("Page cursor belongs to the other sort order")
    return from_micros(us), tx_id


# ---------- customers ----------


@dataclass(frozen=True)
class CustomerRow:
    customer_id: int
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


@dataclass(frozen=True)
class CustomerFilter:
    customer_types: tuple[str, ...] = ()
    risk_tiers: tuple[str, ...] = ()
    search_id: int | None = None
    # Customers holding at least one account in this country.
    country: str | None = None

    def __post_init__(self) -> None:
        check_country(self.country)
        bad = sorted(set(self.customer_types) - set(CUSTOMER_TYPES))
        if bad:
            raise InvalidLedgerQuery(f"Unknown customer type(s): {', '.join(bad)}")
        bad = sorted(set(self.risk_tiers) - set(RISK_TIERS))
        if bad:
            raise InvalidLedgerQuery(f"Unknown risk tier(s): {', '.join(bad)}")


@dataclass(frozen=True)
class CustomerSummary:
    count: int
    by_risk_tier: dict[str, int] = field(default_factory=dict)
    by_type: dict[str, int] = field(default_factory=dict)


def risk_rank(tier: str) -> int:
    """Sort key matching the customers.risk_rank column: high first."""
    return RISK_TIERS.index(tier) + 1


# Cursor layout: (risk rank, customer_id); order is rank desc, id asc.
def customer_cursor(row: CustomerRow) -> str:
    return encode_cursor(risk_rank(row.risk_tier), row.customer_id)


def parse_customer_cursor(cursor: str) -> tuple[int, int]:
    rank, customer_id = decode_cursor(cursor, 2)
    if not 1 <= rank <= len(RISK_TIERS):
        raise InvalidLedgerQuery("Malformed page cursor")
    return rank, customer_id


def check_page_size(limit: int) -> int:
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise InvalidLedgerQuery(f"limit must be between 1 and {MAX_PAGE_SIZE}")
    return limit


class LedgerReader(Protocol):
    def list_transactions(
        self, flt: TransactionFilter, limit: int, cursor: str | None = None, newest_first: bool = True
    ) -> Page[TransactionRow]: ...

    def summarize_transactions(self, flt: TransactionFilter) -> TransactionSummary: ...

    def list_customers(
        self, flt: CustomerFilter, limit: int, cursor: str | None = None
    ) -> Page[CustomerRow]: ...

    def summarize_customers(self, flt: CustomerFilter) -> CustomerSummary: ...
