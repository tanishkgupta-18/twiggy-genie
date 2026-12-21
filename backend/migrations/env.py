"""Configure Alembic with the direct database connection."""

from alembic import context
from sqlalchemy import Connection, create_engine, pool

from app.config import Settings
from app.order_models import Order


def database_url() -> str:
    settings = Settings()
    value = settings.migration_database_url or settings.database_url
    if value is None:
        raise RuntimeError("Set MIGRATION_DATABASE_URL or DATABASE_URL before running migrations")
    return value.get_secret_value()


def migrate(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Order.metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=database_url(),
        target_metadata=Order.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    supplied_connection = context.config.attributes.get("connection")
    if isinstance(supplied_connection, Connection):
        migrate(supplied_connection)
    else:
        engine = create_engine(
            database_url(),
            poolclass=pool.NullPool,
            hide_parameters=True,
            connect_args={"connect_timeout": 3},
        )
        try:
            with engine.connect() as connection:
                migrate(connection)
        finally:
            engine.dispose()
