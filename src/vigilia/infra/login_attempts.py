from __future__ import annotations

import threading
from collections import defaultdict
from datetime import datetime
from functools import lru_cache

from vigilia.domain.auth import FAILURE_WINDOW, LOCKOUT


class InMemoryLoginAttempts:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, list[datetime]] = defaultdict(list)

    def failures(self, username: str, now: datetime) -> list[datetime]:
        keep = max(FAILURE_WINDOW, LOCKOUT)
        with self._lock:
            kept = [t for t in self._failures.get(username, []) if now - t < keep]
            if kept:
                self._failures[username] = kept
            else:
                self._failures.pop(username, None)
            return list(kept)

    def record_failure(self, username: str, now: datetime) -> None:
        with self._lock:
            self._failures[username].append(now)

    def clear(self, username: str) -> None:
        with self._lock:
            self._failures.pop(username, None)


@lru_cache
def get_login_attempts() -> InMemoryLoginAttempts:
    return InMemoryLoginAttempts()
