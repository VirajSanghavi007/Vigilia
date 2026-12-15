from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from tests.auth_fakes import PASSWORD
from tests.oidc_fake import CONFIG, FakeIdp

from vigilia.api.main import app
from vigilia.api.v1.routers import auth
from vigilia.domain.audit import (
    MFA_CHALLENGE,
    MFA_CONFIRM,
    MFA_SETUP,
    MFA_VERIFY,
    OIDC_CALLBACK,
    OIDC_LINK,
    OIDC_START,
)
from vigilia.domain.auth.factors import totp_code


def enroll(api):
    setup = api.client.post("/v1/me/mfa/setup", json={"password": PASSWORD})
    assert setup.status_code == 200 and setup.headers["cache-control"] == "no-store"
    secret = setup.json()["secret"]
    code = totp_code(secret, int(api.clock.now.timestamp()) // 30)
    confirmed = api.client.post("/v1/me/mfa/confirm", json={"code": code})
    assert confirmed.status_code == 200
    return secret, code, confirmed.json()["recovery_codes"]


def test_enrolment_challenge_and_recovery_use_real_cookies(auth_api, monkeypatch):
    monkeypatch.setenv("VIGILIA_MFA_KEY", Fernet.generate_key().decode())
    api = auth_api
    uid = api.store.add_user("alice", "analyst")
    assert api.login().status_code == 200
    initial_cookie = api.client.cookies["vigilia_session"]
    secret, code, recovery = enroll(api)
    assert secret.encode() not in api.store.factors[uid].secret
    assert all(value.encode() not in api.store.recovery[uid] for value in recovery)
    assert api.client.cookies["vigilia_session"] != initial_cookie
    assert api.client.get("/v1/me/mfa").json() == {"available": True, "enrolled": True, "required": False}
    assert api.client.post("/v1/auth/logout").status_code == 204
    assert api.login().json() == {"mfa_required": True}
    assert api.client.get("/v1/me").status_code == 401
    assert api.client.post("/v1/auth/mfa/verify", json={"code": code}).status_code == 401
    assert api.client.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 200
    assert api.client.get("/v1/me").json()["username"] == "alice"
    assert api.client.post("/v1/auth/logout").status_code == 204
    assert api.login().json() == {"mfa_required": True}
    assert api.client.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 401
    assert {MFA_SETUP, MFA_CONFIRM, MFA_CHALLENGE, MFA_VERIFY} <= set(api.audit.actions())
    assert api.audit.verify().ok


def test_required_role_limits_even_an_existing_session_until_enrolled(auth_api, monkeypatch):
    monkeypatch.setenv("VIGILIA_MFA_KEY", Fernet.generate_key().decode())
    api = auth_api
    api.store.add_user("alice", "analyst")
    api.store.add_user("admin", "admin")
    assert api.login().status_code == 200
    with TestClient(app, base_url="https://testserver") as admin:
        assert api.login("admin", client=admin).status_code == 200
        assert admin.put("/v1/auth/roles/analyst/mfa", json={"required": True}).status_code == 204
    assert api.client.get("/v1/me").json()["mfa_enrollment_required"] is True
    assert api.client.get("/v1/me/permissions").status_code == 403
    enroll(api)
    assert api.client.get("/v1/me").json()["mfa_enrollment_required"] is False
    assert api.client.get("/v1/me/permissions").status_code == 200


def test_invalid_codes_count_toward_the_same_password_lockout(auth_api, monkeypatch):
    monkeypatch.setenv("VIGILIA_MFA_KEY", Fernet.generate_key().decode())
    api = auth_api
    api.store.add_user("alice")
    api.login()
    _, _, recovery = enroll(api)
    api.client.post("/v1/auth/logout")
    api.login()
    for _ in range(5):
        assert api.client.post("/v1/auth/mfa/verify", json={"code": "incorrect"}).status_code == 401
    assert api.client.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 429
    assert api.login().status_code == 429
    api.clock.advance(minutes=16)
    assert api.client.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 410
    assert api.login().json() == {"mfa_required": True}
    assert api.client.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 200


def test_oidc_binding_rejects_another_browser_and_rotates_the_session(auth_api, monkeypatch):
    idp = FakeIdp(monkeypatch)
    monkeypatch.setattr(auth, "oidc_config", lambda: CONFIG)
    api = auth_api
    api.store.add_user("alice")
    api.login()
    old_token = api.client.cookies["vigilia_session"]
    assert api.client.get("/v1/auth/options").json() == {"sso_enabled": True}
    start = api.client.get("/v1/auth/oidc/start", follow_redirects=False)
    assert "httponly" in start.headers["set-cookie"].lower()
    assert "samesite=lax" in start.headers["set-cookie"].lower()
    state, code = idp.authorise(start.headers["location"])
    callback = "/v1/auth/oidc/callback"
    with TestClient(app, base_url="https://testserver") as other:
        assert other.get(callback, params={"state": state, "code": code},
                         follow_redirects=False).headers["location"] == "/?sso=failed"
    assert idp.requests == []
    wrong = api.client.get(callback, params={"state": "A" * 43, "code": code}, follow_redirects=False)
    assert wrong.headers["location"] == "/?sso=failed"
    new_start = api.client.get("/v1/auth/oidc/start", follow_redirects=False)
    state, code = idp.authorise(new_start.headers["location"], code="fresh-code")
    browser = api.client.cookies["__Host-vigilia_oidc"]
    accepted = api.client.get(callback, params={"state": state, "code": code}, follow_redirects=False)
    assert accepted.headers["location"] == "/"
    assert api.client.cookies["vigilia_session"] != old_token
    assert api.client.get("/v1/me").json()["username"] == "alice"
    with TestClient(app, base_url="https://testserver") as other:
        other.cookies.set("vigilia_session", old_token)
        assert other.get("/v1/me").status_code == 401
        other.cookies.set("__Host-vigilia_oidc", browser)
        assert other.get(callback, params={"state": state, "code": code},
                         follow_redirects=False).headers["location"] == "/?sso=failed"
    assert idp.requests == [CONFIG.token_url, CONFIG.jwks_url]
    assert {OIDC_START, OIDC_CALLBACK, OIDC_LINK} <= set(api.audit.actions())


def test_oidc_never_creates_unmatched_users_and_observes_vigilia_mfa(auth_api, monkeypatch):
    monkeypatch.setenv("VIGILIA_MFA_KEY", Fernet.generate_key().decode())
    idp = FakeIdp(monkeypatch)
    monkeypatch.setattr(auth, "oidc_config", lambda: CONFIG)
    api = auth_api
    api.store.add_user("alice")
    api.login()
    _, _, recovery = enroll(api)
    api.client.post("/v1/auth/logout")
    idp.overrides["email"] = "unmatched@example.com"
    for code, expected in (("unknown", "/?sso=failed"), ("matched", "/?sso=mfa")):
        start = api.client.get("/v1/auth/oidc/start", follow_redirects=False)
        state, issued = idp.authorise(start.headers["location"], code=code)
        callback = api.client.get("/v1/auth/oidc/callback", params={"state": state, "code": issued},
                                  follow_redirects=False)
        assert callback.headers["location"] == expected
        assert api.client.get("/v1/me").status_code == 401
        idp.overrides.clear()
    assert list(api.store.users) == ["alice"]
    assert api.client.post("/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 200
