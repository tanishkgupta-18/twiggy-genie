import os
from unittest.mock import Mock

import certifi
import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app import main
from app.config import Settings
from app.database import postgres_connect_args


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


def test_database_failure_is_redacted_and_engine_is_closed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine = Mock()
    failure = OperationalError(
        "SELECT 1", None, psycopg.OperationalError("certificate verify failed; sensitive details")
    )
    monkeypatch.setattr(main, "create_database_engine", Mock(return_value=engine))
    monkeypatch.setattr(main, "check_database", Mock(side_effect=failure))

    settings = Settings(app_env="test", database_url=None)
    with TestClient(main.create_app(settings)) as client:
        result = client.get("/health/ready")
        assert client.get("/health/ready").status_code == 503
        assert client.get("/health/live").status_code == 200

    assert result.status_code == 503
    assert result.json() == {"status": "not_ready", "database": "unavailable"}
    assert caplog.text.count("Database readiness failed") == 1
    assert "driver=OperationalError" in caplog.text
    assert "reason=tls_certificate_verification" in caplog.text
    assert "sensitive details" not in caplog.text
    engine.dispose.assert_called_once()


def test_production_tls_uses_bundle_without_weakening_hostname_checks() -> None:
    url = make_url(
        "postgresql+psycopg://owner@db.example/db?"
        "sslmode=verify-full&sslrootcert=system&channel_binding=require"
    )
    assert postgres_connect_args(url, connect_timeout=3, bundled_ca=True) == {
        "connect_timeout": 3,
        "sslrootcert": certifi.where(),
    }
    custom = url.update_query_dict({"sslrootcert": "/trusted/ca.pem"})
    assert postgres_connect_args(custom, connect_timeout=3, bundled_ca=True) == {
        "connect_timeout": 3
    }
    assert url.query["sslmode"] == "verify-full" and url.query["channel_binding"] == "require"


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
