"""Graph store factory.

MemgraphStore is the only backend right now. Nothing else in the codebase
should instantiate MemgraphStore directly — call get_graph_store(), so
swapping backends later is a change to this one function, not a hunt
through every call site (same pattern as ml/registry/get_registry()).
"""

from __future__ import annotations

import os
from functools import lru_cache

from vigilia.infra.db.config import database_url

from .ledger_sync import MemgraphLedger
from .memgraph_client import MemgraphStore
from .memgraph_query import MemgraphQueryStore

__all__ = ["MemgraphQueryStore", "MemgraphStore", "get_graph_query_store", "get_graph_store"]


@lru_cache
def get_graph_store() -> MemgraphStore:
    uri = os.environ.get("MEMGRAPH_URI", "bolt://localhost:7687")
    store = MemgraphStore(uri)
    # Was previously never called anywhere — a real deployment would run
    # fully unindexed until someone did this manually. lru_cache makes this
    # a one-time cost on first use, not per-request.
    store.ensure_constraints()
    return store


@lru_cache
def get_graph_query_store() -> MemgraphQueryStore:
    # Same Memgraph as get_graph_store(), but its own read-only client for
    # the explorer (see memgraph_query.py). No ensure_constraints(): the
    # read side must not issue schema writes.
    return MemgraphQueryStore(os.environ.get("MEMGRAPH_URI", "bolt://localhost:7687"))


@lru_cache
def get_ledger_graph_reader() -> MemgraphLedger:
    return MemgraphLedger(database_url(), os.environ.get("MEMGRAPH_URI", "bolt://127.0.0.1:7687"))
