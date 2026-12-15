import base64
import hashlib
import json
from dataclasses import dataclass
from hmac import compare_digest
from urllib.error import URLError
from urllib.parse import quote_plus, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import jwt

from vigilia.infra.auth_crypto import OidcConfig


class OidcRejected(Exception):
    pass


@dataclass(frozen=True)
class OidcIdentity:
    subject: str
    verified_email: str | None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode().rstrip("=")


def authorization_url(config: OidcConfig, state: str, nonce: str, verifier: str) -> str:
    query = urlencode({
        "client_id": config.client_id,
        "redirect_uri": config.redirect_uri,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge(verifier),
        "code_challenge_method": "S256",
    })
    return f"{config.authorization_url}?{query}"


def _json_response(request: Request) -> dict:
    try:
        with build_opener(_NoRedirect()).open(request, timeout=5) as response:
            body = response.read(1_048_577)
        if len(body) > 1_048_576:
            raise OidcRejected
        value = json.loads(body)
    except (URLError, OSError, ValueError) as exc:
        raise OidcRejected from exc
    if not isinstance(value, dict):
        raise OidcRejected
    return value


def verify_id_token(token: str, jwks: dict, config: OidcConfig, nonce: str) -> OidcIdentity:
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
            raise OidcRejected
        keys = [
            key for key in jwks["keys"] if key.get("kid") == kid and key.get("kty") == "RSA"
            and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"
            and "verify" in key.get("key_ops", ["verify"])
        ]
        if len(keys) != 1:
            raise OidcRejected
        key = jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key
        if key.key_size < 2048:
            raise OidcRejected
        claims = jwt.decode(
            token, key, algorithms=["RS256"], audience=config.client_id, issuer=config.issuer,
            options={"require": ["iss", "aud", "exp", "iat", "sub", "nonce"]}, leeway=30,
        )
    except (jwt.PyJWTError, KeyError, ValueError, AttributeError, TypeError, OverflowError) as exc:
        raise OidcRejected from exc
    if any(type(claims[name]) is not int for name in ("exp", "iat")):
        raise OidcRejected
    if claims["exp"] <= claims["iat"]:
        raise OidcRejected
    actual_nonce = claims["nonce"]
    if not isinstance(actual_nonce, str) or not compare_digest(actual_nonce.encode(), nonce.encode()):
        raise OidcRejected
    authorized_party = claims.get("azp")
    multiple_audiences = isinstance(claims["aud"], list) and len(claims["aud"]) > 1
    if (multiple_audiences or "azp" in claims) and authorized_party != config.client_id:
        raise OidcRejected
    subject = claims["sub"]
    if not isinstance(subject, str) or not subject or len(subject) > 255 or not subject.isascii() or "\0" in subject:
        raise OidcRejected
    email = claims.get("email")
    verified = None
    if claims.get("email_verified") is True and isinstance(email, str) and "\0" not in email:
        verified = email.strip().lower() or None
    return OidcIdentity(subject, verified)


def exchange(config: OidcConfig, code: str, verifier: str, nonce: str) -> OidcIdentity:
    challenge = urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": config.redirect_uri,
        "code_verifier": verifier,
    }).encode("ascii")
    credentials = f"{quote_plus(config.client_id)}:{quote_plus(config.client_secret)}".encode("ascii")
    basic = base64.b64encode(credentials).decode("ascii")
    tokens = _json_response(Request(
        config.token_url, data=challenge,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
                 "Authorization": f"Basic {basic}"},
    ))
    token = tokens.get("id_token")
    if not isinstance(token, str):
        raise OidcRejected
    jwks = _json_response(Request(config.jwks_url, headers={"Accept": "application/json"}))
    return verify_id_token(token, jwks, config, nonce)
