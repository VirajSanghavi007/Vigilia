"""Alembic environment: online mode only, raw-SQL migrations (no ORM metadata)."""

from alembic import context
from sqlalchemy import create_engine, pool

url = context.config.get_main_option("sqlalchemy.url")
# connect_timeout: fail fast with an error instead of hanging when the
# database is unreachable.
engine = create_engine(url, poolclass=pool.NullPool, connect_args={"connect_timeout": 10})

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=None, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()
