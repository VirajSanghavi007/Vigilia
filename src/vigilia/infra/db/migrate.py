"""Apply the Alembic migrations in infra/db/migrations.

    python -m vigilia.infra.db.migrate            # upgrade to head
    python -m vigilia.infra.db.migrate base       # downgrade everything

The config is built in code rather than read from an alembic.ini, so it
works the same from any working directory (CLI, loader, tests).
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from .config import database_url, sqlalchemy_url

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def alembic_config(url: str | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    # ConfigParser treats % as interpolation; a password may contain one.
    cfg.set_main_option("sqlalchemy.url", sqlalchemy_url(url or database_url()).replace("%", "%%"))
    return cfg


def upgrade_to_head(url: str | None = None) -> None:
    command.upgrade(alembic_config(url), "head")


def downgrade_to(revision: str, url: str | None = None) -> None:
    command.downgrade(alembic_config(url), revision)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] != "head":
        downgrade_to(args[0])
    else:
        upgrade_to_head()
    return 0


if __name__ == "__main__":
    sys.exit(main())
