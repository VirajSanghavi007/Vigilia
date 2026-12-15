"""Who is calling, and may they: the session cookie and permission checks.

current_principal looks the session up on every request (no cached JWT), so
a revoked session or a disabled user is locked out on the next request.

401 (not signed in, or the session ended) is not audited: it carries no
identity and would let anyone fill the log. 403 (signed in, lacking the
permission) is, with the permission and the route that was refused.

When an event must be audited and the audit store is down, the request
fails with 503 rather than going ahead unrecorded.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request, Response

from vigilia.domain.audit import ACCESS_DENIED, AuditLog, AuditUnavailable, NewAuditEvent
from vigilia.domain.auth import (
    ABSOLUTE_TIMEOUT,
    AuthStore,
    AuthUnavailable,
    Principal,
    clip_user_agent,
    hash_token,
    needs_touch,
    session_state,
)
from vigilia.infra.db import get_audit_log, get_auth_store

COOKIE_NAME = "vigilia_session"


def get_now() -> datetime:
    """The request's clock; tests override it to move time."""
    return datetime.now(UTC)


def cookie_secure() -> bool:
    """Secure by default. Browsers treat http://localhost as secure, so the
    Vite dev proxy works with it on; set VIGILIA_COOKIE_SECURE=0 only for a
    plain-HTTP host that is not localhost."""
    return os.environ.get("VIGILIA_COOKIE_SECURE", "1").strip().lower() not in {"0", "false", "no", "off"}


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME, token, max_age=int(ABSOLUTE_TIMEOUT.total_seconds()), path="/",
        httponly=True, secure=cookie_secure(), samesite="strict",
    )  # fmt: skip


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, secure=cookie_secure(), samesite="strict")


def _clearing_headers() -> dict[str, str]:
    r = Response()
    clear_session_cookie(r)
    return {"set-cookie": r.headers["set-cookie"]}


def unavailable(exc: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail=str(exc) or "Database unavailable")


def client_ip(request: Request) -> str | None:
    # The direct peer only. X-Forwarded-For is not trusted until there is a
    # known proxy in front to vouch for it.
    return request.client.host if request.client else None


def user_agent(request: Request) -> str | None:
    return clip_user_agent(request.headers.get("user-agent"))


def not_signed_in(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers=_clearing_headers())


def optional_principal(
    request: Request,
    store: AuthStore = Depends(get_auth_store),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> Principal | None:
    """The signed-in user, or None when there is no live session."""
    return _resolve(request, store, now)[0]


def current_principal(
    request: Request,
    store: AuthStore = Depends(get_auth_store),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> Principal:
    principal = enrollment_principal(request, store, now)
    if principal.mfa_enrollment_required:
        raise HTTPException(status_code=403, detail="Set up two-factor authentication to access Vigilia")
    return principal


def enrollment_principal(
    request: Request,
    store: Annotated[AuthStore, Depends(get_auth_store)],
    now: Annotated[datetime, Depends(get_now)],
) -> Principal:
    principal, why = _resolve(request, store, now)
    if principal is None:
        raise not_signed_in(why)
    return principal


def _resolve(request: Request, store: AuthStore, now: datetime) -> tuple[Principal | None, str]:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None, "Not signed in"
    try:
        found = store.principal_for_token(hash_token(token))
        if found is None:
            return None, "Not signed in"
        principal, session, disabled = found
        if disabled:
            return None, "This account is disabled"
        state = session_state(session, now)
        if state != "active":
            return None, _ENDED[state]
        if needs_touch(session, now):
            store.touch_session(session.session_id, now)
    except AuthUnavailable as exc:
        raise unavailable(exc) from exc
    return principal, ""


_ENDED: dict[str, str] = {
    "revoked": "This session was signed out",
    "idle_expired": "Session expired after 15 minutes without activity",
    "absolute_expired": "Session reached its 12-hour limit",
}


def audit_event(
    request: Request,
    now: datetime,
    action: str,
    result: Literal["success", "failure", "denied"],
    principal: Principal | None = None,
    **fields,
) -> NewAuditEvent:
    """An event stamped with the request's IP, user agent and actor."""
    return NewAuditEvent(
        occurred_at=now, action=action, result=result, ip=client_ip(request), user_agent=user_agent(request),
        actor_user_id=principal.user_id if principal else fields.pop("actor_user_id", None),
        actor_username=principal.username if principal else fields.pop("actor_username", None),
        session_id=principal.session_id if principal else None,
        **fields,
    )  # fmt: skip


def require_permission(permission: str) -> Callable[..., Principal]:
    def check(
        request: Request,
        principal: Principal = Depends(current_principal),  # noqa: B008
        audit: AuditLog = Depends(get_audit_log),  # noqa: B008
        now: datetime = Depends(get_now),  # noqa: B008
    ) -> Principal:
        if principal.can(permission):
            return principal
        event = audit_event(
            request, now, ACCESS_DENIED, "denied", principal,
            target=f"{request.method} {request.url.path}", details={"permission": permission},
        )  # fmt: skip
        try:
            audit.append(event)
        except AuditUnavailable as exc:
            raise unavailable(exc) from exc
        raise HTTPException(status_code=403, detail=f"You do not have the {permission} permission")

    return check
