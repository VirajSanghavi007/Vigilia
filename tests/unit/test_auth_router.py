"""Unit tests for sign-in, sessions and permission checks through the real
app and real cookies, over in-memory stores (tests/auth_fakes.py)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from tests.auth_fakes import PASSWORD, T0

from vigilia.api.main import app
from vigilia.api.v1 import security
from vigilia.api.v1.routers.auth import INVALID_LOGIN
from vigilia.domain.audit import ACCESS_DENIED, LOGIN, LOGIN_FAILED, LOGOUT, SESSION_REVOKED
from vigilia.domain.auth import ABSOLUTE_TIMEOUT, IDLE_TIMEOUT, hash_token

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"


@pytest.fixture
def api(auth_api):
    auth_api.store.add_user("alice", "analyst")
    auth_api.store.add_user("olga", "auditor")
    auth_api.client.headers["user-agent"] = UA
    return auth_api


def second_client() -> TestClient:
    return TestClient(app, base_url="https://testserver")


def cookie_header(resp) -> str:
    return resp.headers.get("set-cookie", "")


# ---------- login ----------


class TestLogin:
    def test_success_sets_a_hardened_cookie_and_returns_me(self, api):
        r = api.login()
        assert r.status_code == 200
        body = r.json()
        assert (body["username"], body["user_id"], body["roles"], body["permissions"]) == ("alice", "1", ["analyst"], ["graph:read", "ledger:read"])
        assert body["last_login_at"] is not None
        c = cookie_header(r).lower()
        for attr in ("vigilia_session=", "httponly", "secure", "samesite=strict", "path=/", "max-age=43200"):
            assert attr in c, attr
        token = api.client.cookies["vigilia_session"]
        assert api.store.sessions[0].token_hash == hash_token(token)
        assert body["session_id"] == api.store.sessions[0].record.session_id

    def test_success_is_audited_with_the_session_and_request(self, api):
        api.login()
        (e,) = api.audit.events
        s = api.store.sessions[0].record
        assert (e.action, e.result, e.actor_user_id, e.actor_username) == (LOGIN, "success", 1, "alice")
        assert (e.session_id, e.ip, e.user_agent, e.occurred_at) == (s.session_id, "testclient", UA, T0)
        assert (s.device, s.ip, s.started_at) == ("Chrome on Windows", "testclient", T0)

    def test_username_is_trimmed_and_lowercased(self, api):
        assert api.login(" ALICE ").status_code == 200

    @pytest.mark.parametrize(
        ("username", "password", "reason", "user_id", "logged_name"),
        [
            ("bob", PASSWORD, "unknown_user", None, "bob"),
            ("alice", "wrong password", "bad_password", 1, "alice"),
            ("not a username", PASSWORD, "unknown_user", None, None),
        ],
    )
    def test_failures_look_the_same_and_are_audited_with_the_reason(self, api, username, password, reason, user_id, logged_name):
        r = api.login(username, password)
        assert (r.status_code, r.json()) == (401, {"detail": INVALID_LOGIN})
        assert "vigilia_session" not in api.client.cookies
        assert api.store.sessions == []
        (e,) = api.audit.events
        assert (e.action, e.result, e.details) == (LOGIN_FAILED, "failure", {"reason": reason})
        assert (e.actor_user_id, e.actor_username, e.session_id, e.ip) == (user_id, logged_name, None, "testclient")

    def test_unknown_user_still_spends_a_password_check(self, api):
        api.login("bob")
        assert (api.hasher.dummies, api.hasher.verified) == (1, 0)
        api.login("alice", "nope")
        assert (api.hasher.dummies, api.hasher.verified) == (1, 1)

    def test_disabled_account_is_refused_only_after_the_password(self, api):
        api.store.add_user("dan", disabled=True)
        api.login("dan")
        api.login("dan", "wrong password")
        assert [e.details["reason"] for e in api.audit.events] == ["disabled", "bad_password"]
        assert api.store.sessions == []

    @pytest.mark.parametrize("body", [{"username": "", "password": "x"}, {"username": "a", "password": ""},
                                      {"username": "a", "password": "x" * 1025}, {"username": "a" * 64, "password": "x"}])
    def test_body_limits(self, api, body):
        assert api.client.post("/v1/auth/login", json=body).status_code == 422
        assert api.audit.events == []

    def test_store_down_is_503(self, api):
        api.store.down = True
        assert api.login().status_code == 503
        assert api.audit.events == []

    @pytest.mark.parametrize("password", [PASSWORD, "wrong password"])
    def test_audit_down_is_503_and_nothing_is_created(self, api, password):
        api.audit.down = True
        r = api.login(password=password)
        assert (r.status_code, r.json()["detail"]) == (503, "Audit store down")
        assert api.store.sessions == []
        assert "vigilia_session" not in api.client.cookies

    def test_session_that_cannot_be_read_back_is_503(self, api, monkeypatch):
        monkeypatch.setattr(api.store, "principal_for_token", lambda h: None)
        r = api.login()
        assert (r.status_code, r.json()["detail"]) == (503, "Session could not be read back")


# ---------- who am I, and when a session ends ----------


class TestSession:
    def test_no_cookie_is_401_and_clears_the_cookie(self, api):
        r = api.client.get("/v1/me")
        assert (r.status_code, r.json()["detail"]) == (401, "Not signed in")
        assert 'vigilia_session=""' in cookie_header(r) and "max-age=0" in cookie_header(r).lower()

    def test_unknown_token_is_401(self, api):
        api.client.cookies.set("vigilia_session", "made-up", domain="testserver.local")
        assert api.client.get("/v1/me").json()["detail"] == "Not signed in"

    def test_me_after_login(self, api):
        api.login()
        r = api.client.get("/v1/me")
        assert r.status_code == 200
        assert r.json()["email"] == "alice@example.com"
        assert r.json()["display_name"] == "Alice"

    def test_idle_timeout(self, api):
        api.login()
        api.clock.advance(seconds=IDLE_TIMEOUT.total_seconds() - 1)
        assert api.client.get("/v1/me").status_code == 200
        api.clock.advance(seconds=IDLE_TIMEOUT.total_seconds())
        r = api.client.get("/v1/me")
        assert (r.status_code, r.json()["detail"]) == (401, "Session expired after 15 minutes without activity")

    def test_activity_is_recorded_at_most_once_a_minute(self, api):
        api.login()
        sid = api.store.sessions[0].record.session_id
        api.clock.advance(seconds=30)
        api.client.get("/v1/me")
        assert api.store.touched == []
        api.clock.advance(seconds=30)
        api.client.get("/v1/me")
        assert api.store.touched == [sid]
        assert api.store.sessions[0].record.last_active_at == api.clock.now

    def test_absolute_limit_despite_activity(self, api):
        api.login()
        for _ in range(int(ABSOLUTE_TIMEOUT / timedelta(minutes=10)) - 1):
            api.clock.advance(minutes=10)
            assert api.client.get("/v1/me").status_code == 200
        api.clock.advance(minutes=10)
        r = api.client.get("/v1/me")
        assert (r.status_code, r.json()["detail"]) == (401, "Session reached its 12-hour limit")

    def test_disabling_a_user_locks_them_out_on_the_next_request(self, api):
        api.login()
        api.store.users["alice"].login = api.store.users["alice"].login.__class__(1, "alice", "h:x", True)
        assert api.client.get("/v1/me").json()["detail"] == "This account is disabled"

    def test_store_down_is_503(self, api):
        api.login()
        api.store.down = True
        assert api.client.get("/v1/me").status_code == 503

    def test_permissions_list_marks_what_is_granted(self, api):
        api.login()
        r = api.client.get("/v1/me/permissions")
        assert r.json() == {"roles": ["analyst"], "permissions": [
            {"permission": "audit:read", "description": "View the audit log", "granted": False},
            {"permission": "ledger:read", "description": "View the ledger", "granted": True},
        ]}  # fmt: skip
        api.store.down = True
        api.store.principal_for_token = lambda h, _f=api.store.principal_for_token.__func__, _s=api.store: (
            setattr(_s, "down", False), _f(_s, h), setattr(_s, "down", True))[1]  # fmt: skip
        assert api.client.get("/v1/me/permissions").status_code == 503


# ---------- sign-out and revocation ----------


class TestLogout:
    def test_logout_revokes_clears_and_audits(self, api):
        api.login()
        token = api.client.cookies["vigilia_session"]
        sid = api.store.sessions[0].record.session_id
        api.clock.advance(seconds=5)
        r = api.client.post("/v1/auth/logout")
        assert r.status_code == 204
        assert "max-age=0" in cookie_header(r).lower()
        assert api.store.sessions[0].record.revoked_at == api.clock.now
        e = api.audit.events[-1]
        assert (e.action, e.result, e.target, e.session_id, e.actor_username) == (LOGOUT, "success", sid, sid, "alice")
        # The old token is dead even if someone kept a copy.
        with second_client() as other:
            other.cookies.set("vigilia_session", token)
            assert other.get("/v1/me").json()["detail"] == "This session was signed out"

    def test_logout_without_a_session_just_clears(self, api):
        r = api.client.post("/v1/auth/logout")
        assert r.status_code == 204
        assert "max-age=0" in cookie_header(r).lower()
        assert api.audit.events == []

    def test_logout_with_an_expired_session_is_not_audited(self, api):
        api.login()
        api.clock.advance(hours=1)
        assert api.client.post("/v1/auth/logout").status_code == 204
        assert api.audit.actions() == [LOGIN]

    def test_audit_down_is_503_and_the_session_stays(self, api):
        api.login()
        api.audit.down = True
        assert api.client.post("/v1/auth/logout").status_code == 503
        assert api.store.sessions[0].record.revoked_at is None


class TestSessions:
    def test_lists_live_sessions_with_the_current_one_marked(self, api):
        api.login()
        with second_client() as phone:
            phone.headers["user-agent"] = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) Safari/604.1"
            api.clock.advance(minutes=2)
            api.login(client=phone)
            api.clock.advance(minutes=1)
            r = api.client.get("/v1/me/sessions")
        rows = r.json()
        assert [(x["device"], x["current"]) for x in rows] == [("Chrome on Windows", True), ("Safari on iOS", False)]
        # The first was just touched (3 min idle > 1 min): its idle window restarts now.
        assert rows[0]["last_active_at"].startswith("2026-03-02T09:03")
        assert rows[0]["expires_at"].startswith("2026-03-02T09:18")
        assert rows[1]["expires_at"].startswith("2026-03-02T09:17")

    def test_expires_at_is_the_absolute_limit_near_the_end(self, api):
        api.login()
        for _ in range(71):
            api.clock.advance(minutes=10)
            api.client.get("/v1/me")
        (row,) = api.client.get("/v1/me/sessions").json()
        assert row["expires_at"].startswith("2026-03-02T21:00")

    def test_expired_sessions_are_left_out(self, api):
        api.login()
        with second_client() as other:
            api.login(client=other)
        api.clock.advance(minutes=14)
        api.client.get("/v1/me")
        api.clock.advance(minutes=2)
        assert len(api.client.get("/v1/me/sessions").json()) == 1

    def test_store_down_is_503(self, api, monkeypatch):
        api.login()
        monkeypatch.setattr(api.store, "list_sessions", lambda uid: (_ for _ in ()).throw(security.AuthUnavailable("x")))
        assert api.client.get("/v1/me/sessions").status_code == 503

    def test_revoke_another_session(self, api):
        api.login()
        with second_client() as other:
            api.login(client=other)
            other_sid = api.store.sessions[1].record.session_id
            r = api.client.delete(f"/v1/me/sessions/{other_sid}")
            assert r.status_code == 204
            assert "vigilia_session" not in r.headers.get("set-cookie", "")
            assert other.get("/v1/me").json()["detail"] == "This session was signed out"
        assert api.client.get("/v1/me").status_code == 200
        e = api.audit.events[-1]
        assert (e.action, e.target, e.session_id) == (SESSION_REVOKED, other_sid, api.store.sessions[0].record.session_id)

    def test_revoking_the_current_session_clears_the_cookie(self, api):
        api.login()
        sid = api.store.sessions[0].record.session_id
        r = api.client.delete(f"/v1/me/sessions/{sid}")
        assert r.status_code == 204
        assert "max-age=0" in cookie_header(r).lower()

    def test_someone_elses_session_looks_like_none(self, api):
        api.login()
        with second_client() as other:
            api.login("olga", client=other)
        olga_sid = api.store.sessions[1].record.session_id
        r = api.client.delete(f"/v1/me/sessions/{olga_sid}")
        assert (r.status_code, r.json()["detail"]) == (404, "No such active session")
        assert api.store.sessions[1].record.revoked_at is None
        assert api.audit.actions() == [LOGIN, LOGIN]

    def test_already_revoked_is_404(self, api):
        api.login()
        with second_client() as other:
            api.login(client=other)
        sid = api.store.sessions[1].record.session_id
        assert api.client.delete(f"/v1/me/sessions/{sid}").status_code == 204
        assert api.client.delete(f"/v1/me/sessions/{sid}").status_code == 404

    def test_session_id_must_be_a_uuid(self, api):
        api.login()
        assert api.client.delete("/v1/me/sessions/not-a-uuid").status_code == 422

    def test_audit_down_is_503(self, api):
        api.login()
        api.audit.down = True
        sid = api.store.sessions[0].record.session_id
        assert api.client.delete(f"/v1/me/sessions/{sid}").status_code == 503
        assert api.store.sessions[0].record.revoked_at is None


# ---------- permissions ----------


class TestPermissions:
    def test_missing_permission_is_403_and_audited(self, api):
        api.login()
        r = api.client.get("/v1/audit")
        assert (r.status_code, r.json()["detail"]) == (403, "You do not have the audit:read permission")
        e = api.audit.events[-1]
        assert (e.action, e.result, e.target, e.details) == (ACCESS_DENIED, "denied", "GET /v1/audit", {"permission": "audit:read"})
        assert (e.actor_user_id, e.actor_username, e.session_id, e.ip, e.user_agent) == (
            1, "alice", api.store.sessions[0].record.session_id, "testclient", UA)

    def test_denial_with_audit_down_is_503(self, api):
        api.login()
        api.audit.down = True
        assert api.client.get("/v1/audit").status_code == 503

    def test_holder_passes(self, api):
        api.login("olga")
        assert api.client.get("/v1/audit").status_code == 200

    @pytest.mark.parametrize("path", ["/v1/transactions", "/v1/customers", "/v1/audit", "/v1/audit/verify", "/v1/audit/1",
                                      "/v1/me", "/v1/me/permissions", "/v1/me/sessions"])
    def test_not_signed_in_is_401_and_not_audited(self, api, path):
        assert api.client.get(path).status_code == 401
        assert api.audit.events == []

    def test_ledger_needs_ledger_read(self, api):
        api.store.add_user("nina", "nobody")
        api.login("nina")
        r = api.client.get("/v1/transactions")
        assert r.status_code == 403
        assert api.audit.events[-1].details == {"permission": "ledger:read"}


# ---------- helpers ----------


class TestHelpers:
    @pytest.mark.parametrize(("value", "secure"), [(None, True), ("1", True), ("yes", True), ("0", False),
                                                   ("false", False), (" No ", False), ("OFF", False)])
    def test_cookie_secure_flag(self, monkeypatch, value, secure):
        if value is None:
            monkeypatch.delenv("VIGILIA_COOKIE_SECURE", raising=False)
        else:
            monkeypatch.setenv("VIGILIA_COOKIE_SECURE", value)
        assert security.cookie_secure() is secure

    def test_insecure_cookie_when_configured(self, api, monkeypatch):
        monkeypatch.setenv("VIGILIA_COOKIE_SECURE", "0")
        assert "secure" not in cookie_header(api.login()).lower()

    def test_client_ip_is_the_direct_peer_only(self):
        assert security.client_ip(SimpleNamespace(client=None)) is None
        req = SimpleNamespace(client=SimpleNamespace(host="10.1.1.1"), headers={"x-forwarded-for": "1.2.3.4"})
        assert security.client_ip(req) == "10.1.1.1"

    def test_unavailable_has_a_fallback_message(self):
        assert security.unavailable(Exception()).detail == "Database unavailable"
        assert security.unavailable(Exception("boom")).status_code == 503

    def test_user_agent_is_clipped_in_the_audit_row(self, api):
        api.client.headers["user-agent"] = "x" * 2000
        api.login()
        assert len(api.audit.events[0].user_agent) == 512
