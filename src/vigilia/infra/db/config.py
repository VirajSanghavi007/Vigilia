"""Where the Postgres database is.

DATABASE_URL wins when set (CI and any shared deployment set it). The
fallback points at the `postgres` service in docker-compose.yml, whose
credentials exist only for local development and are bound to 127.0.0.1.
"""

from __future__ import annotations

import os

# Local docker-compose database only; never a shared or production database.
# 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 ::1 first, the
# port is published on IPv4 only, and every connect stalls ~2s (psycopg2) or
# hangs outright (psycopg 3) before falling back.
DEV_DATABASE_URL = "postgresql://vigilia:vigilia@127.0.0.1:5432/vigilia"


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or DEV_DATABASE_URL


def sqlalchemy_url(url: str) -> str:
    """Pin SQLAlchemy (Alembic) to psycopg2, the driver this project depends on.

    SQLAlchemy 2.1 maps a bare postgresql:// URL to psycopg 3, which is not a
    project dependency (it only happens to be in some environments).
    """
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix):]
    return url
