"""Integration tests: migration 0003, PostgresAuthStore, PostgresAuditLog and
the auth/audit API against a real Postgres.

Requires `docker compose up -d postgres` locally (CI starts a postgres:16
container). An unreachable server fails loudly, never skips.

Each module run gets its own scratch database (`vigilia_test_<worker>_auth`),
dropped and recreated, so the dev database is never touched.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import argon2
import psycopg2
import psycopg2.errors
import pytest
from fastapi.testclient import TestClient
from tests.integration.test_ledger_postgres_integration import (  # noqa: F401 (fixtures)
    fresh_database,
    postgres_available,
    require_postgres,
)

from vigilia.api.main import app
from vigilia.api.v1.security import get_now
from vigilia.domain.audit import (
    ACCESS_DENIED,
    LOGIN,
    LOGIN_FAILED,
    LOGOUT,
    SESSION_REVOKED,
    USER_CREATED,
    AuditFilter,
    NewAuditEvent,
)
from vigilia.domain.auth import InvalidNewUser, hash_token, new_token
from vigilia.infra.db import PostgresAuditLog, PostgresAuthStore, get_audit_log, get_auth_store
from vigilia.infra.db.migrate import downgrade_to, upgrade_to_head
from vigilia.infra.db.pool import WritePool
from vigilia.infra.db.users import create_user
from vigilia.infra.passwords import Argon2PasswordHasher, get_password_hasher

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
PASSWORD = "correct horse battery"  # noqa: S105 (test fixture)
CHEAP = Argon2PasswordHasher(argon2.PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


@pytest.fixture(scope="module")
def db_url(require_postgres):  # noqa: F811
    url = fresh_database("auth")
    upgrade_to_head(url)
    return url


@pytest.fixture
def stores(db_url):
    """Fresh tables per test: TRUNCATE is blocked on audit_events by design,
    so the trigger is disabled for the reset only (as the table owner)."""
    with psycopg2.connect(db_url) as conn, conn.cursor() as cur:
        cur.execute("ALTER TABLE audit_events DISABLE TRIGGER USER")
        cur.execute("TRUNCATE audit_events, sessions, user_roles, users RESTART IDENTITY CASCADE")
        cur.execute("ALTER TABLE audit_events ENABLE TRIGGER USER")
    conn.close()
    pool = WritePool(db_url)
    yield PostgresAuthStore(pool), PostgresAuditLog(pool)
    pool.close()


def make_user(store, username="alice", roles=("analyst",), now=T0) -> int:
    return create_user(store, CHEAP, username, username.title(), f"{username}@example.com", roles, PASSWORD, now)


def ev(i=0, **kw) -> NewAuditEvent:
    return NewAuditEvent(**({"occurred_at": T0 + timedelta(seconds=i), "action": LOGIN_FAILED, "result": "failure"} | kw))


class TestMigration:
    def test_seeded_roles_and_permissions(self, stores):
        store, _ = stores
        assert store.known_roles() == {"admin", "analyst", "auditor"}
        assert [p.permission for p in store.all_permissions()] == ["alerts:read", "alerts:write", "audit:read", "auth:mfa_policy", "graph:read", "ingest:write", "ledger:read"]

    def test_downgrade_and_upgrade_round_trip(self, db_url, stores):
        downgrade_to("0002", db_url)
        with psycopg2.connect(db_url) as conn, conn.cursor() as cur:
            cur.execute("SELECT to_regclass('audit_events'), to_regclass('users'), to_regclass('transactions')")
            assert cur.fetchone()[:2] == (None, None)
        conn.close()
        upgrade_to_head(db_url)
        assert stores[0].known_roles() == {"admin", "analyst", "auditor"}


class TestAuthStore:
    def test_create_user_and_find(self, stores):
        store, log = stores
        uid = make_user(store, roles=("auditor", "analyst"))
        u = store.find_login_user("alice")
        assert (u.user_id, u.username, u.disabled) == (uid, "alice", False)
        assert CHEAP.verify(u.password_hash, PASSWORD)
        assert store.find_login_user("nobody") is None
        (e,) = log.list_events(AuditFilter(), 10).items
        assert (e.action, e.target, e.details["roles"]) == (USER_CREATED, "alice", "analyst,auditor")

    def test_duplicate_username_is_invalid_and_writes_no_audit_row(self, stores):
        store, log = stores
        make_user(store)
        with pytest.raises(InvalidNewUser, match="already exists"):
            make_user(store)
        assert log.verify().checked == 1

    def test_session_lifecycle(self, stores):
        store, log = stores
        uid = make_user(store, roles=("auditor",))
        token = new_token()
        rec = store.create_session(uid, hash_token(token), "Chrome on Windows", "10.0.0.1", T0,
                                   NewAuditEvent(occurred_at=T0, action=LOGIN, result="success", actor_user_id=uid))  # fmt: skip
        principal, srec, disabled = store.principal_for_token(hash_token(token))
        assert (principal.username, principal.session_id, disabled) == ("alice", rec.session_id, False)
        assert principal.permissions == frozenset({"alerts:read", "alerts:write", "audit:read", "graph:read", "ledger:read"})
        assert principal.last_login_at == T0
        assert (srec.device, srec.ip, srec.started_at) == ("Chrome on Windows", "10.0.0.1", T0)
        assert store.principal_for_token(hash_token("other")) is None
        assert log.list_events(AuditFilter(actions=(LOGIN,)), 10).items[0].session_id == rec.session_id

        store.touch_session(rec.session_id, T0 + timedelta(minutes=5))
        assert store.list_sessions(uid)[0].last_active_at == T0 + timedelta(minutes=5)

        audit = NewAuditEvent(occurred_at=T0, action=SESSION_REVOKED, result="success", target=rec.session_id)
        assert store.revoke_session(uid + 1, rec.session_id, T0, audit) is False  # not theirs
        assert store.revoke_session(uid, rec.session_id, T0 + timedelta(minutes=6), audit) is True
        assert store.revoke_session(uid, rec.session_id, T0, audit) is False  # already revoked
        assert store.list_sessions(uid) == []
        assert store.principal_for_token(hash_token(token))[1].revoked_at == T0 + timedelta(minutes=6)
        store.touch_session(rec.session_id, T0 + timedelta(hours=1))  # no effect once revoked
        assert store.principal_for_token(hash_token(token))[1].last_active_at == T0 + timedelta(minutes=5)
        assert log.verify().ok and log.verify().checked == 3

    def test_only_the_token_hash_is_stored(self, db_url, stores):
        store, _ = stores
        uid = make_user(store)
        token = new_token()
        store.create_session(uid, hash_token(token), "d", None, T0, ev(action=LOGIN, result="success"))
        with psycopg2.connect(db_url) as conn, conn.cursor() as cur:
            cur.execute("SELECT token_hash FROM sessions")
            assert bytes(cur.fetchone()[0]) == hash_token(token)
            cur.execute("SELECT count(*) FROM sessions WHERE position(convert_to(%s, 'UTF8') in token_hash) > 0", (token,))
            assert cur.fetchone()[0] == 0
        conn.close()


class TestAuditLog:
    @pytest.mark.parametrize(
        "statement",
        ["UPDATE audit_events SET result = 'success'", "DELETE FROM audit_events", "TRUNCATE audit_events"],
    )
    def test_append_only(self, db_url, stores, statement):
        stores[1].append(ev())
        conn = psycopg2.connect(db_url)
        try:
            with conn.cursor() as cur, pytest.raises(psycopg2.errors.RaiseException, match="append-only"):
                cur.execute(statement)
        finally:
            conn.close()
        assert stores[1].verify().checked == 1

    def test_round_trip_matches_the_sealed_event(self, stores):
        _, log = stores
        sealed = log.append(ev(target="t", ip="10.0.0.1", user_agent="ua", actor_username="bob",
                               session_id="00000000-0000-0000-0000-000000000001", details={"reason": "x", "n": 3, "b": True, "z": None}))  # fmt: skip
        got, prev = log.get_with_previous(1)
        assert got == sealed and prev is None
        assert log.get_with_previous(2) is None

    def test_list_filters_and_pages(self, stores):
        _, log = stores
        for i in range(5):
            log.append(ev(i, actor_username="bob" if i % 2 else "amy"))
        log.append(ev(9, action=ACCESS_DENIED, result="denied", actor_username="amy"))
        page = log.list_events(AuditFilter(), 4)
        assert [e.event_id for e in page.items] == [6, 5, 4, 3]
        assert [e.event_id for e in log.list_events(AuditFilter(), 4, page.next_cursor).items] == [2, 1]
        assert [e.event_id for e in log.list_events(AuditFilter(actor="bob"), 10).items] == [4, 2]
        assert [e.event_id for e in log.list_events(AuditFilter(result="denied"), 10).items] == [6]
        assert [e.event_id for e in log.list_events(AuditFilter(actions=(ACCESS_DENIED, LOGIN)), 10).items] == [6]
        flt = AuditFilter(start=T0 + timedelta(seconds=1), end=T0 + timedelta(seconds=3))
        assert [e.event_id for e in log.list_events(flt, 10).items] == [3, 2]

    def test_concurrent_appends_keep_one_valid_chain(self, stores):
        _, log = stores
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: log.append(ev(i)), range(80)))
        report = log.verify()
        assert (report.ok, report.checked, report.head_event_id) == (True, 80, 80)

    def test_verify_finds_a_row_edited_behind_the_trigger(self, db_url, stores):
        _, log = stores
        for i in range(3):
            log.append(ev(i))
        with psycopg2.connect(db_url) as conn, conn.cursor() as cur:
            cur.execute("ALTER TABLE audit_events DISABLE TRIGGER USER")
            cur.execute("UPDATE audit_events SET actor_username = 'mallory' WHERE event_id = 2")
            cur.execute("ALTER TABLE audit_events ENABLE TRIGGER USER")
        conn.close()
        r = log.verify()
        assert (r.ok, r.checked, r.first_bad_event_id) == (False, 1, 2)
        assert log.get_with_previous(2)[0].actor_username == "mallory"


class TestApi:
    @pytest.fixture
    def client(self, stores):
        store, log = stores
        now = {"t": T0}
        app.dependency_overrides[get_auth_store] = lambda: store
        app.dependency_overrides[get_audit_log] = lambda: log
        app.dependency_overrides[get_password_hasher] = lambda: CHEAP
        app.dependency_overrides[get_now] = lambda: now["t"]
        try:
            with TestClient(app, base_url="https://testserver") as c:
                c.now = now
                yield c
        finally:
            app.dependency_overrides.clear()

    def test_sign_in_audit_and_sign_out_with_real_cookies(self, client, stores):
        store, log = stores
        make_user(store, "olga", ("auditor",))
        make_user(store, "alice", ("analyst",))
        assert client.post("/v1/auth/login", json={"username": "olga", "password": "nope"}).status_code == 401
        r = client.post("/v1/auth/login", json={"username": "olga", "password": PASSWORD})
        assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
        assert client.get("/v1/me").json()["permissions"] == ["alerts:read", "alerts:write", "audit:read", "graph:read", "ledger:read"]
        sid = r.json()["session_id"]
        assert [s["session_id"] for s in client.get("/v1/me/sessions").json()] == [sid]

        with TestClient(app, base_url="https://testserver") as other:
            assert other.post("/v1/auth/login", json={"username": "alice", "password": PASSWORD}).status_code == 200
            assert other.get("/v1/audit").status_code == 403

        events = client.get("/v1/audit").json()["items"]
        assert [e["action"] for e in events] == [ACCESS_DENIED, LOGIN, LOGIN, LOGIN_FAILED, USER_CREATED, USER_CREATED]
        assert events[0]["target"] == "GET /v1/audit"
        assert client.get("/v1/audit/verify").json()["ok"] is True
        assert client.get(f"/v1/audit/{events[-1]['event_id']}").json()["check"]["ok"] is True

        client.now["t"] = T0 + timedelta(minutes=2)
        assert client.post("/v1/auth/logout").status_code == 204
        assert client.get("/v1/me").status_code == 401
        assert log.list_events(AuditFilter(), 1).items[0].action == LOGOUT
        assert log.verify().ok

    def test_idle_session_is_refused(self, client, stores):
        make_user(stores[0])
        client.post("/v1/auth/login", json={"username": "alice", "password": PASSWORD})
        client.now["t"] = T0 + timedelta(minutes=16)
        assert client.get("/v1/me").json()["detail"] == "Session expired after 15 minutes without activity"
