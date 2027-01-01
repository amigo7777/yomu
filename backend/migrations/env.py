"""Transactional PostgreSQL migrations using the application's DSN."""
from alembic import context
from sqlalchemy import text

from app.db import Base, engine
from app import models  # noqa: F401
from app.kb import models as kb_models, lexicon_models  # noqa: F401

config = context.config


def migrate(connection):
    if connection.dialect.name != "postgresql":
        raise RuntimeError("Yomu migrations require PostgreSQL")
    connection.execute(text("SET LOCAL lock_timeout = '30s'"))
    # Serialize concurrent Yomu migration processes in the same database.
    connection.execute(text("SELECT pg_advisory_xact_lock(7210130261201)"))
    context.configure(
        connection=connection, target_metadata=Base.metadata,
        compare_type=True, compare_server_default=True,
        transactional_ddl=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run(connection):
    if connection.in_transaction():
        migrate(connection)
    else:
        with connection.begin():
            migrate(connection)


if context.is_offline_mode():
    raise RuntimeError("Offline SQL is not supported: the baseline must inspect PostgreSQL")
elif config.attributes.get("connection") is not None:
    run(config.attributes["connection"])
else:
    with engine.connect() as connection:
        run(connection)
