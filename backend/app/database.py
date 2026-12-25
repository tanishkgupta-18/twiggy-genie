"""PostgreSQL engine and readiness query."""

import re

import certifi
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.config import Settings


def postgres_connect_args(
    url: URL, *, connect_timeout: int, bundled_ca: bool
) -> dict[str, str | int]:
    args: dict[str, str | int] = {"connect_timeout": connect_timeout}
    if (
        bundled_ca
        and url.query.get("sslmode") == "verify-full"
        and url.query.get("sslrootcert") in (None, "system")
    ):
        # The binary driver's OpenSSL trust lookup can differ from the host's.
        args["sslrootcert"] = certifi.where()
    return args


def database_failure_details(error: SQLAlchemyError) -> str:
    """Describe a failure with fixed labels and SQLSTATE, never raw driver text."""
    original = getattr(error, "orig", error)
    state = getattr(original, "sqlstate", None)
    sqlstate = state if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state) else "n/a"
    message = str(original).casefold()
    categories = (
        ("does not match host name", "tls_hostname_mismatch"),
        ("certificate verify failed", "tls_certificate_verification"),
        ("root certificate file", "tls_root_certificate"),
        ("default verify paths", "tls_root_certificate"),
        ("invalid connection option", "invalid_connection_option"),
        ("channel binding", "channel_binding"),
        ("password authentication failed", "authentication"),
        ("could not translate host name", "dns_resolution"),
        ("timeout expired", "connect_timeout"),
        ("connection timed out", "connect_timeout"),
        ("connection refused", "connection_refused"),
        ("connection reset", "connection_reset"),
    )
    code_categories = {
        "28P01": "authentication",
        "3D000": "database_missing",
        "42P01": "table_missing",
        "42501": "insufficient_privilege",
        "53300": "connection_limit",
        "57014": "query_cancelled",
    }
    reason = (
        "pool_timeout"
        if isinstance(error, PoolTimeout)
        else code_categories.get(sqlstate)
        or next((label for phrase, label in categories if phrase in message), "unclassified")
    )
    return (
        f"exception={type(error).__name__} driver={type(original).__name__} "
        f"sqlstate={sqlstate} reason={reason}"
    )


def create_database_engine(settings: Settings) -> Engine | None:
    if settings.database_url is None:
        return None
    url = make_url(settings.database_url.get_secret_value())
    return create_engine(
        url,
        connect_args=postgres_connect_args(
            url, connect_timeout=3, bundled_ca=settings.app_env in ("staging", "production")
        ),
        pool_size=5,
        max_overflow=0,
        pool_timeout=3,
        pool_pre_ping=True,
        hide_parameters=True,
    )


def check_database(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL statement_timeout = '2000ms'"))
        connection.execute(text("SELECT 1")).scalar_one()
