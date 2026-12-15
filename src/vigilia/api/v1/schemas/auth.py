"""Request and response schemas for sign-in, the current user and sessions."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, StrictBool

from vigilia.domain.auth import (
    ABSOLUTE_TIMEOUT,
    IDLE_TIMEOUT,
    MAX_PASSWORD_LENGTH,
    PermissionInfo,
    Principal,
    SessionRecord,
)


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=63)
    # Capped so a huge body cannot make argon2 do unbounded work.
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, repr=False)


class MfaCodeIn(BaseModel):
    code: str = Field(max_length=128, repr=False)


class MfaSetupIn(BaseModel):
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, repr=False)


class MfaChallengeOut(BaseModel):
    mfa_required: Literal[True] = True


class MfaStatusOut(BaseModel):
    available: bool
    enrolled: bool
    required: bool


class MfaSetupOut(BaseModel):
    secret: str = Field(repr=False)
    uri: str = Field(repr=False)


class MfaRecoveryOut(BaseModel):
    recovery_codes: list[str] = Field(repr=False)


class MfaPolicyIn(BaseModel):
    required: StrictBool


class AuthOptionsOut(BaseModel):
    sso_enabled: bool


class MeOut(BaseModel):
    user_id: str
    username: str
    display_name: str
    email: str | None
    roles: list[str]
    permissions: list[str]
    session_id: str
    created_at: datetime
    last_login_at: datetime | None
    mfa_enrollment_required: bool = False

    @classmethod
    def of(cls, p: Principal) -> MeOut:
        return cls(
            user_id=str(p.user_id), username=p.username, display_name=p.display_name, email=p.email,
            roles=sorted(p.roles), permissions=sorted(p.permissions), session_id=p.session_id,
            created_at=p.created_at, last_login_at=p.last_login_at,
            mfa_enrollment_required=p.mfa_enrollment_required,
        )  # fmt: skip


class PermissionOut(BaseModel):
    permission: str
    description: str
    granted: bool


class PermissionsOut(BaseModel):
    roles: list[str]
    permissions: list[PermissionOut]

    @classmethod
    def of(cls, p: Principal, all_permissions: list[PermissionInfo]) -> PermissionsOut:
        return cls(
            roles=sorted(p.roles),
            permissions=[PermissionOut(permission=i.permission, description=i.description, granted=p.can(i.permission))
                         for i in all_permissions],
        )  # fmt: skip


class SessionOut(BaseModel):
    session_id: str
    device: str
    ip: str | None
    started_at: datetime
    last_active_at: datetime
    expires_at: datetime
    current: bool

    @classmethod
    def of(cls, s: SessionRecord, current_session_id: str) -> SessionOut:
        return cls(
            session_id=s.session_id, device=s.device, ip=s.ip, started_at=s.started_at,
            last_active_at=s.last_active_at,
            # Whichever limit comes first, as of the last recorded activity.
            expires_at=min(s.started_at + ABSOLUTE_TIMEOUT, s.last_active_at + IDLE_TIMEOUT),
            current=s.session_id == current_session_id,
        )  # fmt: skip
