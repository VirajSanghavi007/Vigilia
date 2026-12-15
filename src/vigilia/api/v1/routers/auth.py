"""Sign-in, sign-out, and the signed-in user's own profile and sessions.

Login answers every failure with the same 401 and the same message, and
spends one argon2 verification whether or not the username exists, so
neither the response nor its timing says which usernames are real. The
audit row records the actual reason for whoever reviews the log.

Not built yet (see docs/ROADMAP.md): SSO, MFA.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from vigilia.api.v1.schemas.auth import LoginIn, MeOut, PermissionsOut, SessionOut
from vigilia.api.v1.security import (
    audit_event,
    clear_session_cookie,
    client_ip,
    current_principal,
    get_now,
    optional_principal,
    set_session_cookie,
    unavailable,
    user_agent,
)
from vigilia.domain.audit import LOGIN, LOGIN_FAILED, LOGOUT, SESSION_REVOKED, AuditLog, AuditUnavailable
from vigilia.domain.auth import (
    USERNAME_RE,
    AuthStore,
    AuthUnavailable,
    LoginAttempts,
    PasswordHasher,
    Principal,
    describe_device,
    hash_token,
    locked_until,
    new_token,
    session_state,
)
from vigilia.infra.db import get_audit_log, get_auth_store
from vigilia.infra.login_attempts import get_login_attempts
from vigilia.infra.passwords import get_password_hasher

router = APIRouter(prefix="/v1", tags=["auth"])

INVALID_LOGIN = "Invalid username or password"
TOO_MANY_ATTEMPTS = "Too many failed sign-in attempts. Try again in 15 minutes."


@router.post("/auth/login")
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    store: AuthStore = Depends(get_auth_store),  # noqa: B008
    audit: AuditLog = Depends(get_audit_log),  # noqa: B008
    hasher: PasswordHasher = Depends(get_password_hasher),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
    attempts: LoginAttempts = Depends(get_login_attempts),  # noqa: B008
) -> MeOut:
    username = body.username.strip().lower()
    recordable = username if USERNAME_RE.match(username) else None
    until = locked_until(attempts.failures(username, now), now)
    if until is not None:
        try:
            audit.append(audit_event(
                request, now, LOGIN_FAILED, "denied", actor_username=recordable, details={"reason": "locked_out"},
            ))  # fmt: skip
        except AuditUnavailable as exc:
            raise unavailable(exc) from exc
        wait = max(1, int((until - now).total_seconds()))
        raise HTTPException(
            status_code=429, detail=TOO_MANY_ATTEMPTS, headers={"Retry-After": str(wait)},
        )  # fmt: skip
    failure: tuple[str, int | None] | None = None  # (reason, user_id)
    try:
        user = store.find_login_user(username)
        if user is None:
            hasher.dummy_verify(body.password)
            failure = ("unknown_user", None)
        elif not hasher.verify(user.password_hash, body.password):
            failure = ("bad_password", user.user_id)
        elif user.disabled:
            failure = ("disabled", user.user_id)
        else:
            token = new_token()
            event = audit_event(request, now, LOGIN, "success", actor_user_id=user.user_id, actor_username=username)
            store.create_session(
                user.user_id, hash_token(token), describe_device(user_agent(request)), client_ip(request), now, event
            )
            found = store.principal_for_token(hash_token(token))
        if failure is not None:
            reason, user_id = failure
            # Only a name that could be an account is recorded: anything
            # else may be a password typed into the wrong box.
            audit.append(audit_event(
                request, now, LOGIN_FAILED, "failure", actor_user_id=user_id,
                actor_username=recordable, details={"reason": reason},
            ))  # fmt: skip
    except (AuthUnavailable, AuditUnavailable) as exc:
        raise unavailable(exc) from exc

    if failure is not None:
        attempts.record_failure(username, now)
        raise HTTPException(status_code=401, detail=INVALID_LOGIN)
    attempts.clear(username)
    if found is None:  # the session was just created; only a concurrent delete could do this
        raise HTTPException(status_code=503, detail="Session could not be read back")
    set_session_cookie(response, token)
    return MeOut.of(found[0])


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


@router.get("/me")
def me(principal: Principal = Depends(current_principal)) -> MeOut:  # noqa: B008
    return MeOut.of(principal)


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
