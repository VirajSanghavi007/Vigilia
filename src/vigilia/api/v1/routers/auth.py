from __future__ import annotations

from datetime import datetime
from secrets import token_hex
from typing import Annotated
from uuid import UUID

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.routing import APIRoute

from vigilia.api.v1.schemas.auth import (
    AuthOptionsOut,
    LoginIn,
    MeOut,
    MfaChallengeOut,
    MfaCodeIn,
    MfaPolicyIn,
    MfaRecoveryOut,
    MfaSetupIn,
    MfaSetupOut,
    MfaStatusOut,
    PermissionsOut,
    SessionOut,
)
from vigilia.api.v1.security import (
    COOKIE_NAME,
    audit_event,
    clear_session_cookie,
    client_ip,
    cookie_secure,
    current_principal,
    enrollment_principal,
    get_now,
    optional_principal,
    require_permission,
    set_session_cookie,
    unavailable,
    user_agent,
)
from vigilia.domain.audit import (
    LOGIN,
    LOGIN_FAILED,
    LOGOUT,
    MFA_CHALLENGE,
    MFA_CONFIRM,
    MFA_POLICY_CHANGED,
    MFA_SETUP,
    MFA_VERIFY,
    OIDC_CALLBACK,
    OIDC_LINK,
    OIDC_START,
    SESSION_REVOKED,
    AuditLog,
    AuditUnavailable,
)
from vigilia.domain.auth import (
    USERNAME_RE,
    AuthStateChanged,
    AuthStore,
    AuthUnavailable,
    LoginAttempts,
    LoginUser,
    PasswordHasher,
    Principal,
    describe_device,
    hash_token,
    locked_until,
    new_token,
    session_state,
)
from vigilia.domain.auth.factors import (
    FLOW_LIFETIME,
    MFA_POLICY,
    SETUP_LIFETIME,
    AuthFlow,
    MfaProof,
    matching_step,
    new_totp_secret,
    totp_uri,
)
from vigilia.infra.auth_crypto import mfa_cipher, oidc_config
from vigilia.infra.db import get_audit_log, get_auth_store
from vigilia.infra.login_attempts import get_login_attempts
from vigilia.infra.oidc import OidcRejected, authorization_url, exchange
from vigilia.infra.passwords import get_password_hasher

INVALID_LOGIN = "Invalid username or password"
TOO_MANY_ATTEMPTS = "Too many failed sign-in attempts. Try again in 15 minutes."
MFA_COOKIE = "vigilia_mfa"
OIDC_COOKIE = "vigilia_oidc"


class AuthRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def auth_response(request: Request) -> Response:
            if self.path == "/v1/auth/oidc/callback":
                _ = request.query_params
                request.scope["query_string"] = b""
            try:
                response = await handle(request)
            except RequestValidationError as exc:
                raise HTTPException(422, "Invalid authentication request", headers={"Cache-Control": "no-store"}) from exc
            except AuthStateChanged as exc:
                raise HTTPException(409, "Account security changed. Start again.") from exc
            except (AuthUnavailable, AuditUnavailable) as exc:
                raise unavailable(exc) from exc
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            return response

        return auth_response


router = APIRouter(prefix="/v1", tags=["auth"], route_class=AuthRoute)

Store = Annotated[AuthStore, Depends(get_auth_store)]
Audit = Annotated[AuditLog, Depends(get_audit_log)]
Hasher = Annotated[PasswordHasher, Depends(get_password_hasher)]
Now = Annotated[datetime, Depends(get_now)]
Attempts = Annotated[LoginAttempts, Depends(get_login_attempts)]
Enrollee = Annotated[Principal, Depends(enrollment_principal)]
PolicyAdmin = Annotated[Principal, Depends(require_permission(MFA_POLICY))]


def flow_cookie_name(name: str) -> str:
    return f"__Host-{name}" if cookie_secure() else name


def set_flow_cookie(response: Response, name: str, token: str, *, same_site: str) -> None:
    response.set_cookie(
        flow_cookie_name(name), token, max_age=int(FLOW_LIFETIME.total_seconds()),
        path="/", httponly=True, secure=cookie_secure(), samesite=same_site,
    )


