"""Smoke tests: the sign-in flow runs end to end, a dead database gives a
clean 503 on login, and the create_user script starts.

No Postgres needed: the flow uses the in-memory stores, and the outage case
points the real Postgres stores at a closed port.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from vigilia.api.main import app
from vigilia.domain.audit import LOGIN, LOGOUT
from vigilia.infra.db import PostgresAuditLog, PostgresAuthStore, get_audit_log, get_auth_store
from vigilia.infra.db.pool import WritePool

ROOT = Path(__file__).resolve().parents[2]


def test_sign_in_look_around_sign_out(auth_api):
    auth_api.store.add_user("olga", "auditor")
    assert auth_api.login("olga").status_code == 200
    assert auth_api.client.get("/v1/me").json()["username"] == "olga"
    assert len(auth_api.client.get("/v1/me/sessions").json()) == 1
    assert auth_api.client.get("/v1/audit/verify").json()["ok"] is True
    assert auth_api.client.post("/v1/auth/logout").status_code == 204
    assert auth_api.client.get("/v1/me").status_code == 401
    assert auth_api.audit.actions() == [LOGIN, LOGOUT]


def test_database_down_is_503_on_login_and_health_stays_up():
    pool = WritePool("postgresql://nobody:nothing@127.0.0.1:1/none")
    app.dependency_overrides[get_auth_store] = lambda: PostgresAuthStore(pool)
    app.dependency_overrides[get_audit_log] = lambda: PostgresAuditLog(pool)
    try:
        with TestClient(app, base_url="https://testserver") as client:
            r = client.post("/v1/auth/login", json={"username": "alice", "password": "whatever it is"})
            assert r.status_code == 503
            assert r.json()["detail"].startswith("Cannot connect to Postgres")
            assert client.get("/v1/me", cookies={"vigilia_session": "x"}).status_code == 503
            assert client.get("/health").status_code == 200
    finally:
        app.dependency_overrides.clear()
        pool.close()


def test_create_user_script_starts():
    r = subprocess.run(  # noqa: S603 (fixed argv, our own script)
        [sys.executable, str(ROOT / "scripts" / "create_user.py"), "--help"],
        capture_output=True, text=True, timeout=60, cwd=ROOT, check=False,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    assert "--display-name" in r.stdout and "--role" in r.stdout
    assert "--password" not in r.stdout
