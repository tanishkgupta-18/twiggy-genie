import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema


def run_migration(engine: Engine, operation: str, revision: str | None = None) -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        if operation == "upgrade":
            command.upgrade(config, revision or "head")
        elif operation == "downgrade":
            command.downgrade(config, revision or "base")
        else:
            command.check(config)


@pytest.fixture
def empty_postgres() -> Iterator[Engine]:
    value = os.getenv("TWIGGY_TEST_DATABASE_URL")
    if not value:
        pytest.skip("Set TWIGGY_TEST_DATABASE_URL to run PostgreSQL integration tests")
    url = make_url(value)
    if url.drivername != "postgresql+psycopg":
        pytest.fail("Integration tests require PostgreSQL with psycopg")
    schema = f"twiggy_test_{uuid4().hex}"
    admin = create_engine(url, poolclass=NullPool)
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    test_url = url.update_query_dict({"options": f"-csearch_path={schema}"})
    engine = create_engine(test_url, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


@pytest.fixture
def migrated_postgres(empty_postgres: Engine) -> Engine:
    run_migration(empty_postgres, "upgrade")
    return empty_postgres
