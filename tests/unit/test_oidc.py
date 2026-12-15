from datetime import UTC, datetime

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from tests.oidc_fake import CONFIG, FakeIdp

from vigilia.infra.auth_crypto import oidc_config
from vigilia.infra.oidc import OidcRejected, pkce_challenge, verify_id_token


@pytest.fixture
def idp(monkeypatch):
    return FakeIdp(monkeypatch)


def test_pkce_rfc_7636_vector():
    assert pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == (
        "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )


def test_verified_email_and_subject_are_extracted_only_from_a_valid_id_token(idp):
    identity = verify_id_token(idp.id_token("nonce"), idp.jwks, CONFIG, "nonce")
    assert identity.subject == "stable-subject" and identity.verified_email == "alice@example.com"
    token = idp.id_token("nonce", email_verified="true")
    assert verify_id_token(token, idp.jwks, CONFIG, "nonce").verified_email is None


@pytest.mark.parametrize("claims", [
    {"iss": "https://other.example"},
    {"aud": "different-client"},
    {"aud": ["vigilia", "third-party"]},
    {"azp": "third-party"},
    {"sub": ""},
    {"exp": 1},
    {"iat": 9999999999},
    {"nonce": "wrong"},
])
def test_id_token_rejects_substituted_claims(idp, claims):
    nonce = claims.get("nonce", "nonce")
    token = idp.id_token(nonce, **{k: v for k, v in claims.items() if k != "nonce"})
    with pytest.raises(OidcRejected):
        verify_id_token(token, idp.jwks, CONFIG, "nonce")


def test_same_kid_with_another_private_key_is_rejected(idp):
    idp.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(OidcRejected):
        verify_id_token(idp.id_token("nonce"), idp.jwks, CONFIG, "nonce")


def test_unsigned_id_token_and_unknown_key_are_rejected(idp):
    with pytest.raises(OidcRejected):
        verify_id_token(jwt.encode({"iat": int(datetime.now(UTC).timestamp())}, key="", algorithm="none",
                                   headers={"kid": "primary"}), idp.jwks, CONFIG, "nonce")
    with pytest.raises(OidcRejected):
        verify_id_token(idp.id_token("nonce"), {"keys": []}, CONFIG, "nonce")


def test_sso_requires_complete_https_configuration(monkeypatch):
    for name, value in {
        "ISSUER": CONFIG.issuer, "AUTHORIZATION_URL": CONFIG.authorization_url, "TOKEN_URL": CONFIG.token_url,
        "JWKS_URL": CONFIG.jwks_url, "CLIENT_ID": CONFIG.client_id, "CLIENT_SECRET": CONFIG.client_secret,
        "REDIRECT_URI": CONFIG.redirect_uri,
    }.items():
        monkeypatch.setenv(f"VIGILIA_OIDC_{name}", value)
    assert oidc_config() == CONFIG
    monkeypatch.setenv("VIGILIA_OIDC_TOKEN_URL", "http://issuer.example/token")
    assert oidc_config() is None
    monkeypatch.delenv("VIGILIA_OIDC_CLIENT_ID")
    assert oidc_config() is None
