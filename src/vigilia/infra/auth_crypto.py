import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from cryptography.fernet import Fernet


def mfa_cipher() -> Fernet | None:
    key = os.environ.get("VIGILIA_MFA_KEY")
    if not key:
        return None
    try:
        return Fernet(key.encode("ascii"))
    except ValueError:
        return None


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    authorization_url: str
    token_url: str
    jwks_url: str
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str


def oidc_config() -> OidcConfig | None:
    values = [os.environ.get(f"VIGILIA_OIDC_{name}", "").strip() for name in (
        "ISSUER", "AUTHORIZATION_URL", "TOKEN_URL", "JWKS_URL", "CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI"
    )]
    if not all(values):
        return None
    try:
        for url in (*values[:4], values[-1]):
            parts = urlsplit(url)
            if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                    or parts.fragment or parts.query or any(char.isspace() for char in url)):
                return None
    except ValueError:
        return None
    if not values[-1].endswith("/v1/auth/oidc/callback"):
        return None
    return OidcConfig(*values)
