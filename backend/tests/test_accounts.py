from datetime import UTC, datetime, timedelta, tzinfo
from secrets import token_urlsafe
from typing import Self
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.accounts import REFRESH_COOKIE
from app.catalog_types import Diet
from app.config import Settings
from app.main import create_app
from app.models import Profile, User, WebSession
from app.security import TokenPurpose, TokenRejected, authenticate_token, refresh_digest

PASSWORD = "test-only passphrase 04"


@pytest.fixture
def settings(migrated_postgres: Engine) -> Settings:
    return Settings(
        app_env="test",
        database_url=SecretStr(migrated_postgres.url.render_as_string(hide_password=False)),
        jwt_secret=SecretStr(token_urlsafe(48)),
        eval_token_enabled=True,
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def register(client: TestClient, email: str = "first@example.com") -> str:
    response = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"token"}
    token = response.json()["token"]
    assert isinstance(token, str)
    return token


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_registration_argon2_cookie_and_login(
    client: TestClient,
    migrated_postgres: Engine,
) -> None:
    with client:
        resp = client.post(
            "/api/auth/signup", json={"email": "First@EXAMPLE.com", "password": PASSWORD}
        )
        assert resp.status_code == 201, resp.text
        cookie = resp.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api/auth" in cookie
        assert resp.headers["cache-control"] == "no-store"
        raw_refresh = client.cookies[REFRESH_COOKIE]
        assert raw_refresh not in resp.text
        own = client.get("/api/auth/me", headers=auth(resp.json()["token"]))
        assert own.status_code == 200 and own.json()["email"] == "first@example.com"
        duplicate = client.post(
            "/api/auth/signup", json={"email": "FIRST@example.com", "password": PASSWORD}
        )
        assert duplicate.status_code == 409
        bad = client.post(
            "/api/auth/login", json={"email": "first@example.com", "password": "wrong"}
        )
        missing = client.post(
            "/api/auth/login", json={"email": "absent@example.com", "password": "wrong"}
        )
        assert bad.status_code == missing.status_code == 401
        assert bad.json() == missing.json()
        login = client.post(
            "/api/auth/login", json={"email": "first@example.com", "password": PASSWORD}
        )
        assert login.status_code == 200 and set(login.json()) == {"token"}
    with Session(migrated_postgres) as db:
        user = db.scalar(select(User).where(User.email == "first@example.com"))
        session = db.scalar(
            select(WebSession).where(WebSession.refresh_digest == refresh_digest(raw_refresh))
        )
        assert user is not None and user.password_hash is not None
        assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
        assert session is not None and session.refresh_digest != raw_refresh


def test_refresh_rotation_replay_expiry_and_logout(
    client: TestClient,
    migrated_postgres: Engine,
) -> None:
    with client:
        web = register(client)
        previous = client.cookies[REFRESH_COOKIE]
        denied = client.post("/api/auth/refresh", headers={"Origin": "https://unknown.example"})
        assert denied.status_code == 403
        refreshed = client.post("/api/auth/refresh")
        assert refreshed.status_code == 200
        assert previous != client.cookies[REFRESH_COOKIE]
        replay = client.post(
            "/api/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE}={previous}"}
        )
        assert replay.status_code == 401
        logged_out = client.post("/api/auth/logout")
        assert logged_out.status_code == 204 and not logged_out.content
        assert client.get("/api/profile", headers=auth(web)).status_code == 401
        assert (
            client.get("/api/profile", headers=auth(refreshed.json()["token"])).status_code == 401
        )
        assert client.post("/api/auth/refresh").status_code == 401
        current = register(client, "second@example.com")
        with Session(migrated_postgres) as db, db.begin():
            session = db.scalar(
                select(WebSession).where(
                    WebSession.refresh_digest == refresh_digest(client.cookies[REFRESH_COOKIE])
                )
            )
            assert session is not None
            session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        assert client.post("/api/auth/refresh").status_code == 401
        assert client.get("/api/profile", headers=auth(current)).status_code == 401