def clear_flow_cookie(response: Response, name: str, *, same_site: str) -> None:
    response.delete_cookie(flow_cookie_name(name), path="/", httponly=True, secure=cookie_secure(), samesite=same_site)


def session_readback(store: AuthStore, response: Response, token: str) -> MeOut:
    found = store.principal_for_token(hash_token(token))
    if found is None:
        raise HTTPException(503, "Session could not be read back")
    set_session_cookie(response, token)
    return MeOut.of(found[0])


def require_cipher():
    cipher = mfa_cipher()
    if cipher is None:
        raise HTTPException(503, "Two-factor authentication has no valid encryption key")
    return cipher


def decrypt_secret(secret: bytes) -> str:
    try:
        return require_cipher().decrypt(secret).decode("ascii")
    except InvalidToken as exc:
        raise HTTPException(503, "Two-factor authentication could not read its encryption key") from exc


def prior_session_hash(request: Request) -> bytes | None:
    token = request.cookies.get(COOKIE_NAME)
    return hash_token(token) if token else None


def check_lockout(request: Request, audit: AuditLog, attempts: LoginAttempts, now: datetime,
                  username: str, action: str, *, user_id: int | None = None) -> None:
    until = locked_until(attempts.failures(username, now), now)
    if until is None:
        return
    audit.append(audit_event(
        request, now, action, "denied", actor_user_id=user_id,
        actor_username=username if USERNAME_RE.fullmatch(username) else None,
        details={"reason": "locked_out"},
    ))
    wait = max(1, int((until - now).total_seconds()))
    raise HTTPException(429, TOO_MANY_ATTEMPTS, headers={"Retry-After": str(wait)})


def finish_primary(
    request: Request, response: Response, store: AuthStore, now: datetime, user: LoginUser,
    prior_hash: bytes | None, method: str,
) -> MeOut | MfaChallengeOut:
    account = store.mfa_account(user.user_id)
    if account is None:
        raise AuthStateChanged
    if account.secret is not None or account.required:
        require_cipher()
    token = new_token()
    if account.secret is not None:
        flow = AuthFlow("mfa", now + FLOW_LIFETIME, user.user_id, user.username, prior_hash=prior_hash)
        event = audit_event(request, now, MFA_CHALLENGE, "success", actor_user_id=user.user_id,
                            actor_username=user.username, details={"method": method})
        store.save_flow(hash_token(token), flow, event)
        if prior_hash is not None:
            clear_session_cookie(response)
        set_flow_cookie(response, MFA_COOKIE, token, same_site="strict")
        return MfaChallengeOut()
    event = audit_event(request, now, LOGIN, "success", actor_user_id=user.user_id, actor_username=user.username,
                        details={"method": method, "mfa_enrollment_required": account.required})
    store.create_session(user.user_id, hash_token(token), describe_device(user_agent(request)), client_ip(request),
                         now, event, prior_hash=prior_hash)
    if flow_cookie_name(MFA_COOKIE) in request.cookies:
        clear_flow_cookie(response, MFA_COOKIE, same_site="strict")
    return session_readback(store, response, token)


@router.post("/auth/login")
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    store: Store,
    audit: Audit,
    hasher: Hasher,
    now: Now,
    attempts: Attempts,
) -> MeOut | MfaChallengeOut:
    username = body.username.strip().lower()
    recordable = username if USERNAME_RE.fullmatch(username) else None
    check_lockout(request, audit, attempts, now, username, LOGIN_FAILED)
    user = store.find_login_user(username)
    if user is None:
        hasher.dummy_verify(body.password)
        reason = "unknown_user"
    elif not hasher.verify(user.password_hash, body.password):
        reason = "bad_password"
    elif user.disabled:
        reason = "disabled"
    else:
        result = finish_primary(request, response, store, now, user, prior_session_hash(request), "password")
        if isinstance(result, MeOut) and not result.mfa_enrollment_required:
            attempts.clear(username)
        return result
    audit.append(audit_event(
        request, now, LOGIN_FAILED, "failure", actor_user_id=user.user_id if user else None,
        actor_username=recordable, details={"reason": reason},
    ))
    attempts.record_failure(username, now)
    raise HTTPException(401, INVALID_LOGIN)


