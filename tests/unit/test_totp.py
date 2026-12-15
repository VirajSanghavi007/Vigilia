from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from vigilia.domain.auth.factors import matching_step, new_totp_secret, totp_code, totp_uri

RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.mark.parametrize(("timestamp", "expected"), [
    (59, "287082"),
    (1111111109, "081804"),
    (1111111111, "050471"),
    (1234567890, "005924"),
    (2000000000, "279037"),
    (20000000000, "353130"),
])
def test_rfc_6238_sha1_vectors_as_six_digits(timestamp, expected):
    assert totp_code(RFC_SECRET, timestamp // 30) == expected


def test_totp_accepts_only_the_neighbouring_steps_and_checks_the_code():
    now = datetime.fromtimestamp(1234567890, UTC)
    current = int(now.timestamp()) // 30
    for offset in (-1, 0, 1):
        assert matching_step(RFC_SECRET, totp_code(RFC_SECRET, current + offset), now) == current + offset
    for code in (totp_code(RFC_SECRET, current - 2), totp_code(RFC_SECRET, current + 2), "000000", "１２３４５６"):
        assert matching_step(RFC_SECRET, code, now) is None


def test_totp_setup_uri_includes_account_issuer_and_unique_secret():
    secret = new_totp_secret()
    assert len(secret) == 32 and secret != new_totp_secret()
    uri = urlsplit(totp_uri("analyst.name", secret))
    assert (uri.scheme, uri.netloc, uri.path) == ("otpauth", "totp", "/Vigilia:analyst.name")
    assert parse_qs(uri.query) == {"secret": [secret], "issuer": ["Vigilia"]}
