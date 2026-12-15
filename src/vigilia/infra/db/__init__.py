"""Postgres access. The get_* factories are the only way application code
obtains these stores (same factory pattern as infra/graph)."""

from __future__ import annotations

from functools import lru_cache

from .alerts_repo import PostgresAlertRepository
from .analytics_repo import PostgresLedgerAnalytics
from .audit_repo import PostgresAuditLog
from .auth_repo import PostgresAuthStore
from .config import database_url
from .governance_repo import PostgresGovernanceStore
from .investigators_repo import PostgresInvestigatorRepository
from .ledger_repo import PostgresLedgerReader
from .pool import WritePool

__all__ = [
    "PostgresAuditLog",
    "PostgresAuthStore",
    "PostgresInvestigatorRepository",
    "PostgresLedgerAnalytics",
    "PostgresLedgerReader",
    "get_alert_repository",
    "get_audit_log",
    "get_auth_store",
    "get_governance_store",
    "get_investigator_repository",
    "get_ledger_analytics",
    "get_ledger_reader",
]


@lru_cache
def get_ledger_reader() -> PostgresLedgerReader:
    return PostgresLedgerReader(database_url())


@lru_cache
def get_ledger_analytics() -> PostgresLedgerAnalytics:
    # Shares the ledger reader's read-only pool: same session settings, one
    # set of connections for every ledger read.
    return PostgresLedgerAnalytics(get_ledger_reader())


@lru_cache
def _write_pool() -> WritePool:
    # One pool for auth and audit: both write small rows, and a login's
    # session and audit row already share a connection.
    return WritePool(database_url())


@lru_cache
def get_auth_store() -> PostgresAuthStore:
    return PostgresAuthStore(_write_pool())


@lru_cache
def get_audit_log() -> PostgresAuditLog:
    return PostgresAuditLog(_write_pool())


@lru_cache
def get_alert_repository() -> PostgresAlertRepository:
    return PostgresAlertRepository(_write_pool())


@lru_cache
def get_governance_store() -> PostgresGovernanceStore:
    return PostgresGovernanceStore(_write_pool())


@lru_cache
def get_investigator_repository() -> PostgresInvestigatorRepository:
    return PostgresInvestigatorRepository(_write_pool())