@router.post("/auth/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    principal: Principal | None = Depends(optional_principal),  # noqa: B008
    store: AuthStore = Depends(get_auth_store),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> None:
    """Always clears the cookie; ends the session if there was a live one."""
    if principal is not None:
        event = audit_event(request, now, LOGOUT, "success", principal, target=principal.session_id)
        try:
            store.revoke_session(principal.user_id, principal.session_id, now, event)
        except (AuthUnavailable, AuditUnavailable) as exc:
            raise unavailable(exc) from exc
    clear_session_cookie(response)
    if flow_cookie_name(MFA_COOKIE) in request.cookies:
        clear_flow_cookie(response, MFA_COOKIE, same_site="strict")


@router.get("/me")
def me(principal: Enrollee) -> MeOut:
    return MeOut.of(principal)


@router.get("/auth/options")
def auth_options() -> AuthOptionsOut:
    return AuthOptionsOut(sso_enabled=oidc_config() is not None)


@router.get("/me/mfa")
def mfa_status(principal: Enrollee, store: Store) -> MfaStatusOut:
    account = store.mfa_account(principal.user_id)
    if account is None:
        raise AuthStateChanged
    return MfaStatusOut(available=mfa_cipher() is not None, enrolled=account.secret is not None,
                        required=account.required)


@router.post("/me/mfa/setup")
def mfa_setup(body: MfaSetupIn, request: Request, principal: Enrollee, store: Store, audit: Audit,
              hasher: Hasher, now: Now, attempts: Attempts) -> MfaSetupOut:
    cipher = require_cipher()
    check_lockout(request, audit, attempts, now, principal.username, MFA_SETUP, user_id=principal.user_id)
    user = store.find_login_user(principal.username)
    if user is None or user.user_id != principal.user_id or user.disabled:
        raise AuthStateChanged
    if not hasher.verify(user.password_hash, body.password):
        audit.append(audit_event(request, now, MFA_SETUP, "failure", principal, details={"reason": "bad_password"}))
        attempts.record_failure(principal.username, now)
        raise HTTPException(403, "Current password is incorrect")
    secret = new_totp_secret()
    event = audit_event(request, now, MFA_SETUP, "success", principal)
    if not store.start_mfa_setup(principal.user_id, cipher.encrypt(secret.encode("ascii")), now + SETUP_LIFETIME, event):
        audit.append(audit_event(request, now, MFA_SETUP, "denied", principal, details={"reason": "setup_unavailable"}))
        raise HTTPException(409, "Authenticator setup is unavailable")
    return MfaSetupOut(secret=secret, uri=totp_uri(principal.username, secret))


@router.post("/me/mfa/confirm")
def mfa_confirm(body: MfaCodeIn, request: Request, response: Response, principal: Enrollee, store: Store,
                audit: Audit, now: Now, attempts: Attempts) -> MfaRecoveryOut:
    check_lockout(request, audit, attempts, now, principal.username, MFA_CONFIRM, user_id=principal.user_id)
    account = store.mfa_account(principal.user_id)
    if account is None:
        raise AuthStateChanged
    if account.pending_secret is None or account.pending_until is None or account.pending_until <= now:
        audit.append(audit_event(request, now, MFA_CONFIRM, "denied", principal, details={"reason": "setup_expired"}))
        raise HTTPException(410, "Authenticator setup expired. Start again.")
    step = matching_step(decrypt_secret(account.pending_secret), body.code.strip(), now)
    if step is None:
        audit.append(audit_event(request, now, MFA_CONFIRM, "failure", principal))
        attempts.record_failure(principal.username, now)
        raise HTTPException(403, "Invalid authenticator code")
    recovery_codes = [token_hex(16) for _ in range(10)]
    token = new_token()
    event = audit_event(request, now, MFA_CONFIRM, "success", principal)
    if not store.confirm_mfa_setup(principal.user_id, account.pending_secret, step,
                                   [hash_token(code) for code in recovery_codes], hash_token(token), event):
        audit.append(audit_event(request, now, MFA_CONFIRM, "denied", principal, details={"reason": "setup_changed"}))
        raise HTTPException(409, "Authenticator setup changed. Start again.")
    attempts.clear(principal.username)
    set_session_cookie(response, token)
    return MfaRecoveryOut(recovery_codes=recovery_codes)


@router.post("/auth/mfa/verify")
def mfa_verify(body: MfaCodeIn, request: Request, response: Response, store: Store, audit: Audit,
               now: Now, attempts: Attempts) -> MeOut:
    challenge = request.cookies.get(flow_cookie_name(MFA_COOKIE))
    flow_hash = hash_token(challenge) if challenge else b""
    flow = store.get_mfa_flow(flow_hash, now) if challenge else None
    if flow is None or flow.user_id is None or flow.username is None:
        audit.append(audit_event(request, now, MFA_VERIFY, "denied", details={"reason": "challenge_expired"}))
        raise HTTPException(410, "Verification expired. Sign in again.")
    check_lockout(request, audit, attempts, now, flow.username, MFA_VERIFY, user_id=flow.user_id)
    account = store.mfa_account(flow.user_id)
    if account is None or account.secret is None:
        audit.append(audit_event(request, now, MFA_VERIFY, "denied", actor_user_id=flow.user_id,
                                actor_username=flow.username, details={"reason": "account_changed"}))
        raise HTTPException(410, "Verification expired. Sign in again.")
    code = body.code.strip()
    step = matching_step(decrypt_secret(account.secret), code, now)
    proof = MfaProof(step=step, recovery_hash=hash_token(code.lower()) if step is None else None)
    token = new_token()
    actor = {"actor_user_id": flow.user_id, "actor_username": flow.username}
    verify_event = audit_event(request, now, MFA_VERIFY, "success", **actor,
                               details={"factor": "recovery" if step is None else "totp"})
    login_event = audit_event(request, now, LOGIN, "success", **actor, details={"mfa": True})
    if not store.complete_mfa(flow_hash, account.secret, proof, hash_token(token), describe_device(user_agent(request)),
                              (verify_event, login_event)):
        audit.append(audit_event(request, now, MFA_VERIFY, "failure", **actor))
        attempts.record_failure(flow.username, now)
        raise HTTPException(401, "Invalid or already used verification code")
    attempts.clear(flow.username)
    clear_flow_cookie(response, MFA_COOKIE, same_site="strict")
    return session_readback(store, response, token)


@router.put("/auth/roles/{role}/mfa", status_code=204)
def role_mfa_policy(role: str, body: MfaPolicyIn, request: Request, principal: PolicyAdmin,
                    store: Store, audit: Audit, now: Now) -> None:
    if role not in store.known_roles():
        audit.append(audit_event(request, now, MFA_POLICY_CHANGED, "denied", principal,
                                details={"reason": "unknown_role"}))
        raise HTTPException(404, "Unknown role")
    if body.required:
        require_cipher()
    event = audit_event(request, now, MFA_POLICY_CHANGED, "success", principal, target=role,
                        details={"required": body.required})
    if not store.set_mfa_policy(role, body.required, event):
        raise AuthStateChanged


@router.get("/auth/oidc/start")
def oidc_start(request: Request, store: Store, now: Now) -> RedirectResponse:
    config = oidc_config()
    if config is None:
        raise HTTPException(404, "Single sign-on is unavailable")
    state, browser, verifier, nonce = (new_token() for _ in range(4))
    flow = AuthFlow("oidc", now + FLOW_LIFETIME, nonce=nonce, verifier=verifier, browser_hash=hash_token(browser),
                    prior_hash=prior_session_hash(request))
    store.save_flow(hash_token(state), flow, audit_event(request, now, OIDC_START, "success"))
    response = RedirectResponse(authorization_url(config, state, nonce, verifier), status_code=303)
    set_flow_cookie(response, OIDC_COOKIE, browser, same_site="lax")
    return response


@router.get("/auth/oidc/callback")
def oidc_callback(request: Request, store: Store, audit: Audit, now: Now, attempts: Attempts) -> RedirectResponse:
    config = oidc_config()
    if config is None:
        raise HTTPException(404, "Single sign-on is unavailable")
    response = RedirectResponse("/?sso=failed", status_code=303)
    clear_flow_cookie(response, OIDC_COOKIE, same_site="lax")
    browser = request.cookies.get(flow_cookie_name(OIDC_COOKIE))
    states, codes = (request.query_params.getlist(key) for key in ("state", "code"))
    flow = None
    if browser and len(states) == 1 and len(states[0]) == 43:
        flow = store.take_oidc_flow(hash_token(states[0]), hash_token(browser), now)
    if flow is None or flow.nonce is None or flow.verifier is None or len(codes) != 1 or not 0 < len(codes[0]) <= 4096:
        audit.append(audit_event(request, now, OIDC_CALLBACK, "failure", details={"reason": "invalid_callback"}))
        return response
    if "error" in request.query_params:
        audit.append(audit_event(request, now, OIDC_CALLBACK, "failure", details={"reason": "provider_error"}))
        return response
    try:
        identity = exchange(config, codes[0], flow.verifier, flow.nonce)
    except OidcRejected:
        audit.append(audit_event(request, now, OIDC_CALLBACK, "failure", details={"reason": "token_rejected"}))
        return response
    user = store.oidc_user(config.issuer, identity.subject, identity.verified_email,
                           audit_event(request, now, OIDC_LINK, "success"))
    if user is None or user.disabled:
        audit.append(audit_event(request, now, OIDC_CALLBACK, "denied", details={"reason": "account_unavailable"}))
        return response
    try:
        check_lockout(request, audit, attempts, now, user.username, OIDC_CALLBACK, user_id=user.user_id)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        response.headers["location"] = "/?sso=locked"
        return response
    audit.append(audit_event(request, now, OIDC_CALLBACK, "success", actor_user_id=user.user_id,
                            actor_username=user.username))
    result = finish_primary(request, response, store, now, user, flow.prior_hash, "oidc")
    response.headers["location"] = "/?sso=mfa" if isinstance(result, MfaChallengeOut) else "/"
    return response


@router.get("/me/permissions")
def my_permissions(
    principal: Principal = Depends(current_principal),  # noqa: B008
    store: AuthStore = Depends(get_auth_store),  # noqa: B008
) -> PermissionsOut:
    try:
        return PermissionsOut.of(principal, store.all_permissions())
    except AuthUnavailable as exc:
        raise unavailable(exc) from exc


@router.get("/me/sessions")
def my_sessions(
    principal: Principal = Depends(current_principal),  # noqa: B008
    store: AuthStore = Depends(get_auth_store),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> list[SessionOut]:
    try:
        sessions = store.list_sessions(principal.user_id)
    except AuthUnavailable as exc:
        raise unavailable(exc) from exc
    return [SessionOut.of(s, principal.session_id) for s in sessions if session_state(s, now) == "active"]


@router.delete("/me/sessions/{session_id}", status_code=204)
def revoke_my_session(
    session_id: UUID,
    request: Request,
    response: Response,
    principal: Principal = Depends(current_principal),  # noqa: B008
    store: AuthStore = Depends(get_auth_store),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> None:
    sid = str(session_id)
    event = audit_event(request, now, SESSION_REVOKED, "success", principal, target=sid)
    try:
        revoked = store.revoke_session(principal.user_id, sid, now, event)
    except (AuthUnavailable, AuditUnavailable) as exc:
        raise unavailable(exc) from exc
    if not revoked:
        # Someone else's session looks the same as no session: no probing.
        raise HTTPException(status_code=404, detail="No such active session")
    if sid == principal.session_id:
        clear_session_cookie(response)
