import base64
import json
from datetime import UTC, datetime
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from vigilia.infra import oidc

ISSUER = "https://issuer.example"
CONFIG = oidc.OidcConfig(ISSUER, f"{ISSUER}/authorize", f"{ISSUER}/token", f"{ISSUER}/jwks",
                         "vigilia", "fake-client", "https://testserver/v1/auth/oidc/callback")


class FakeIdp:
    def __init__(self, monkeypatch):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        self.jwks = {"keys": [dict(jwk, kid="primary", alg="RS256", use="sig")]}
        self.pending = {}
        self.requests = []
        self.overrides = {}
        self.signing_key = self.key
        monkeypatch.setattr(oidc, "build_opener", lambda *handlers: self)

    def authorise(self, url, code="test-code"):
        parts = urlsplit(url)
        assert parts._replace(query="").geturl() == CONFIG.authorization_url
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
        assert query["client_id"] == CONFIG.client_id and query["redirect_uri"] == CONFIG.redirect_uri
        assert query["code_challenge_method"] == "S256" and query["response_type"] == "code"
        self.pending[code] = query
        return query["state"], code

    def id_token(self, nonce, **overrides):
        now = int(datetime.now(UTC).timestamp())
        claims = {"iss": ISSUER, "aud": CONFIG.client_id, "iat": now - 1, "exp": now + 300,
                  "sub": "stable-subject", "nonce": nonce, "email": "Alice@Example.com", "email_verified": True}
        claims.update(overrides)
        return jwt.encode(claims, self.signing_key, algorithm="RS256", headers={"kid": "primary"})

    def open(self, request, timeout):
        self.requests.append(request.full_url)
        assert timeout == 5
        if request.full_url == CONFIG.jwks_url:
            return BytesIO(json.dumps(self.jwks).encode())
        assert request.full_url == CONFIG.token_url
        assert request.get_header("Authorization") == "Basic " + base64.b64encode(b"vigilia:fake-client").decode()
        payload = {name: values[0] for name, values in parse_qs(request.data.decode()).items()}
        pending = self.pending.pop(payload["code"])
        assert payload["grant_type"] == "authorization_code" and payload["redirect_uri"] == CONFIG.redirect_uri
        assert oidc.pkce_challenge(payload["code_verifier"]) == pending["code_challenge"]
        claims = {"nonce": pending["nonce"]}
        claims.update(self.overrides)
        return BytesIO(json.dumps({"id_token": self.id_token(**claims)}).encode())
