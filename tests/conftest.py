"""Shared fixtures.

auth_api: the real app over in-memory auth and audit stores, for testing
sign-in, sessions and permissions through real cookies.

signed_in: stand in for the session cookie when a test is about something
else (the ledger, say). Auth itself is tested without it, through real
cookies, in tests/unit/test_auth_router.py and the Postgres integration
tests.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest

from vigilia.domain.auth import LEDGER_READ, Principal


def make_principal(*permissions: str, username: str = "alice", user_id: int = 1) -> Principal:
    return Principal(
        user_id=user_id, username=username, display_name=username.title(), email=None,
        roles=frozenset({"analyst"}), permissions=frozenset(permissions),
        session_id="00000000-0000-4000-8000-000000000001",
        created_at=datetime(2026, 1, 1, tzinfo=UTC), last_login_at=None,
    )  # fmt: skip


@pytest.fixture
def sign_in() -> Iterator[Callable[..., Principal]]:
    """sign_in(*permissions) makes every request act as that principal."""
    from vigilia.api.main import app
    from vigilia.api.v1.security import current_principal

    def _sign_in(*permissions: str, **kw) -> Principal:
        p = make_principal(*permissions, **kw)
        app.dependency_overrides[current_principal] = lambda: p
        return p

    yield _sign_in
    app.dependency_overrides.pop(current_principal, None)


@pytest.fixture
def signed_in(sign_in) -> Principal:
    """An analyst: may read the ledger, nothing else."""
    return sign_in(LEDGER_READ)


@pytest.fixture
def auth_api():
    """The app with in-memory auth, audit and hasher (tests/auth_fakes.py)
    and a movable clock. Requests carry real session cookies."""
    from fastapi.testclient import TestClient
    from tests.auth_fakes import AuthApi, Clock, FakeAuditLog, FakeAuthStore, FakeHasher

    from vigilia.api.main import app
    from vigilia.api.v1.security import get_now
    from vigilia.infra.db import get_audit_log, get_auth_store
    from vigilia.infra.login_attempts import InMemoryLoginAttempts, get_login_attempts
    from vigilia.infra.passwords import get_password_hasher

    audit = FakeAuditLog()
    store = FakeAuthStore(audit)
    hasher = FakeHasher()
    clock = Clock()
    attempts = InMemoryLoginAttempts()
    overrides = {
        get_auth_store: lambda: store,
        get_audit_log: lambda: audit,
        get_password_hasher: lambda: hasher,
        get_now: lambda: clock.now,
        get_login_attempts: lambda: attempts,
    }
    app.dependency_overrides.update(overrides)
    # https: the session cookie is Secure, and a client only returns it over TLS.
    with TestClient(app, base_url="https://testserver") as client:
        yield AuthApi(client, store, audit, hasher, clock)
    for dep in overrides:
        app.dependency_overrides.pop(dep, None)
