"""Unit tests for domain/auth: tokens, session lifetime, device labels and
the new-user rules. Pure functions, no fakes."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from tests.conftest import make_principal

from vigilia.domain.auth import (
    ABSOLUTE_TIMEOUT,
    IDLE_TIMEOUT,
    MAX_PASSWORD_LENGTH,
    MAX_USER_AGENT,
    MIN_PASSWORD_LENGTH,
    TOUCH_INTERVAL,
    InvalidNewUser,
    SessionRecord,
    clip_user_agent,
    describe_device,
    hash_token,
    needs_touch,
    new_token,
    session_state,
    validate_new_user,
)

T0 = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)


def _session(started: datetime = T0, last: datetime = T0, revoked: datetime | None = None) -> SessionRecord:
    return SessionRecord("s1", 1, "Chrome on Windows", "10.0.0.1", started, last, revoked)


class TestTokens:
    def test_tokens_are_long_urlsafe_and_unique(self):
        tokens = {new_token() for _ in range(200)}
        assert len(tokens) == 200
        for t in tokens:
            assert len(t) == 43  # 32 bytes, base64url without padding
            assert set(t) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")

    def test_hash_is_sha256_of_the_token(self):
        assert hash_token("abc") == hashlib.sha256(b"abc").digest()
        assert len(hash_token(new_token())) == 32


class TestSessionState:
    def test_fresh_session_is_active(self):
        assert session_state(_session(), T0) == "active"

    def test_idle_timeout_is_inclusive(self):
        s = _session()
        assert session_state(s, T0 + IDLE_TIMEOUT - timedelta(seconds=1)) == "active"
        assert session_state(s, T0 + IDLE_TIMEOUT) == "idle_expired"

    def test_activity_extends_idle_but_not_absolute(self):
        last = T0 + ABSOLUTE_TIMEOUT - timedelta(minutes=1)
        s = _session(last=last)
        assert session_state(s, T0 + ABSOLUTE_TIMEOUT - timedelta(seconds=1)) == "active"
        assert session_state(s, T0 + ABSOLUTE_TIMEOUT) == "absolute_expired"

    def test_absolute_wins_over_idle(self):
        assert session_state(_session(), T0 + ABSOLUTE_TIMEOUT + IDLE_TIMEOUT) == "absolute_expired"

    def test_revoked_wins_over_everything(self):
        s = _session(revoked=T0)
        assert session_state(s, T0) == "revoked"
        assert session_state(s, T0 + ABSOLUTE_TIMEOUT * 2) == "revoked"

    def test_touch_at_most_once_per_interval(self):
        s = _session()
        assert not needs_touch(s, T0 + TOUCH_INTERVAL - timedelta(seconds=1))
        assert needs_touch(s, T0 + TOUCH_INTERVAL)

    def test_timeouts_match_the_policy(self):
        assert IDLE_TIMEOUT == timedelta(minutes=15)
        assert ABSOLUTE_TIMEOUT == timedelta(hours=12)


class TestDevice:
    @pytest.mark.parametrize(
        ("ua", "label"),
        [
            ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36", "Chrome on Windows"),
            ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Edg/130.0", "Edge on Windows"),
            ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 OPR/115.0", "Opera on Linux"),
            ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5; rv:131.0) Gecko/20100101 Firefox/131.0", "Firefox on macOS"),
            ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 Version/17.5 Safari/605.1.15", "Safari on macOS"),
            ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1", "Safari on iOS"),
            ("Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1", "Safari on iPadOS"),
            ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36", "Chrome on Android"),
            ("Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 Chrome/130.0 Safari/537.36", "Chrome on ChromeOS"),
        ],
    )
    def test_browser_and_system(self, ua, label):
        assert describe_device(ua) == label

    def test_partial_and_unknown(self):
        assert describe_device("curl/8.4.0") == "Unknown device"
        assert describe_device(None) == "Unknown device"
        assert describe_device("") == "Unknown device"
        assert describe_device("Firefox/131.0") == "Firefox"
        assert describe_device("something Windows") == "Windows"

    def test_user_agent_is_clipped(self):
        assert clip_user_agent(None) is None
        assert clip_user_agent("") is None
        assert clip_user_agent("x" * (MAX_USER_AGENT + 10)) == "x" * MAX_USER_AGENT
        assert clip_user_agent("short") == "short"


class TestNewUser:
    ROLES = {"analyst", "auditor"}
    GOOD = "a long enough passphrase"

    def _ok(self, **kw):
        args = {"username": "alice", "display_name": "Alice", "password": self.GOOD, "roles": ("analyst",)} | kw
        validate_new_user(args["username"], args["display_name"], args["password"], args["roles"], self.ROLES)

    def test_valid_user_passes(self):
        self._ok()
        self._ok(username="a.b_c-9", roles=("analyst", "auditor"))
        self._ok(password="x" * MIN_PASSWORD_LENGTH)
        self._ok(password="x" * MAX_PASSWORD_LENGTH)
        self._ok(display_name="x" * 120)

    @pytest.mark.parametrize("username", ["a", "Alice", "_alice", "al ice", "a" * 64, "", "alice!"])
    def test_bad_usernames(self, username):
        with pytest.raises(InvalidNewUser, match="Username"):
            self._ok(username=username)

    @pytest.mark.parametrize("name", ["", "   ", "x" * 121])
    def test_bad_display_names(self, name):
        with pytest.raises(InvalidNewUser, match="Display name"):
            self._ok(display_name=name)

    def test_password_rules(self):
        with pytest.raises(InvalidNewUser, match="at least 12"):
            self._ok(password="x" * (MIN_PASSWORD_LENGTH - 1))
        with pytest.raises(InvalidNewUser, match="at most 1024"):
            self._ok(password="x" * (MAX_PASSWORD_LENGTH + 1))
        with pytest.raises(InvalidNewUser, match="username"):
            self._ok(password="my ALICE password")

    def test_role_rules(self):
        with pytest.raises(InvalidNewUser, match="at least one role"):
            self._ok(roles=())
        with pytest.raises(InvalidNewUser, match=r"Unknown role\(s\): admin, root\. Known: analyst, auditor"):
            self._ok(roles=("root", "analyst", "admin"))


def test_principal_can_checks_membership():
    p = make_principal("ledger:read")
    assert p.can("ledger:read")
    assert not p.can("audit:read")
