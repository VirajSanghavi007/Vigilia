from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol

from .query import QueryResult

DEFAULT_HOT_DAYS = 90


@dataclass(frozen=True)
class SyncResult:
    transferred: int
    evicted: int
    last_id: int | None
    hot_start: date | None
    hot_end: date | None


@dataclass(frozen=True)
class TransferGraph:
    tier: Literal["hot", "cold"]
    graph: QueryResult


class LedgerGraphSync(Protocol):
    def run(self, days: int, progress: Callable[[str], None]) -> SyncResult: ...


class LedgerGraphReader(Protocol):
    def transfers(self, start: datetime, end: datetime, limit: int) -> TransferGraph: ...
