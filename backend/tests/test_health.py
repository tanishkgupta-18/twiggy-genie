import os
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import OperationalError

from app import main
from app.config import Settings


def test_liveness_without_database() -> None:
    settings = Settings(app_env="test", database_url=None)
    with TestClient(main.create_app(settings)) as client:
        result = client.get("/health/live")

    assert result.status_code == 200
    assert result.json() == {"status": "alive"}


def test_readiness_requires_database() -> None:
    settings = Settings(app_env="test", database_url=None)
    with TestClient(main.create_app(settings)) as client:
        result = client.get("/health/ready")

    assert result.status_code == 503
    assert result.json() == {"status": "not_ready", "database": "unconfigured"}


def test_database_failure_is_redacted_and_engine_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = Mock()
    failure = OperationalError("SELECT 1", None, RuntimeError("sensitive connection details"))
    monkeypatch.setattr(main, "create_database_engine", Mock(return_value=engine))
    monkeypatch.setattr(main, "check_database", Mock(side_effect=failure))

    settings = Settings(app_env="test", database_url=None)
    with TestClient(main.create_app(settings)) as client:
        result = client.get("/health/ready")
        assert client.get("/health/live").status_code == 200

    assert result.status_code == 503
    assert result.json() == {"status": "not_ready", "database": "unavailable"}
    engine.dispose.assert_called_once()


@pytest.mark.parametrize(
    "url", ["not-a-url", "sqlite:///local.db", "postgresql+psycopg://localhost"]
)
def test_configuration_requires_a_postgres_database(url: str) -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL must"):
        Settings(app_env="test", database_url=SecretStr(url))


def test_configuration_reads_database_url_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgresql+psycopg://twiggy@127.0.0.1/twiggy"
    monkeypatch.setenv("DATABASE_URL", url)

    settings = Settings(app_env="test")

    assert settings.database_url == SecretStr(url)


def test_readiness_connects_to_real_postgres() -> None:
    url = os.getenv("TWIGGY_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TWIGGY_TEST_DATABASE_URL to run the PostgreSQL probe")

    settings = Settings(app_env="test", database_url=SecretStr(url))
    with TestClient(main.create_app(settings)) as client:
        result = client.get("/health/ready")

    assert result.status_code == 200
    assert result.json() == {"status": "ready", "database": "reachable"}
