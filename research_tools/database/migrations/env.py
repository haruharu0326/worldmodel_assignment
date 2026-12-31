"""The DB URL is supplied by the registering host and never committed."""
import os

import sqlalchemy as sa
from alembic import context


def migrate(conn):
    context.configure(connection=conn)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url="postgresql+psycopg://", literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif "connection" in context.config.attributes:
    migrate(context.config.attributes["connection"])
else:
    url = sa.engine.make_url(os.environ["DATABASE_URL"])
    if url.drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must use postgresql+psycopg")
    engine = sa.create_engine(url, hide_parameters=True, poolclass=sa.pool.NullPool)
    with engine.connect() as connection:
        migrate(connection)
