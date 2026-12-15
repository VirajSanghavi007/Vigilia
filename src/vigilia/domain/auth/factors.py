import base64
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import quote, urlencode

FLOW_LIFETIME = timedelta(minutes=5)
SETUP_LIFETIME = timedelta(minutes=10)
MFA_POLICY = "auth:mfa_policy"
TOTP_INTERVAL = 30


@dataclass(frozen=True)
class MfaAccount:
    required: bool
    secret: bytes | None = field(repr=False)
    pending_secret: bytes | None = field(repr=False)
    pending_until: datetime | None


@dataclass(frozen=True)
class AuthFlow:
    kind: Literal["mfa", "oidc"]
    expires_at: datetime
    user_id: int | None = None
    username: str | None = None
    nonce: str | None = field(default=None, repr=False)
    verifier: str | None = field(default=None, repr=False)
    browser_hash: bytes | None = field(default=None, repr=False)
    prior_hash: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class MfaProof:
    step: int | None = None
    recovery_hash: bytes | None = field(default=None, repr=False)


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def totp_uri(username: str, secret: str) -> str:
    label = quote(f"Vigilia:{username}", safe=":")
    return f"otpauth://totp/{label}?{urlencode({'secret': secret, 'issuer': 'Vigilia'})}"


def totp_code(secret: str, step: int) -> str:
    digest = hmac.digest(base64.b32decode(secret), step.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    number = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def matching_step(secret: str, code: str, now: datetime) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    current = int(now.timestamp()) // TOTP_INTERVAL
    for step in (current, current - 1, current + 1):
        if step >= 0 and hmac.compare_digest(totp_code(secret, step), code):
            return step
    return None