def test_profile_revision_and_owner_isolation(client: TestClient) -> None:
    with client:
        token_one = register(client)
        token_two = register(client, "second@example.com")
        assert client.get("/api/profile").status_code == 401
        own_headers = auth(token_one)
        first = client.get("/api/profile", headers=own_headers)
        assert first.status_code == 200 and first.json()["revision"] == 0
        changes = {
            "address": "100 Example Road",
            "city": " bengaluru ",
            "lat": 12.98,
            "lng": 77.59,
            "diet": "jain",
            "allergens": ["Peanuts", "peanut", "milk", "tree nuts"],
            "budget": 500,
        }
        updated = client.patch("/api/profile", headers=own_headers, json=changes)
        assert updated.status_code == 200, updated.text
        assert updated.json() == {
            **changes,
            "city": "Bengaluru",
            "allergens": ["peanut", "dairy", "tree_nut"],
            "revision": 1,
        }
        assert (
            client.patch("/api/profile", headers=own_headers, json=changes).json()["revision"] == 1
        )
        other_id = client.get("/api/auth/me", headers=auth(token_two)).json()["id"]
        attempted = client.patch("/api/profile", headers=own_headers, json={"user_id": other_id})
        assert attempted.status_code == 422
        assert client.get(f"/api/profile/{other_id}", headers=own_headers).status_code == 404
        other = client.get("/api/profile", headers=auth(token_two))
        assert other.json()["revision"] == 0 and other.json()["address"] is None


@pytest.mark.parametrize(
    "data",
    [
        {"city": "Atlantis"},
        {"budget": -1},
        {"budget": 1.5},
        {"budget": True},
        {"budget": 1_000_001},
        {"allergens": ["nuts"]},
        {"allergens": None},
        {"diet": "keto"},
        {"lat": 12.0},
        {"lat": 90.1, "lng": 77.0, "city": "Pune"},
    ],
)
def test_rejects_invalid_profile_values(client: TestClient, data: dict[str, object]) -> None:
    with client:
        web = register(client)
        result = client.patch("/api/profile", headers=auth(web), json=data)
        assert result.status_code == 422
        assert client.get("/api/profile", headers=auth(web)).json()["revision"] == 0


