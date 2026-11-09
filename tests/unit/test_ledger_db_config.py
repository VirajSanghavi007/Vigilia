"""Unit tests for where the ledger database is: config.py, the Alembic config
and the get_ledger_reader factory. No Postgres."""

from __future__ import annotations

import pytest

from vigilia.infra.db import get_ledger_reader
from vigilia.infra.db.config import DEV_DATABASE_URL, database_url, sqlalchemy_url
from vigilia.infra.db.migrate import alembic_config


@pytest.fixture
def no_cache():
    get_ledger_reader.cache_clear()
    yield
    get_ledger_reader.cache_clear()


class TestDatabaseUrl:
    def test_env_wins(self, monkeypatch):
        monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db:5432/x")
        assert database_url() == "postgresql://u:p@db:5432/x"

    @pytest.mark.parametrize("value", [None, ""])
    def test_falls_back_to_local_compose_db(self, monkeypatch, value):
        if value is None:
            monkeypatch.delenv("DATABASE_URL", raising=False)
        else:
            monkeypatch.setenv("DATABASE_URL", value)
        assert database_url() == DEV_DATABASE_URL
        assert "127.0.0.1" in DEV_DATABASE_URL  # not localhost (IPv6 stall on Windows)


class TestSqlalchemyUrl:
    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("postgresql://u:p@h:1/d", "postgresql+psycopg2://u:p@h:1/d"),
            ("postgres://u:p@h:1/d", "postgresql+psycopg2://u:p@h:1/d"),
            ("postgresql+psycopg2://u:p@h:1/d", "postgresql+psycopg2://u:p@h:1/d"),
        ],
    )
    def test_pins_psycopg2(self, url, expected):
        assert sqlalchemy_url(url) == expected


def test_alembic_config_keeps_percent_in_password():
    url = "postgresql://u:p%40ss%%word@h:1/d"
    cfg = alembic_config(url)
    assert cfg.get_main_option("sqlalchemy.url") == "postgresql+psycopg2://u:p%40ss%%word@h:1/d"
    assert cfg.get_main_option("script_location").endswith("migrations")


def test_get_ledger_reader_uses_database_url_and_is_shared(monkeypatch, no_cache):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@elsewhere:5432/x")
    reader = get_ledger_reader()
    assert reader._dsn == "postgresql://u:p@elsewhere:5432/x"
    assert get_ledger_reader() is reader
