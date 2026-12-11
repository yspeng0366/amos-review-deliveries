"""Alembic environment.

Database URL resolution order:
1. DATABASE_URL environment variable (deployment / tests set this)
2. sqlalchemy.url from alembic.ini (local-dev fallback)

Percent-sign handling: DATABASE_URL values routinely contain URL-encoded
characters such as %40 in passwords. Passing such a URL through
ConfigParser-backed config (set_main_option / get_main_option) triggers
interpolation errors, so the raw URL is kept in a module variable and
used directly; when it is mirrored into the config for other consumers
it is escaped (%%). The URL — and any password inside it — is never
logged by this module.

target_metadata is the M1 model metadata, so `alembic check` and
autogenerate compare the migrated schema against app/models.py.
"""
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import create_engine, pool
from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

RAW_DB_URL = os.environ.get("DATABASE_URL") or config.get_main_option("sqlalchemy.url")
if os.environ.get("DATABASE_URL"):
    # Mirror into config ONLY in escaped form so ConfigParser interpolation
    # can never corrupt or reject it; consumers that read it back through
    # get_main_option receive the original URL after unescaping.
    config.set_main_option("sqlalchemy.url", RAW_DB_URL.replace("%", "%%"))

from app.db import Base  # noqa: E402
from app import models  # noqa: E402,F401

target_metadata = Base.metadata

def run_migrations_offline():
    context.configure(
        url=RAW_DB_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online():
    # Build the engine from the raw URL directly — never round-trip it
    # through ConfigParser.
    connectable = create_engine(RAW_DB_URL, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        # Concurrent startup/migration (Stage 2): serialize migrators
        # on PG with a session advisory lock so two replicas booting
        # together cannot race DDL (loser previously died on
        # duplicate alembic_version / table creation). The loser
        # waits, then sees head and no-ops. Session lock survives
        # the migration transaction commits; released explicitly.
        locked = connection.dialect.name == "postgresql"
        if locked:
            from sqlalchemy import text
            connection.execute(
                text("SELECT pg_advisory_lock(hashtext('amos_alembic_migration'))"))
            connection.commit()
        try:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
        finally:
            if locked:
                from sqlalchemy import text
                connection.execute(
                    text("SELECT pg_advisory_unlock(hashtext('amos_alembic_migration'))"))
                connection.commit()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
