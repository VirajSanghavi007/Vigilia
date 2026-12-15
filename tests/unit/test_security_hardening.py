from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from tests.auth_fakes import PASSWORD

from vigilia.api.main import app
from vigilia.api.middleware import CSP, HSTS, security_headers
from vigilia.api.v1.routers.auth import TOO_MANY_ATTEMPTS
from vigilia.domain.audit import ACCESS_DENIED, LOGIN, LOGIN_FAILED
from vigilia.domain.auth import FAILURE_WINDOW, LOCKOUT, MAX_FAILED_LOGINS, locked_until
from vigilia.infra.login_attempts import InMemoryLoginAttempts

T = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def test_not_locked_below_the_limit():
    fails = [T - timedelta(minutes=i) for i in range(MAX_FAILED_LOGINS - 1)]
    assert locked_until(fails, T) is None


def test_locked_at_the_limit_until_lockout_after_last_failure():
    fails = [T - timedelta(minutes=i) for i in range(MAX_FAILED_LOGINS)]
    assert locked_until(fails, T) == T + LOCKOUT


def test_failures_outside_the_window_do_not_count():
    old = [T - FAILURE_WINDOW - timedelta(seconds=1)] * MAX_FAILED_LOGINS
    assert locked_until(old, T) is None


def test_lock_ends_once_lockout_has_passed():
    fails = [T] * MAX_FAILED_LOGINS
    assert locked_until(fails, T + LOCKOUT - timedelta(seconds=1)) == T + LOCKOUT
    assert locked_until(fails, T + LOCKOUT) is None


def test_in_memory_attempts_record_expire_and_clear():
    a = InMemoryLoginAttempts()
    a.record_failure("bob", T)
    a.record_failure("bob", T + timedelta(minutes=1))
    a.record_failure("eve", T)
    assert a.failures("bob", T + timedelta(minutes=2)) == [T, T + timedelta(minutes=1)]
    assert a.failures("bob", T + max(FAILURE_WINDOW, LOCKOUT) + timedelta(seconds=30)) == [T + timedelta(minutes=1)]
    a.clear("bob")
    assert a.failures("bob", T) == []
    assert a.failures("eve", T) == [T]


@pytest.fixture
def api(auth_api):
    auth_api.store.add_user("alice", "analyst")
    return auth_api


def fail(api, n, username="alice"):
    return [api.login(username, "wrong-password-123").status_code for _ in range(n)]


def test_fifth_failure_locks_the_account_with_429(api):
    assert fail(api, MAX_FAILED_LOGINS) == [401] * MAX_FAILED_LOGINS
    resp = api.login("alice", PASSWORD)  # even the right password is refused
    assert resp.status_code == 429
    assert resp.json()["detail"] == TOO_MANY_ATTEMPTS
    assert 0 < int(resp.headers["retry-after"]) <= int(LOCKOUT.total_seconds())
    last = api.audit.events[-1]
    assert (last.action, last.result, last.details) == (LOGIN_FAILED, "denied", {"reason": "locked_out"})


def test_lockout_lifts_after_the_lockout_period(api):
    fail(api, MAX_FAILED_LOGINS)
    api.clock.advance(seconds=LOCKOUT.total_seconds())
    resp = api.login("alice", PASSWORD)
    assert resp.status_code == 200
    assert api.audit.events[-1].action == LOGIN


def test_success_clears_earlier_failures(api):
    fail(api, MAX_FAILED_LOGINS - 1)
    assert api.login("alice", PASSWORD).status_code == 200
    assert fail(api, MAX_FAILED_LOGINS - 1) == [401] * (MAX_FAILED_LOGINS - 1)
    assert api.login("alice", PASSWORD).status_code == 200


def test_lockout_is_per_username(api):
    api.store.add_user("bob", "analyst")
    fail(api, MAX_FAILED_LOGINS, "alice")
    assert api.login("bob", PASSWORD).status_code == 200


def test_unknown_usernames_lock_too(api):
    fail(api, MAX_FAILED_LOGINS, "ghost")
    assert api.login("ghost", "anything-at-all").status_code == 429

GRAPH_CALLS = [("get", "/v1/graph/schema", None), ("post", "/v1/graph/query", {"cypher": "MATCH (n) RETURN n"})]
INGEST_CALLS = [("post", "/v1/ingest/transaction", {"tx_id": "1", "tx_class": "licit"})]


@pytest.mark.parametrize(("method", "path", "body"), GRAPH_CALLS + INGEST_CALLS)
def test_graph_and_ingest_need_sign_in(method, path, body):
    resp = getattr(TestClient(app), method)(path, **({"json": body} if body else {}))
    assert resp.status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), GRAPH_CALLS + INGEST_CALLS)
def test_signed_in_without_permission_is_403_and_audited(api, method, path, body):
    api.store.add_user("nora", "nobody")
    assert api.login("nora", PASSWORD).status_code == 200
    resp = getattr(api.client, method)(path, **({"json": body} if body else {}))
    assert resp.status_code == 403
    last = api.audit.events[-1]
    assert last.action == ACCESS_DENIED
    assert last.details["permission"] == ("ingest:write" if "ingest" in path else "graph:read")


def test_analyst_may_not_ingest(api):
    assert api.login("alice", PASSWORD).status_code == 200
    resp = api.client.post("/v1/ingest/transaction", json={"tx_id": "1", "tx_class": "licit"})
    assert resp.status_code == 403


def test_security_headers_on_api_responses():
    resp = TestClient(app).get("/health")
    assert resp.headers["content-security-policy"] == CSP
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert "strict-transport-security" not in resp.headers


def test_hsts_only_over_https():
    resp = TestClient(app, base_url="https://testserver").get("/health")
    assert resp.headers["strict-transport-security"] == HSTS


def test_docs_pages_skip_csp_but_keep_the_rest():
    h = security_headers("/docs", https=False)
    assert "Content-Security-Policy" not in h
    assert h["X-Frame-Options"] == "DENY"
    assert security_headers("/v1/alerts", https=False)["Content-Security-Policy"] == CSP


def test_headers_also_on_errors():
    resp = TestClient(app).get("/v1/graph/schema")
    assert resp.status_code == 401
    assert resp.headers["content-security-policy"] == CSP


def test_migration_0005_seeds_and_removes_the_new_permissions(monkeypatch):
    import importlib

    mig = importlib.import_module("vigilia.infra.db.migrations.versions.0005_graph_ingest_permissions")
    ran = []
    monkeypatch.setattr(mig.op, "execute", ran.append, raising=False)
    mig.upgrade()
    mig.downgrade()
    up, down = ran
    for needle in ("'graph:read'", "'ingest:write'", "('admin', 'ingest:write')", "('analyst', 'graph:read')"):
        assert needle in up
    assert "DELETE FROM permissions" in down and "DELETE FROM roles WHERE role = 'admin'" in down
