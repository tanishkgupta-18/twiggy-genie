"""Configuration shared by the backend entry points."""

from datetime import time
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPOSITORY_ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    database_url: SecretStr | None = None
    migration_database_url: SecretStr | None = None
    dataset_dir: Path = REPOSITORY_ROOT / "data"
    jwt_secret: SecretStr | None = None
    jwt_issuer: str = Field(default="urn:twiggy:local", min_length=1, max_length=128)
    web_access_token_ttl_seconds: int = Field(default=900, gt=0, le=3600)
    web_refresh_ttl_seconds: int = Field(default=604800, gt=0, le=2592000)
    eval_token_ttl_seconds: int = Field(default=3600, gt=0, le=86400)
    mcp_token_ttl_seconds: int = Field(default=900, gt=0, le=3600)
    mcp_statement_timeout_seconds: float = Field(default=15.0, ge=0.001, le=60)
    allowed_mcp_hosts: str = "127.0.0.1:*,localhost:*,[::1]:*"
    allowed_mcp_origins: str = "http://localhost:6274,http://127.0.0.1:6274"
    mcp_internal_url: str = "http://127.0.0.1:8000/mcp"
    llm_provider: Literal["gemini"] = "gemini"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_temperature: float | None = Field(default=None, ge=0, le=2)
    gemini_timeout_seconds: float = Field(default=12.0, ge=1, le=25)
    genie_preview_encryption_key: SecretStr | None = None
    genie_turn_timeout_seconds: float = Field(default=45.0, ge=5, le=90)
    eval_token_enabled: bool = False
    eval_token_limit_per_ip_per_minute: int = Field(default=30, gt=0)
    eval_token_limit_global_per_minute: int = Field(default=180, gt=0)
    auth_limit_per_ip_per_minute: int = Field(default=20, gt=0)
    auth_limit_global_per_minute: int = Field(default=120, gt=0)
    allowed_web_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    catalog_service_clock: Literal["live", "simulation"] = "live"
    catalog_simulated_local_time: time | None = None
    delivery_speed_kmh: float = Field(default=20.0, gt=0, le=200)
    min_travel_minutes: int = Field(default=1, ge=1, le=60)
    confirmation_ttl_seconds: int = Field(default=300, ge=1, le=3600)
    order_simulation_mode: Literal["standard", "accelerated"] = "standard"
    order_accelerated_step_seconds: int = Field(default=5, ge=1, le=600)
    order_accept_seconds: int = Field(default=15, ge=1, le=600)
    order_prepare_seconds: int = Field(default=30, ge=2, le=1200)
    order_simulator_enabled: bool = True
    order_tick_seconds: float = Field(default=1.0, ge=0.05, le=60)

    @field_validator("gemini_model", mode="before")
    @classmethod
    def gemini_model_id(cls, value: object) -> object:
        return "gemini-3.5-flash-lite" if value == "model_id_here" else value

    @model_validator(mode="after")
    def check_service_clock(self) -> "Settings":
        value = self.catalog_simulated_local_time
        if self.catalog_service_clock == "simulation" and value is None:
            raise ValueError("CATALOG_SIMULATED_LOCAL_TIME is required in simulation mode")
        if value is not None and value.tzinfo is not None:
            raise ValueError("CATALOG_SIMULATED_LOCAL_TIME must be a local wall time")
        if self.order_prepare_seconds <= self.order_accept_seconds:
            raise ValueError("ORDER_PREPARE_SECONDS must follow ORDER_ACCEPT_SECONDS")
        return self

    @field_validator("database_url", "migration_database_url")
    @classmethod
    def check_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        try:
            url = make_url(value.get_secret_value())
        except ArgumentError:
            raise ValueError("DATABASE_URL must be a valid PostgreSQL connection URL") from None
        if url.drivername != "postgresql+psycopg" or not url.database:
            raise ValueError("DATABASE_URL must use postgresql+psycopg and specify a database")
        return value

    @field_validator("jwt_secret")
    @classmethod
    def check_jwt_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            secret = value.get_secret_value()
            if len(secret.encode("utf-8")) < 32 or secret.startswith("replace_with_"):
                raise ValueError("JWT_SECRET must be a private random key of at least 32 bytes")
        return value
