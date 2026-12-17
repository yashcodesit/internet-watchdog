"""Use the same PostgreSQL settings as FastAPI, or an isolated test connection."""

from alembic import context
from sqlalchemy.engine import Connection

from app.database import engine
from app.models import Base


def migrate(connection: Connection | None = None) -> None:
    context.configure(
        connection=connection,
        url=engine.url if connection is None else None,
        target_metadata=Base.metadata,
        compare_server_default=True,
        literal_binds=connection is None,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    migrate()
elif "connection" in context.config.attributes:
    migrate(context.config.attributes["connection"])
else:
    with engine.connect() as connection:
        migrate(connection)
