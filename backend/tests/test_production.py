"""Release configuration checks that run without hosted services."""

import pytest
from fastapi.testclient import TestClient
from test_accounts import settings as settings

from app.config import Settings
from app.main import create_app
from scripts.production_db import require_competition_pooler, require_tls_url


def test_production_database_requires_verified_tls_and_direct_migrations() -> None:
    base = "postgresql+psycopg://owner@sample.neon.tech/catalog"
    with pytest.raises(ValueError, match="sslmode=verify-full"):
        require_tls_url(base + "?sslmode=require", direct=True)
    pooled = base.replace("sample.", "sample-pooler.") + "?sslmode=verify-full"
    assert require_tls_url(pooled, direct=False).host == "sample-pooler.neon.tech"
    with pytest.raises(ValueError, match="direct Neon endpoint"):
        require_tls_url(pooled, direct=True)
    assert require_tls_url(base + "?sslmode=verify-full", direct=True).database == "catalog"


def test_render_database_target_is_the_approved_owner_pooler() -> None:
    host = "ep-test.us-east-2.aws.neon.tech"
    base = "postgresql+psycopg://neondb_owner@ep-test-pooler.us-east-2.aws.neon.tech/neondb"
    pool = require_tls_url(base + "?sslmode=verify-full&channel_binding=require", direct=False)
    require_competition_pooler(pool, host)
    for altered in (
        pool.set(host=host),
        pool.set(host="ep-other-pooler.us-east-2.aws.neon.tech"),
        pool.set(database="postgres"),
        pool.set(username="twiggy_app"),
    ):
        with pytest.raises(ValueError, match="approved production Neon pooler"):
            require_competition_pooler(altered, host)
    with pytest.raises(ValueError, match="channel binding"):
        require_competition_pooler(pool.difference_update_query(["channel_binding"]), host)
    with pytest.raises(ValueError, match="channel binding"):
        require_competition_pooler(pool.update_query_dict({"host": "other.example"}), host)


def test_production_secure_cookie_and_exact_auth_origin(settings: Settings) -> None:
    origin = "https://frontend.example"
    config = settings.model_copy(
        update={"app_env": "production", "allowed_web_origins": origin, "eval_token_enabled": False}
    )
    credentials = {"email": "production-check@example.com", "password": "test-only long password"}
    with TestClient(create_app(config), base_url=origin) as client:
        assert (
            client.options(
                "/api/auth/signup",
                headers={
                    "Origin": "https://other.example",
                    "Access-Control-Request-Method": "POST",
                },
            ).headers.get("access-control-allow-origin")
            is None
        )
        denied = client.post(
            "/api/auth/signup", json=credentials, headers={"Origin": "https://other.example"}
        )
        assert denied.status_code == 403
        signed_up = client.post("/api/auth/signup", json=credentials, headers={"Origin": origin})
        assert signed_up.status_code == 201
        for attribute in ("Secure", "HttpOnly", "SameSite=strict", "Path=/api/auth"):
            assert attribute in signed_up.headers["set-cookie"]
        assert "Domain=" not in signed_up.headers["set-cookie"]
        refreshed = client.post("/api/auth/refresh", headers={"Origin": origin})
        assert refreshed.status_code == 200 and "Secure" in refreshed.headers["set-cookie"]
        assert (
            client.post(
                "/api/eval/token",
                json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500},
            ).status_code
            == 404
        )
