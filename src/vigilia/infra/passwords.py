"""Argon2id password hashing: domain.auth.PasswordHasher.

argon2-cffi's defaults follow RFC 9106's second recommended profile
(64 MiB, 3 passes, 4 lanes), so a stolen hash is expensive to brute-force.
"""

from __future__ import annotations

import threading
from functools import lru_cache

from argon2 import PasswordHasher as _Argon2
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# A fixed phrase, hashed once on first use; dummy_verify checks the given
# password against it so an unknown username costs the same as a real one.
_DUMMY_SECRET = "vigilia-dummy-password-for-timing"  # noqa: S105 (not a credential)


class Argon2PasswordHasher:
    def __init__(self, hasher: _Argon2 | None = None) -> None:
        self._ph = hasher or _Argon2()
        self._dummy_hash: str | None = None
        self._lock = threading.Lock()

    def hash(self, password: str) -> str:
        return self._ph.hash(password)

    def verify(self, password_hash: str, password: str) -> bool:
        try:
            return self._ph.verify(password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def dummy_verify(self, password: str) -> None:
        with self._lock:
            if self._dummy_hash is None:
                self._dummy_hash = self._ph.hash(_DUMMY_SECRET)
        self.verify(self._dummy_hash, password)


@lru_cache
def get_password_hasher() -> Argon2PasswordHasher:
    return Argon2PasswordHasher()
