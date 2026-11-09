"""Unit tests for the argon2 hasher, with real argon2 at cheap settings so
the suite stays fast (the defaults are checked separately)."""

from __future__ import annotations

import argon2
import pytest

from vigilia.infra.passwords import _DUMMY_SECRET, Argon2PasswordHasher, get_password_hasher


@pytest.fixture
def hasher():
    return Argon2PasswordHasher(argon2.PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


def test_round_trip(hasher):
    h = hasher.hash("correct horse battery")
    assert h.startswith("$argon2id$")
    assert hasher.verify(h, "correct horse battery")
    assert not hasher.verify(h, "correct horse batterY")


def test_hashes_are_salted(hasher):
    assert hasher.hash("same") != hasher.hash("same")


@pytest.mark.parametrize("bad", ["", "not a hash", "$argon2id$v=19$m=8,t=1,p=1$broken"])
def test_garbage_hash_is_a_mismatch_not_an_error(hasher, bad):
    assert hasher.verify(bad, "anything") is False


class _Recording:
    """Wraps a real argon2 hasher (its attributes are read-only) and logs calls."""

    def __init__(self, ph, calls):
        self._ph, self._calls = ph, calls

    def hash(self, p):
        self._calls.append(("hash", p))
        return self._ph.hash(p)

    def verify(self, h, p):
        self._calls.append(("verify", p))
        return self._ph.verify(h, p)


def test_dummy_verify_does_real_work_once_per_hasher():
    calls = []
    hasher = Argon2PasswordHasher(_Recording(argon2.PasswordHasher(time_cost=1, memory_cost=8, parallelism=1), calls))
    assert hasher.dummy_verify("guess one") is None
    hasher.dummy_verify(_DUMMY_SECRET)  # even the matching phrase reveals nothing
    assert calls == [("hash", _DUMMY_SECRET), ("verify", "guess one"), ("verify", _DUMMY_SECRET)]


def test_default_is_one_shared_argon2id_hasher_with_strong_settings():
    h = get_password_hasher()
    assert h is get_password_hasher()
    assert (h._ph.time_cost, h._ph.memory_cost, h._ph.parallelism) == (3, 65536, 4)
    assert h._ph.type is argon2.Type.ID
