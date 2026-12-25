"""Validate production PostgreSQL settings, optionally checking the actual TLS connection."""

import argparse
import os
import sys

import psycopg
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.config import Settings
from app.database import database_failure_details, postgres_connect_args


def require_tls_url(value: str, *, direct: bool) -> URL:
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise ValueError("Use a valid PostgreSQL connection URL.") from None
    if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
        raise ValueError("Use a postgresql+psycopg URL with a hostname and database.")
    if url.query.get("sslmode") != "verify-full":
        raise ValueError("Production database URLs require sslmode=verify-full.")
    if direct and "-pooler" in url.host.split(".")[0]:
        raise ValueError("Use the direct Neon endpoint for migrations and imports.")
    return url


def require_competition_pooler(url: URL, direct_host: str) -> None:
    pooler = direct_host.replace(".", "-pooler.", 1)
    if (
        not direct_host.endswith(".us-east-2.aws.neon.tech")
        or "-pooler" in direct_host.split(".")[0]
        or url.host != pooler
        or url.port not in (None, 5432)
        or url.database != "neondb"
        or url.username != "neondb_owner"
    ):
        raise ValueError("DATABASE_URL must use the approved production Neon pooler and owner.")
    if url.query.get("channel_binding") != "require" or set(url.query) - {
        "sslmode",
        "sslrootcert",
        "channel_binding",
    }:
        raise ValueError("Use the approved Neon TLS parameters with channel binding required.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--migration", action="store_true", help="Check MIGRATION_DATABASE_URL")
    parser.add_argument("--probe", action="store_true", help="Connect and verify TLS and SELECT 1")
    parser.add_argument(
        "--competition-runtime", action="store_true", help="Check the Render target"
    )
    args = parser.parse_args()
    if args.migration and args.competition_runtime:
        parser.error("Choose the direct migration check or the pooled runtime check.")
    try:
        settings = Settings()
    except ValueError:
        print("Invalid application settings.", file=sys.stderr)
        return 1
    value = settings.migration_database_url if args.migration else settings.database_url
    if value is None:
        name = "MIGRATION_DATABASE_URL" if args.migration else "DATABASE_URL"
        print(f"Set {name} before running the production database check.", file=sys.stderr)
        return 1
    try:
        url = require_tls_url(value.get_secret_value(), direct=args.migration)
        if args.competition_runtime:
            require_competition_pooler(url, os.environ.get("NEON_PRODUCTION_DIRECT_HOST", ""))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.probe:
        connect_args = postgres_connect_args(
            url,
            connect_timeout=8,
            bundled_ca=args.competition_runtime or settings.app_env in ("staging", "production"),
        )
        if args.competition_runtime:
            source = "bundled CA" if "sslrootcert" in connect_args else "configured CA"
            print(
                f"PostgreSQL startup probe: libpq={psycopg.pq.version()} trust={source}", flush=True
            )
        engine = create_engine(
            url,
            poolclass=NullPool,
            connect_args=connect_args,
            hide_parameters=True,
        )
        try:
            with engine.connect() as connection:
                driver = connection.connection.driver_connection
                if (
                    driver is None
                    or not driver.pgconn.ssl_in_use
                    or connection.scalar(text("SELECT 1")) != 1
                ):
                    print("The PostgreSQL TLS probe failed.", file=sys.stderr)
                    return 1
        except SQLAlchemyError as exc:
            print(
                f"PostgreSQL startup probe failed: {database_failure_details(exc)}", file=sys.stderr
            )
            return 1
        finally:
            engine.dispose()
    print("PostgreSQL TLS connection verified." if args.probe else "PostgreSQL TLS URL validated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
