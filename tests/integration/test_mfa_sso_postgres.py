from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import uuid4

import psycopg2
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg2 import sql
from tests.auth_fakes import PASSWORD, Clock, FakeHasher
from tests.oidc_fake import CONFIG, FakeIdp

from vigilia.api.main import app
from vigilia.api.v1.routers import auth
from vigilia.api.v1.security import get_now
from vigilia.domain.audit import USER_CREATED, NewAuditEvent
from vigilia.domain.auth import NewUser, hash_token
from vigilia.domain.auth.factors import totp_code
from vigilia.infra.db import PostgresAuditLog, PostgresAuthStore, get_audit_log, get_auth_store
from vigilia.infra.db.config import database_url
from vigilia.infra.db.migrate import downgrade_to, upgrade_to_head
from vigilia.infra.db.pool import WritePool
from vigilia.infra.login_attempts import InMemoryLoginAttempts, get_login_attempts
from vigilia.infra.passwords import get_password_hasher

LOGIN_BODY = {"username": "alice", "password": PASSWORD}


class SchemaPool(WritePool):
    def __init__(self, url, schema):
        super().__init__(url)
        self.schema = schema

    @contextmanager
    def transaction(self, unavailable):
        with super().transaction(unavailable) as cur:
            cur.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(self.schema)))
            yield cur


@pytest.fixture
def postgres_available():
    url = database_url()
    try:
        admin = psycopg2.connect(url, connect_timeout=3)
    except psycopg2.OperationalError:
        pytest.skip("Postgres is not reachable")
    schema = f"mfa_sso_test_{uuid4().hex}"
    with closing(admin):
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        pool = SchemaPool(url, schema)
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query))
        query["options"] = f"-c search_path={schema}"
        migration_url = parts._replace(query=urlencode(query)).geturl()
        try:
            upgrade_to_head(migration_url)
            yield pool, migration_url
        finally:
            pool.close()
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def postgres_auth(postgres_available, monkeypatch):
    pool, _ = postgres_available
    store, audit = PostgresAuthStore(pool), PostgresAuditLog(pool)
    clock, hasher, attempts = Clock(), FakeHasher(), InMemoryLoginAttempts()
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(auth, "mfa_cipher", lambda: cipher)
    for dep, provide in {
        get_auth_store: lambda: store, get_audit_log: lambda: audit, get_login_attempts: lambda: attempts,
        get_password_hasher: lambda: hasher,
    }.items():
        monkeypatch.setitem(app.dependency_overrides, dep, provide)
    monkeypatch.setitem(app.dependency_overrides, get_now, lambda: clock.now)

    def add_user(username, email, *roles):
        user = NewUser(username, username.title(), email, roles, hasher.hash(PASSWORD))
        return store.create_user(user, NewAuditEvent(clock.now, USER_CREATED, "success"))

    add_user("alice", "Alice@Example.com", "analyst")
    add_user("operator", "operator@example.com", "admin")
    return pool, audit, clock, add_user


def client():
    return TestClient(app, base_url="https://testserver")


def test_concurrent_totp_replay_and_recovery_consumption(postgres_auth):
    pool, audit, clock, _ = postgres_auth
    with client() as alice, client() as admin, client() as racer:
        assert alice.post("/v1/auth/login", json=LOGIN_BODY).status_code == 200
        assert admin.post("/v1/auth/login", json={**LOGIN_BODY, "username": "operator"}).status_code == 200
        assert admin.put("/v1/auth/roles/analyst/mfa", json={"required": True}).status_code == 204
        assert alice.get("/v1/me/permissions").status_code == 403
        setup = alice.post("/v1/me/mfa/setup", json={"password": PASSWORD}).json()
        secret = setup["secret"]
        step = int(clock.now.timestamp()) // 30
        recovery = alice.post("/v1/me/mfa/confirm", json={"code": totp_code(secret, step)}).json()["recovery_codes"]
        with pool.transaction(RuntimeError) as cur:
            cur.execute("SELECT totp_secret, totp_pending, totp_last_step FROM users WHERE username = 'alice'")
            encrypted, pending, used = cur.fetchone()
            assert auth.mfa_cipher().decrypt(bytes(encrypted)) == secret.encode()
            assert pending is None and used == step
            cur.execute("SELECT code_hash FROM mfa_recovery_codes")
            assert {bytes(row[0]) for row in cur.fetchall()} == {hash_token(code) for code in recovery}

        alice.post("/v1/auth/logout")
        for browser in (alice, racer):
            assert browser.post("/v1/auth/login", json=LOGIN_BODY).json() == {"mfa_required": True}
        assert alice.post("/v1/auth/mfa/verify", json={"code": totp_code(secret, step)}).status_code == 401
        clock.advance(seconds=30)
        current = totp_code(secret, step + 1)
        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = [executor.submit(browser.post, "/v1/auth/mfa/verify", json={"code": current})
                        for browser in (alice, racer)]
            assert sorted(request.result().status_code for request in requests) == [200, 401]
        for browser in (alice, racer):
            browser.post("/v1/auth/logout")
            assert browser.post("/v1/auth/login", json=LOGIN_BODY).json() == {"mfa_required": True}
        assert alice.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 200
        assert racer.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 401
        assert audit.verify().ok


def test_verified_oidc_link_is_persistent_and_rejects_substitution(postgres_auth, monkeypatch):
    pool, audit, _, add_user = postgres_auth
    add_user("duplicate", "two@example.com", "analyst")
    add_user("also_duplicate", "TWO@example.com", "analyst")
    idp = FakeIdp(monkeypatch)
    monkeypatch.setattr(auth, "oidc_config", lambda: CONFIG)
    cases = [
        ("valid", {}, "/"),
        ("linked", {"email_verified": False}, "/"),
        ("substituted", {"sub": "new-subject"}, "/?sso=failed"),
        ("ambiguous", {"sub": "third-subject", "email": "two@example.com"}, "/?sso=failed"),
        ("wrong-nonce", {"nonce": "replacement"}, "/?sso=failed"),
    ]
    with client() as browser:
        for code, claims, result in cases:
            idp.overrides = claims
            start = browser.get("/v1/auth/oidc/start", follow_redirects=False)
            state, issued = idp.authorise(start.headers["location"], code=code)
            callback = browser.get("/v1/auth/oidc/callback", params={"state": state, "code": issued},
                                   follow_redirects=False)
            assert callback.headers["location"] == result
    with pool.transaction(RuntimeError) as cur:
        cur.execute("SELECT issuer, subject FROM oidc_identities")
        assert cur.fetchall() == [(CONFIG.issuer, "stable-subject")]
        cur.execute("SELECT count(*) FROM users")
        assert cur.fetchone() == (4,)
    assert audit.verify().ok


def test_migration_round_trip_stays_in_its_schema(postgres_available):
    pool, migration_url = postgres_available
    downgrade_to("0005", migration_url)
    with pool.transaction(RuntimeError) as cur:
        cur.execute("SELECT to_regclass('oidc_identities'), to_regclass('users')")
        assert cur.fetchone() == (None, "users")
    upgrade_to_head(migration_url)
    with pool.transaction(RuntimeError) as cur:
        cur.execute("SELECT version_num FROM alembic_version")
        assert cur.fetchone() == ("0007_auth_mfa_sso",)
