import os
import re
from contextlib import closing
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import uuid4

import httpx
import psycopg2
import pytest
from psycopg2 import sql
from tests.integration.test_mfa_sso_postgres import client
from tests.integration.test_mfa_sso_postgres import postgres_auth as postgres_auth

from vigilia.api.v1.routers import auth
from vigilia.api.v1.security import COOKIE_NAME
from vigilia.infra.auth_crypto import OidcConfig
from vigilia.infra.db.config import database_url
from vigilia.infra.db.migrate import upgrade_to_head
from vigilia.infra.db.pool import WritePool

DEX_EMAIL = "test@vigilia.test"
DEX_PASSWORD = "vigilia-dex-test-password"
CALLBACK_URL = "https://testserver/v1/auth/oidc/callback"


@pytest.fixture
def dex_available():
    issuer = os.environ.get("DEX_TEST_ISSUER", "http://127.0.0.1:5556/dex").rstrip("/")
    try:
        response = httpx.get(f"{issuer}/.well-known/openid-configuration", timeout=3, trust_env=False)
        metadata = response.raise_for_status().json()
    except (httpx.HTTPError, ValueError) as exc:
        pytest.fail(
            f"Dex discovery failed for {issuer}; run `docker compose --profile test up -d dex-test` ({exc})"
        )
    assert metadata["issuer"] == issuer
    return OidcConfig(
        issuer=issuer,
        authorization_url=metadata["authorization_endpoint"],
        token_url=metadata["token_endpoint"],
        jwks_url=metadata["jwks_uri"],
        client_id="vigilia-test",
        client_secret="vigilia-dex-test-secret",
        redirect_uri=CALLBACK_URL,
    )


@pytest.fixture
def postgres_available(dex_available):
    url = database_url()
    try:
        admin = psycopg2.connect(url, connect_timeout=3)
    except psycopg2.OperationalError as exc:
        pytest.fail(f"Postgres is not reachable; run `docker compose up -d postgres` ({exc})")

    name = f"dex_sso_test_{uuid4().hex}"
    parts = urlsplit(url)
    query = urlencode(
        [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "dbname"]
    )
    migration_url = parts._replace(path=f"/{name}", query=query).geturl()
    pool = WritePool(migration_url)
    with closing(admin):
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        try:
            upgrade_to_head(migration_url)
            yield pool, migration_url
        finally:
            pool.close()
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.mark.parametrize(
    ("password", "valid"),
    [
        pytest.param(DEX_PASSWORD, True, id="valid-password"),
        pytest.param("wrong-password", False, id="bad-password"),
    ],
)
def test_dex_password_login(dex_available, postgres_auth, monkeypatch, password, valid):
    pool, _, _, add_user = postgres_auth
    user_id = add_user("dex-user", DEX_EMAIL, "analyst")
    monkeypatch.setattr(auth, "oidc_config", lambda: dex_available)

    with client() as browser, httpx.Client(timeout=5, trust_env=False) as dex:
        start = browser.get("/v1/auth/oidc/start", follow_redirects=False)
        assert start.status_code == 303
        login = dex.get(start.headers["location"], follow_redirects=True)
        assert login.status_code == 200
        form = re.search(r'<form\s+method="post"\s+action="([^"]+)"', login.text)
        assert form is not None, "Dex did not render its local password form"
        action = login.url.join(unescape(form[1]))
        assert (action.scheme, action.netloc) == (login.url.scheme, login.url.netloc)
        result = dex.post(action, data={"login": DEX_EMAIL, "password": password}, follow_redirects=False)

        if valid:
            hops = 0
            while result.is_redirect and hops < 10:
                target = result.url.join(result.headers["location"])
                if (target.scheme, target.netloc) != (action.scheme, action.netloc):
                    break
                result = dex.get(target, follow_redirects=False)
                hops += 1
            assert result.is_redirect, f"Dex did not issue an authorization redirect ({result.status_code})"
            callback_url = result.headers["location"]
            assert callback_url.split("?", 1)[0] == CALLBACK_URL
            callback = browser.get(callback_url, follow_redirects=False)
            assert callback.status_code == 303
            assert callback.headers["location"] == "/"
            assert COOKIE_NAME in browser.cookies

            me = browser.get("/v1/me")
            assert me.status_code == 200
            assert me.json()["user_id"] == str(user_id)
            assert me.json()["email"] == DEX_EMAIL
        else:
            assert not result.is_redirect
            assert 'id="login-error"' in result.text
            assert COOKIE_NAME not in browser.cookies
            assert browser.get("/v1/me").status_code == 401
            with pool.transaction(RuntimeError) as cur:
                cur.execute("SELECT count(*) FROM sessions")
                assert cur.fetchone() == (0,)