@pytest.mark.parametrize("diet", list(Diet))
def test_exact_evaluator_contract_fresh_user_and_scope(
    client: TestClient,
    settings: Settings,
    migrated_postgres: Engine,
    diet: Diet,
) -> None:
    payload = {"diet": diet.value, "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}
    with client:
        first = client.post("/api/eval/token", json=payload)
        second = client.post("/api/eval/token", json=payload)
        assert first.status_code == second.status_code == 200, first.text
        assert set(first.json()) == set(second.json()) == {"token"}
        assert first.json() != second.json()
        assert "set-cookie" not in first.headers
        token = first.json()["token"]
        assert client.get("/api/auth/me", headers=auth(token)).status_code == 401
        assert client.get("/api/profile", headers=auth(token)).status_code == 401
        assert (
            client.patch("/api/profile", headers=auth(token), json={"budget": 1}).status_code == 401
        )
    with Session(migrated_postgres) as db:
        one = authenticate_token(db, settings, token, TokenPurpose.EVALUATOR)
        two = authenticate_token(db, settings, second.json()["token"], TokenPurpose.EVALUATOR)
        assert one.id != two.id and one.email is None and one.password_hash is None
        profile = db.get(Profile, one.id)
        assert profile is not None and profile.diet == diet and profile.allergens == ["peanut"]
        assert profile.city == "Bengaluru" and profile.budget_paise == 50_000
        assert db.scalar(select(func.count()).select_from(WebSession)) == 0
        with pytest.raises(TokenRejected):
            authenticate_token(db, settings, token, TokenPurpose.WEB)


def test_invalid_expired_wrong_issuer_and_wrong_audience(
    client: TestClient,
    settings: Settings,
    migrated_postgres: Engine,
) -> None:
    with client:
        token = register(client)
        assert client.get("/api/auth/me", headers=auth(token)).status_code == 200
        assert settings.jwt_secret is not None
        key = settings.jwt_secret.get_secret_value()
        claims = jwt.decode(token, key, algorithms=["HS256"], audience="twiggy:web")
        now = datetime.now(UTC)
        invalid = [
            "not-a-jwt",
            jwt.encode(claims, token_urlsafe(48), algorithm="HS256"),
            jwt.encode({**claims, "exp": now - timedelta(seconds=1)}, key, algorithm="HS256"),
            jwt.encode({**claims, "iss": "other"}, key, algorithm="HS256"),
            jwt.encode({**claims, "aud": "twiggy:mcp"}, key, algorithm="HS256"),
            jwt.encode({**claims, "purpose": "eval"}, key, algorithm="HS256"),
            jwt.encode({**claims, "sub": str(uuid4())}, key, algorithm="HS256"),
        ]
        for value in invalid:
            result = client.get("/api/auth/me", headers=auth(value))
            assert result.status_code == 401
            assert result.headers["www-authenticate"] == "Bearer"
        with Session(migrated_postgres) as db, pytest.raises(TokenRejected):
            authenticate_token(db, settings, token, TokenPurpose.EVALUATOR)
        assert UUID(claims["sub"])


@pytest.fixture
def fixed_rate_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    class FixedTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls(2026, 1, 1, 12, 0, 15, tzinfo=tz)

    monkeypatch.setattr("app.rate_limits.datetime", FixedTime)


@pytest.mark.usefixtures("fixed_rate_clock")
def test_eval_limit_and_invalid_requests(settings: Settings, migrated_postgres: Engine) -> None:
    configured = settings.model_copy(update={"eval_token_limit_per_ip_per_minute": 1})
    payload = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
    invalid_inputs: list[dict[str, object]] = [
        {"city": "Atlantis"},
        {"budget": -10},
        {"allergens": ["nuts"]},
        {"extra": 42},
    ]
    with TestClient(create_app(configured)) as client:
        for bad in invalid_inputs:
            assert client.post("/api/eval/token", json={**payload, **bad}).status_code == 422
        assert client.post("/api/eval/token", json=payload).status_code == 200
        denied = client.post(
            "/api/eval/token", json=payload, headers={"X-Forwarded-For": "192.0.2.9"}
        )
        assert denied.status_code == 429 and int(denied.headers["retry-after"]) >= 1
    with Session(migrated_postgres) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
    disabled = settings.model_copy(update={"eval_token_enabled": False})
    with TestClient(create_app(disabled)) as client:
        assert client.post("/api/eval/token", json=payload).status_code == 404


@pytest.mark.usefixtures("fixed_rate_clock")
def test_evaluator_global_limit_across_clients(settings: Settings) -> None:
    configured = settings.model_copy(update={"eval_token_limit_global_per_minute": 1})
    app = create_app(configured)
    payload = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
    with TestClient(app, client=("192.0.2.1", 50000)) as first:
        assert first.post("/api/eval/token", json=payload).status_code == 200
    with TestClient(app, client=("192.0.2.2", 50000)) as second:
        assert second.post("/api/eval/token", json=payload).status_code == 429


def test_password_validation_and_settings_redact_secrets(client: TestClient) -> None:
    with client:
        result = client.post(
            "/api/auth/signup",
            json={
                "email": "first@example.com",
                "password": "abc-private",
            },
        )
        assert result.status_code == 422 and "abc-private" not in result.text
    with pytest.raises(ValidationError) as error:
        Settings(jwt_secret=SecretStr("sensitive-too-short"))
    assert "sensitive-too-short" not in str(error.value)
