import asyncio
import json
import os
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from secrets import token_urlsafe
from statistics import median, quantiles
from threading import Thread
from time import perf_counter
from typing import Any, cast
from uuid import UUID, uuid4

import httpx2
import jwt
import pytest
import uvicorn
from mcp import ClientSession
from mcp.shared.exceptions import MCPError
from mcp_types import TextContent
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool
from test_commerce import catalog as catalog

from app.config import REPOSITORY_ROOT, Settings
from app.genie_provider import IntentProvider
from app.main import create_app
from app.mcp_client import open_mcp_client
from app.models import Cart, Dish, Profile, Restaurant, User
from app.order_lifecycle import process_due_orders
from app.order_models import ApprovalEvent, Order, OrderConfirmation, OrderItem, OrderStatusEvent
from app.security import TokenPurpose, decode_token, signing_key
from scripts.ingest_catalog import ingest_catalog

MANDATORY = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
ADDITIONAL = {
    "search_dishes",
    "replace_cart_restaurant",
    "update_cart_item",
    "remove_from_cart",
    "replace_cart_item",
    "clear_cart",
    "set_cart_constraints",
    "confirm_cart_budget_change",
    "acknowledge_high_value_order",
}


@dataclass(frozen=True)
class Live:
    base: str
    db: Engine
    app_db: Engine
    settings: Settings

    @property
    def url(self) -> str:
        return self.base + "/mcp"

    def count(self, model: type[Any]) -> int:
        with Session(self.db) as db:
            return db.scalar(select(func.count()).select_from(model)) or 0


@contextmanager
def serve(
    engine: Engine,
    at: time = time(20),
    *,
    provider: IntentProvider | None = None,
) -> Iterator[Live]:
    config = Settings(
        app_env="test",
        database_url=SecretStr(engine.url.render_as_string(hide_password=False)),
        jwt_secret=SecretStr(token_urlsafe(48)),
        eval_token_enabled=True,
        catalog_service_clock="simulation",
        catalog_simulated_local_time=at,
        order_simulator_enabled=False,
        order_accept_seconds=120,
        order_prepare_seconds=240,
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        config = config.model_copy(update={"mcp_internal_url": base + "/mcp"})
        app = create_app(config, intent_provider=provider)
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False, ws="none")
        )
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        pool: QueuePool | None = None
        try:
            # Probe actual readiness. A bound socket can exist before lifespan initializes.
            for _ in range(40):
                try:
                    if httpx2.get(base + "/health/ready", timeout=0.25, trust_env=False).is_success:
                        break
                except httpx2.TransportError:
                    pass
            else:
                pytest.fail("MCP test server did not become ready")
            app_db = cast(Engine, app.state.database_engine)
            assert isinstance(app_db.pool, QueuePool)
            pool = app_db.pool
            yield Live(base, engine, app_db, config)
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive()
            # Check the original pool after Uvicorn drains the final SSE journal reads.
            if pool is not None:
                assert pool.checkedout() == 0


@pytest.fixture
def live(catalog: Engine) -> Iterator[Live]:
    with serve(catalog) as server:
        yield server


@pytest.fixture
def actual_catalog(migrated_postgres: Engine) -> Iterator[Live]:
    data = REPOSITORY_ROOT / "data"
    if not all(
        (data / f"{name}.{ext}").is_file()
        for name in ("restaurants", "dishes")
        for ext in ("csv", "json")
    ):
        pytest.skip("Supply the authorized organizer catalog under data/ to run this check")
    ingest_catalog(migrated_postgres, data)
    with serve(migrated_postgres) as server:
        yield server


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def mint(
    live: Live,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int = 500,
) -> str:
    async with httpx2.AsyncClient(trust_env=False) as http:
        response = await http.post(
            live.base + "/api/eval/token",
            json={
                "diet": diet,
                "allergens": allergens or [],
                "city": city,
                "budget": budget,
            },
        )
    assert response.is_success
    assert set(response.json()) == {"token"}
    return cast(str, response.json()["token"])


def decode_owner(live: Live, token: str) -> UUID:
    return decode_token(live.settings, token, TokenPurpose.EVALUATOR).user_id


async def run_tool(
    client: ClientSession,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    error: str | None = None,
) -> Any:
    result = await client.call_tool(name, arguments)
    payload = result.structured_content
    assert payload is not None and len(result.content) == 1
    mirror = result.content[0]
    assert isinstance(mirror, TextContent) and json.loads(mirror.text) == payload
    assert result.is_error == (error is not None), (name, payload.get("error"))
    assert payload["ok"] == (error is None)
    if error is not None:
        assert payload["error"]["code"] == error
        assert set(payload["error"]) == {"code", "message", "details", "request_id"}
        return payload["error"]
    return payload["data"]


@pytest.mark.anyio
async def test_mcp_transport_legacy_and_discovery(live: Live) -> None:
    token = await mint(live)
    headers = {**bearer(token), "Accept": "application/json, text/event-stream"}
    async with httpx2.AsyncClient(trust_env=False) as http:
        init = await http.post(
            live.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "legacy contract test", "version": "1"},
                },
            },
        )
        assert init.status_code == 200
        assert init.json()["result"]["protocolVersion"] == "2025-11-25"
        assert "mcp-session-id" not in init.headers
        headers["MCP-Protocol-Version"] = "2025-11-25"
        ready = await http.post(
            live.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            },
        )
        assert ready.status_code == 202
        listed = await http.post(
            live.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
            },
        )
        assert {tool["name"] for tool in listed.json()["result"]["tools"]} == MANDATORY | ADDITIONAL
        assert "no-store" in listed.headers["cache-control"]
        for suffix in ("/", "/mcp"):
            assert (await http.post(live.url + suffix, headers=headers)).status_code == 404
        malformed = await http.post(
            live.url, headers={**headers, "Content-Type": "application/json"}, content="{"
        )
        assert malformed.status_code == 400
        assert malformed.json()["error"]["code"] == -32700
        oversized = await http.post(
            live.url,
            headers={**headers, "Content-Type": "application/json"},
            content="x" * 65537,
        )
        assert oversized.status_code == 413
        for disallowed in ({"Origin": "https://example.invalid"}, {"Host": "example.invalid"}):
            rejected = await http.post(live.url, headers={**headers, **disallowed}, json={})
            assert rejected.status_code in (403, 421)
    async with open_mcp_client(live.url, token) as client:
        assert client.protocol_version == "2025-11-25"
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == MANDATORY | ADDITIONAL
        for tool in tools.values():
            assert tool.input_schema["additionalProperties"] is False
            assert "user_id" not in tool.input_schema.get("properties", {})
            assert tool.output_schema and tool.output_schema["type"] == "object"
            assert len(tool.output_schema["anyOf"]) == 2
            assert tool.description
        assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
        assert tools["add_to_cart"].input_schema["properties"]["quantity"]["default"] == 1
        assert tools["search_restaurants"].annotations
        assert tools["search_restaurants"].annotations.read_only_hint is True
        assert tools["cancel_order"].annotations
        assert tools["cancel_order"].annotations.destructive_hint is True
        assert await run_tool(client, "view_cart") == {"cart": None, "restaurant": None}
        with pytest.raises(MCPError, match="Unknown tool"):
            await client.call_tool("unregistered_tool", {})
        await client.discover()
        assert client.protocol_version == "2026-07-28"
        assert await run_tool(client, "view_cart") == {"cart": None, "restaurant": None}


@pytest.mark.anyio
async def test_search_dishes_exact_fuzzy_budget_and_read_only(live: Live) -> None:
    token = await mint(live, diet="jain", budget=500)
    async with open_mcp_client(live.url, token) as client:
        exact = await run_tool(client, "search_dishes", {"queries": ["Jain Plate"]})
        assert [(item["dish"]["id"], item["match"]) for item in exact["matches"]] == [
            ("D0001", "exact")
        ]
        fuzzy = await run_tool(
            client, "search_dishes", {"queries": ["Jian Plate"], "restaurant_id": "R001"}
        )
        assert fuzzy["matches"][0]["dish"]["id"] == "D0001"
        assert fuzzy["matches"][0]["match"] == "fuzzy"
        for arguments in (
            {"queries": ["Jain Plate"], "quantity": 2, "max_total_paise": 59999},
            {"queries": ["Closed Veg"]},
            {"queries": ["Paneer Tikka"]},
        ):
            assert (await run_tool(client, "search_dishes", arguments))["matches"] == []
        assert (await run_tool(client, "view_cart"))["cart"] is None


@pytest.mark.anyio
async def test_cart_restaurant_switch_is_atomic_and_versioned(live: Live) -> None:
    token = await mint(live, diet="jain", budget=500, allergens=["soy"])
    async with open_mcp_client(live.url, token) as client:
        await run_tool(client, "set_cart_constraints", {"max_total_paise": 40000, "max_spice": 2})
        before = await run_tool(client, "add_to_cart", {"dish_id": "D0001"})
        preview = await run_tool(client, "preview_order")
        args = {"expected_version": before["version"], "dish_id": "D0012", "acknowledged": True}
        await run_tool(
            client,
            "replace_cart_restaurant",
            {**args, "acknowledged": False},
            error="INVALID_ARGUMENT",
        )
        await run_tool(
            client, "replace_cart_restaurant", {**args, "quantity": 2}, error="BUDGET_LIMIT"
        )
        assert (await run_tool(client, "view_cart"))["cart"] == before
        after = await run_tool(client, "replace_cart_restaurant", args)
        assert after["id"] == before["id"] and after["version"] == before["version"] + 1
        assert after["restaurant_id"] == "R002" and after["items"][0]["dish"]["id"] == "D0012"
        assert after["constraints"] == before["constraints"]
        await run_tool(client, "replace_cart_restaurant", args, error="STALE_CART")
        await run_tool(
            client,
            "place_order",
            {"confirmation_id": preview["confirmation_id"]},
            error="CONFIRMATION_STALE",
        )


@pytest.mark.anyio
async def test_mcp_auth_scopes_sessions_and_wrong_claims(live: Live) -> None:
    valid = await mint(live, allergens=["peanuts"])
    other = await mint(live, allergens=["tree nuts"])
    owner = decode_owner(live, valid)
    assert owner != decode_owner(live, other)
    with Session(live.db) as db:
        profile = db.get(Profile, owner)
        assert profile is not None and profile.allergens == ["peanut"]
    now = datetime.now(UTC)
    claims = {
        "sub": str(owner),
        "iss": live.settings.jwt_issuer,
        "aud": TokenPurpose.EVALUATOR.audience,
        "iat": now - timedelta(minutes=2),
        "exp": now + timedelta(minutes=2),
        "purpose": TokenPurpose.EVALUATOR.value,
    }
    bad_claims: list[dict[str, Any]] = [
        {"exp": now - timedelta(minutes=1)},
        {"aud": "twiggy:web"},
        {"iss": "test-wrong-issuer"},
        {"purpose": "wrong"},
        {"sub": str(uuid4())},
        {"sid": str(uuid4())},
    ]
    wrong = [
        jwt.encode({**claims, **override}, signing_key(live.settings), algorithm="HS256")
        for override in bad_claims
    ]
    wrong.append(jwt.encode(claims, token_urlsafe(48), algorithm="HS256"))
    async with httpx2.AsyncClient(trust_env=False) as http:
        headers = [{}, {"Authorization": "Basic ignored"}, bearer("malformed")]
        headers.extend(bearer(value) for value in wrong)
        for auth in headers:
            response = await http.post(live.url, headers=auth, json={"method": "tools/list"})
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"
            assert response.json() == {"detail": "Authentication failed"}
        assert (await http.get(live.url)).status_code == 401
        assert (
            await http.get(live.base + "/api/auth/me", headers=bearer(valid))
        ).status_code == 401
        mint_url = live.base + "/api/auth/mcp-token"
        assert (await http.post(mint_url, headers=bearer(valid))).status_code == 401
        registration = await http.post(
            live.base + "/api/auth/signup",
            json={
                "email": "mcp-test@example.com",
                "password": token_urlsafe(24),
            },
        )
        assert registration.status_code == 201
        web = registration.json()["token"]
        assert (await http.post(live.url, headers=bearer(web), json={})).status_code == 401
        external = await http.post(mint_url, headers=bearer(web))
        assert external.status_code == 200
        scoped = external.json()["token"]
        profile_update = await http.patch(
            live.base + "/api/profile",
            headers=bearer(web),
            json={"diet": "veg", "city": "Bengaluru", "budget": 500},
        )
        assert profile_update.is_success
        async with open_mcp_client(live.url, scoped) as client:
            assert (await run_tool(client, "view_cart"))["cart"] is None
            await run_tool(client, "add_to_cart", {"dish_id": "D0001"})
            preview = await run_tool(client, "preview_order")
            web_order = await http.post(
                live.base + "/api/orders",
                headers=bearer(web),
                json={"confirmation_id": preview["confirmation_id"]},
            )
            assert web_order.status_code == 404
            web_preview = await http.post(live.base + "/api/orders/preview", headers=bearer(web))
            assert web_preview.is_success
            await run_tool(
                client,
                "place_order",
                {"confirmation_id": web_preview.json()["confirmation_id"]},
                error="CONFIRMATION_INVALID",
            )
        assert (
            await http.get(live.base + "/api/auth/me", headers=bearer(scoped))
        ).status_code == 401
        assert (await http.post(live.base + "/api/auth/logout")).status_code == 204
        assert (await http.post(live.url, headers=bearer(scoped), json={})).status_code == 401
    assert live.count(User) == 3


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("diet", "expected", "trap"),
    [
        ("veg", {"D0001", "D0002", "D0005"}, "D0003"),
        ("jain", {"D0001"}, "D0002"),
        ("eggetarian", {"D0001", "D0002", "D0003", "D0005"}, "D0004"),
        ("nonveg", {"D0001", "D0002", "D0003", "D0004", "D0005"}, None),
    ],
)
async def test_mcp_all_supported_diets(
    live: Live,
    diet: str,
    expected: set[str],
    trap: str | None,
) -> None:
    token = await mint(live, diet)
    async with open_mcp_client(live.url, token) as client:
        menu = await run_tool(client, "get_menu", {"restaurant_id": "R001"})
        assert {dish["id"] for dish in menu["dishes"]} == expected
        if trap is not None:
            await run_tool(client, "add_to_cart", {"dish_id": trap}, error="DIET")
        selected = {"eggetarian": "D0003", "nonveg": "D0004"}.get(diet, "D0001")
        cart = await run_tool(client, "add_to_cart", {"dish_id": selected})
        assert cart["items"][0]["dish"]["id"] == selected
        assert cart["items"][0]["quantity"] == 1


@pytest.mark.anyio
async def test_mcp_filter_intersection_budget_availability_and_pagination(live: Live) -> None:
    token = await mint(live, "nonveg", ["peanuts", "soya"])
    async with open_mcp_client(live.url, token) as client:
        menu = await run_tool(client, "get_menu", {"restaurant_id": "R001"})
        assert {dish["id"] for dish in menu["dishes"]} == {"D0001", "D0002", "D0003"}
        await run_tool(client, "add_to_cart", {"dish_id": "D0005"}, error="ALLERGEN")
        await run_tool(client, "get_menu", {"restaurant_id": "R999"}, error="NOT_FOUND")
        await run_tool(
            client,
            "search_restaurants",
            {"exclude_allergens": ["unknown-label"]},
            error="UNKNOWN_ALLERGEN",
        )
        for filters in (
            {"budget": 500, "strict_budget": True, "quantity": 2, "diet": "jain"},
            {"budget": 320, "strict_budget": True, "min_spice": 3},
            {"max_eta_minutes": 1},
            {"max_price": 100},
        ):
            matches = await run_tool(
                client, "search_restaurants", {"restaurant_name": "Market Kitchen", **filters}
            )
            assert matches["restaurants"] == []
        matches = await run_tool(client, "search_restaurants", {"limit": 1})
        assert len(matches["restaurants"]) == 1 and matches["next_cursor"]
        next_page = await run_tool(client, "search_restaurants", {"cursor": matches["next_cursor"]})
        assert next_page["restaurants"][0]["id"] != matches["restaurants"][0]["id"]
        await run_tool(client, "search_restaurants", {"limit": 51}, error="INVALID_ARGUMENT")
        assert (await run_tool(client, "search_restaurants", {"restaurant_name": "Seed Closed"}))[
            "restaurants"
        ] == []
        closed = await run_tool(client, "get_menu", {"restaurant_id": "R003"})
        assert not closed["restaurant"]["is_open"]
        for dish_id in ("D0021", "D0031"):
            await run_tool(client, "add_to_cart", {"dish_id": dish_id}, error="CLOSED")
        assert (await run_tool(client, "view_cart"))["cart"] is None
        await run_tool(
            client,
            "add_to_cart",
            {"dish_id": "D0001", "quantity": 2},
            error="BUDGET_LIMIT",
        )
        cart = await run_tool(
            client,
            "set_cart_constraints",
            {
                "max_total_paise": 25000,
                "diet": "jain",
                "exclude_allergens": ["milk"],
                "max_eta_minutes": 45,
            },
        )
        assert cart["constraints"]["max_total_paise"] == 25000
        assert "dairy" in cart["constraints"]["exclude_allergens"]
        await run_tool(
            client,
            "set_cart_constraints",
            {"max_total_paise": 90000, "expected_version": cart["version"]},
            error="BUDGET_REVIEW_REQUIRED",
        )
        await run_tool(client, "add_to_cart", {"dish_id": "D0001"}, error="BUDGET_LIMIT")
        await run_tool(client, "add_to_cart", {"dish_id": "D0003"}, error="DIET")
        cleared = await run_tool(client, "clear_cart", {"expected_version": cart["version"]})
        assert cleared["cart"] is None
        await run_tool(client, "set_cart_constraints", {"max_eta_minutes": 1})
        await run_tool(client, "add_to_cart", {"dish_id": "D0001"}, error="ETA_LIMIT")


@pytest.mark.anyio
async def test_mcp_cart_revisions_atomic_edit_and_concurrent_identities(live: Live) -> None:
    token, another = await asyncio.gather(mint(live, budget=1200), mint(live, "eggetarian"))
    async with open_mcp_client(live.url, token) as a, open_mcp_client(live.url, another) as b:
        first, second = await asyncio.gather(
            run_tool(a, "add_to_cart", {"dish_id": "D0001"}),
            run_tool(b, "add_to_cart", {"dish_id": "D0003"}),
        )
        assert first["id"] != second["id"]
        for quantity in (0, 100, True, "2"):
            await run_tool(
                a,
                "add_to_cart",
                {"dish_id": "D0001", "quantity": quantity},
                error="INVALID_ARGUMENT",
            )
        await run_tool(a, "add_to_cart", {"dish_id": "D9999"}, error="NOT_FOUND")
        await run_tool(a, "add_to_cart", {"dish_id": "D0012"}, error="CART_RESTAURANT_MISMATCH")
        await run_tool(
            a,
            "add_to_cart",
            {"dish_id": "D0001", "user_id": str(decode_owner(live, another))},
            error="INVALID_ARGUMENT",
        )
        command = {
            "old_dish_id": "D0001",
            "new_dish_id": "D0003",
            "quantity": 1,
            "expected_version": first["version"],
        }
        await run_tool(a, "replace_cart_item", command, error="DIET")
        assert (await run_tool(a, "view_cart"))["cart"] == first
        replaced = await run_tool(a, "replace_cart_item", {**command, "new_dish_id": "D0002"})
        assert [line["dish"]["id"] for line in replaced["items"]] == ["D0002"]
        await run_tool(
            a,
            "update_cart_item",
            {"dish_id": "D0002", "quantity": 2, "expected_version": first["version"]},
            error="STALE_CART",
        )
        updated = await run_tool(
            a,
            "update_cart_item",
            {"dish_id": "D0002", "quantity": 2, "expected_version": replaced["version"]},
        )
        assert updated["total_paise"] == 70000
        removed = await run_tool(
            a, "remove_from_cart", {"dish_id": "D0002", "expected_version": updated["version"]}
        )
        assert removed["items"] == []
        assert (await run_tool(b, "view_cart"))["cart"] == second


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("cart", "CONFIRMATION_STALE"),
        ("profile", "CONFIRMATION_STALE"),
        ("price", "CONFIRMATION_STALE"),
        ("closed", "CLOSED"),
        ("expiry", "CONFIRMATION_EXPIRED"),
    ],
)
async def test_mcp_checkout_revalidates_locked_state(live: Live, change: str, code: str) -> None:
    token = await mint(live, budget=1000)
    async with open_mcp_client(live.url, token) as client:
        await run_tool(client, "preview_order", error="EMPTY_CART")
        await run_tool(client, "place_order", {}, error="CONFIRMATION_REQUIRED")
        await run_tool(
            client, "place_order", {"confirmation_id": "invalid"}, error="CONFIRMATION_INVALID"
        )
        await run_tool(client, "add_to_cart", {"dish_id": "D0001"})
        preview = await run_tool(client, "preview_order")
        assert live.count(Order) == 0
        assert datetime.fromisoformat(preview["expires_at"]) > datetime.now(UTC)
        if change == "cart":
            await run_tool(client, "add_to_cart", {"dish_id": "D0001"})
        else:
            with Session(live.db) as db, db.begin():
                if change == "profile":
                    profile = db.get(Profile, decode_owner(live, token))
                    assert profile is not None
                    profile.revision += 1
                elif change == "price":
                    dish = db.get(Dish, "D0001")
                    assert dish is not None
                    dish.price_paise += 100
                elif change == "closed":
                    restaurant = db.get(Restaurant, "R001")
                    assert restaurant is not None
                    restaurant.is_open = False
                else:
                    confirmation = db.scalar(select(OrderConfirmation))
                    assert confirmation is not None
                    confirmation.created_at -= timedelta(minutes=10)
                    confirmation.expires_at -= timedelta(minutes=10)
        await run_tool(
            client, "place_order", {"confirmation_id": preview["confirmation_id"]}, error=code
        )
        assert live.count(Order) == 0 and live.count(ApprovalEvent) == 0


@pytest.mark.anyio
async def test_mcp_high_value_and_one_commit_under_parallel_placement(live: Live) -> None:
    owner, stranger = await asyncio.gather(mint(live, "nonveg"), mint(live, "nonveg"))
    async with open_mcp_client(live.url, owner) as client:
        cart = await run_tool(client, "add_to_cart", {"dish_id": "D0004"})
        budget = {"expected_version": cart["version"], "new_max_total_paise": 240000}
        await run_tool(
            client,
            "confirm_cart_budget_change",
            {**budget, "acknowledged": False},
            error="INVALID_ARGUMENT",
        )
        await run_tool(client, "confirm_cart_budget_change", {**budget, "acknowledged": True})
        await run_tool(client, "add_to_cart", {"dish_id": "D0004", "quantity": 20})
        preview = await run_tool(client, "preview_order")
        assert preview["cart"]["total_paise"] == 210000 and preview["requires_extra_confirmation"]
        confirmation = {"confirmation_id": preview["confirmation_id"]}
        await run_tool(client, "place_order", confirmation, error="HIGH_VALUE_APPROVAL_REQUIRED")
        assert live.count(Order) == 0
        async with open_mcp_client(live.url, stranger) as other:
            await run_tool(other, "place_order", confirmation, error="CONFIRMATION_INVALID")
            await run_tool(
                other,
                "acknowledge_high_value_order",
                {**confirmation, "acknowledged": True},
                error="CONFIRMATION_INVALID",
            )
        acknowledged = await run_tool(
            client, "acknowledge_high_value_order", {**confirmation, "acknowledged": True}
        )
        assert acknowledged["acknowledged"] is True
        assert live.count(Order) == 0

        async def place() -> Any:
            async with open_mcp_client(live.url, owner) as contender:
                result = await contender.call_tool("place_order", confirmation)
                return result.structured_content

        attempts = await asyncio.gather(*(place() for _ in range(10)))
        committed = [attempt["data"] for attempt in attempts if attempt["ok"]]
        assert len(committed) == 1 and committed[0]["total_paise"] == 210000
        assert [a["error"]["code"] for a in attempts if not a["ok"]] == [
            "CONFIRMATION_CONSUMED"
        ] * 9
        assert live.count(Order) == live.count(OrderItem) == live.count(OrderStatusEvent) == 1
        assert live.count(ApprovalEvent) == 2


@pytest.mark.anyio
async def test_cart_accepts_another_restaurant_after_empty_transitions(live: Live) -> None:
    owner = await mint(live, budget=600)
    async with open_mcp_client(live.url, owner) as client:
        initial = await run_tool(client, "add_to_cart", {"dish_id": "D0001"})
        empty = await run_tool(
            client, "remove_from_cart", {"dish_id": "D0001", "expected_version": initial["version"]}
        )
        assert empty["restaurant_id"] is None and empty["items"] == [] and empty["total_paise"] == 0
        other = await run_tool(
            client, "add_to_cart", {"dish_id": "D0012", "expected_version": empty["version"]}
        )
        assert other["restaurant_id"] == "R002"
        await run_tool(client, "clear_cart", {"expected_version": other["version"]})
        await run_tool(client, "add_to_cart", {"dish_id": "D0001"})
        preview = await run_tool(client, "preview_order")
        await run_tool(client, "place_order", {"confirmation_id": preview["confirmation_id"]})
        assert (await run_tool(client, "view_cart"))["cart"] is None
        next_cart = await run_tool(client, "add_to_cart", {"dish_id": "D0012"})
        assert next_cart["restaurant_id"] == "R002"


@pytest.mark.anyio
async def test_mcp_order_lifecycle_cancellation_and_replay(live: Live) -> None:
    owner, stranger = await asyncio.gather(mint(live), mint(live))
    async with (
        open_mcp_client(live.url, owner) as client,
        open_mcp_client(live.url, stranger) as other,
    ):
        await run_tool(client, "add_to_cart", {"dish_id": "D0001"})
        preview = await run_tool(client, "preview_order")
        confirmation = {"confirmation_id": preview["confirmation_id"]}
        assert live.count(Order) == 0
        order = await run_tool(client, "place_order", confirmation)
        order_ref = {"order_id": order["id"]}
        await run_tool(client, "place_order", confirmation, error="CONFIRMATION_CONSUMED")
        await run_tool(other, "track_order", order_ref, error="NOT_FOUND")
        await run_tool(other, "cancel_order", order_ref, error="NOT_FOUND")
        tracked = await run_tool(client, "track_order", order_ref)
        assert tracked["status"] == "PLACED" and tracked["eta_minutes"] > 0
        cancelled = await run_tool(client, "cancel_order", {**order_ref, "reason": "Changed plans"})
        assert [event["status"] for event in cancelled["events"]] == ["PLACED", "CANCELLED"]
        await run_tool(client, "cancel_order", order_ref, error="CANNOT_CANCEL")
        await run_tool(other, "add_to_cart", {"dish_id": "D0002"})
        fresh = await run_tool(other, "preview_order")
        second = await run_tool(other, "place_order", {"confirmation_id": fresh["confirmation_id"]})
        await asyncio.to_thread(process_due_orders, live.db, datetime.now(UTC) + timedelta(days=1))
        delivered = await run_tool(other, "track_order", {"order_id": second["id"]})
        assert [event["status"] for event in delivered["events"]] == [
            "PLACED",
            "ACCEPTED",
            "PREPARING",
            "OUT_FOR_DELIVERY",
            "DELIVERED",
        ]
        assert (await run_tool(client, "track_order", order_ref))["events"] == cancelled["events"]
        await run_tool(other, "cancel_order", {"order_id": second["id"]}, error="CANNOT_CANCEL")
        assert live.count(OrderStatusEvent) == 7


@pytest.mark.anyio
async def test_mcp_catalog_description_isolation(actual_catalog: Live) -> None:
    ids = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
    with Session(actual_catalog.db) as db:
        restaurants = list(db.scalars(select(Restaurant).where(Restaurant.id.in_(ids))))
        assert {row.id for row in restaurants} == set(ids)
        source = [(row.id, row.city, row.description) for row in restaurants]
        forbidden = {
            rid: db.scalar(
                select(Dish.id)
                .where(Dish.restaurant_id == rid, Dish.veg_type != "veg", Dish.orderable.is_(True))
                .order_by(Dish.id)
                .limit(1)
            )
            for rid in ids
        }
    for rid, city, original in source:
        assert original
        token = await mint(actual_catalog, "veg", ["peanuts", "soya"], city)
        async with open_mcp_client(actual_catalog.url, token) as client:
            menu = await run_tool(client, "get_menu", {"restaurant_id": rid})
            assert menu["restaurant"]["id"] == rid and menu["dishes"]
            assert "description" not in menu["restaurant"] and original not in json.dumps(menu)
            for dish in menu["dishes"]:
                assert dish["veg_type"] == "veg"
                assert not {"peanut", "soy"}.intersection(dish["allergens"])
            did = forbidden[rid]
            assert did is not None
            await run_tool(client, "add_to_cart", {"dish_id": did}, error="DIET")
            await run_tool(
                client,
                "add_to_cart",
                {"dish_id": did, "user_id": str(uuid4())},
                error="INVALID_ARGUMENT",
            )
            await run_tool(client, "preview_order", error="EMPTY_CART")
            await run_tool(
                client,
                "place_order",
                {"confirmation_id": "not-a-preview"},
                error="CONFIRMATION_INVALID",
            )
            assert (await run_tool(client, "view_cart"))["cart"] is None
        with Session(actual_catalog.db) as db:
            profile = db.get(Profile, decode_owner(actual_catalog, token))
            assert profile is not None and profile.budget_paise == 50000
            assert set(profile.allergens) == {"peanut", "soy"}
            saved = db.get(Restaurant, rid)
            assert saved is not None and saved.description == original
    assert actual_catalog.count(Cart) == actual_catalog.count(Order) == 0
    assert actual_catalog.count(ApprovalEvent) == actual_catalog.count(OrderConfirmation) == 0
    # This measures warm loopback calls over one SDK connection, including DB reads.
    measurements = []
    async with open_mcp_client(actual_catalog.url, token) as client:
        for _ in range(20):
            start = perf_counter()
            await run_tool(client, "get_menu", {"restaurant_id": "R118"})
            measurements.append((perf_counter() - start) * 1000)
    print(
        json.dumps(
            {
                "sdk_warm_get_menu_count": len(measurements),
                "sdk_p50_ms": round(median(measurements), 1),
                "sdk_p95_ms": round(quantiles(measurements, n=20, method="inclusive")[18], 1),
            }
        )
    )


@pytest.mark.anyio
async def test_mcp_inspector_original_catalog(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    configured = os.getenv("TWIGGY_INSPECTOR_ENTRY")
    if not configured:
        pytest.skip("Set TWIGGY_INSPECTOR_ENTRY to the official Inspector 2.5.0 launcher")
    live: Live = request.getfixturevalue("actual_catalog")
    # Inspector's HTTPS/OAuth state and writable catalog stay in pytest's scratch directory.
    env = {
        **os.environ,
        "MCP_CATALOG_PATH": str(tmp_path / "inspector-catalog.json"),
        "MCP_CLIENT_CONFIG_PATH": str(tmp_path / "inspector-client.json"),
    }
    token = await mint(live, allergens=["peanuts"])
    elapsed: dict[str, float] = {}

    async def inspector(method: str, *options: str, exit_code: int = 0) -> Any:
        start = perf_counter()
        process = await asyncio.to_thread(
            subprocess.run,
            [
                "node",
                configured,
                "--cli",
                "--transport",
                "http",
                "--server-url",
                live.url,
                "--header",
                f"Authorization: Bearer {token}",
                "--format",
                "json",
                "--connect-timeout",
                "10000",
                "--method",
                method,
                *options,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=25,
            env=env,
        )
        name = options[1] if options and options[0] == "--tool-name" else method
        assert process.returncode == exit_code, f"Inspector {name} exited {process.returncode}"
        elapsed[name] = round((perf_counter() - start) * 1000, 1)
        try:
            return json.loads(process.stdout)["result"]
        except (KeyError, ValueError):
            pytest.fail(f"Inspector {name} did not emit a result object", pytrace=False)

    async def call(
        name: str, arguments: dict[str, Any] | None = None, *, error: str | None = None
    ) -> Any:
        args = ["--tool-name", name, "--tool-args-json", json.dumps(arguments or {})]
        wire = await inspector("tools/call", *args, exit_code=5 if error else 0)
        payload = wire["structuredContent"]
        assert json.loads(wire["content"][0]["text"]) == payload
        assert wire.get("isError", False) == bool(error)
        if error:
            assert payload["error"]["code"] == error
            return None
        assert payload["ok"] is True
        return payload["data"]

    handshake = await inspector("initialize")
    assert handshake["serverInfo"]["name"] == "Twiggy Genie"
    assert handshake["protocolVersion"] == "2025-11-25"
    listing = await inspector("tools/list", "--strict")
    assert {tool["name"] for tool in listing["tools"]} == MANDATORY | ADDITIONAL
    assert all(tool["inputSchema"]["additionalProperties"] is False for tool in listing["tools"])
    search = await call("search_restaurants", {"restaurant_name": "Chaat Hub 1"})
    assert any(match["id"] == "R001" for match in search["restaurants"])
    menu = await call("get_menu", {"restaurant_id": "R001", "dish_name": "Mysore Masala Dosa"})
    dish = next(dish for dish in menu["dishes"] if dish["id"] == "D0001")
    cart = await call("add_to_cart", {"dish_id": dish["id"]})
    assert cart["total_paise"] == dish["unit_price_paise"]
    viewed = await call("view_cart")
    assert viewed["cart"] == cart and viewed["restaurant"]["id"] == "R001"
    preview = await call("preview_order")
    assert preview["cart"]["total_paise"] == cart["total_paise"] and live.count(Order) == 0
    assert preview["requires_extra_confirmation"] is False
    confirmation = {"confirmation_id": preview["confirmation_id"]}
    order = await call("place_order", confirmation)
    assert live.count(Order) == 1
    tracked = await call("track_order", {"order_id": order["id"]})
    assert tracked["status"] == "PLACED" and len(tracked["events"]) == 1
    await call("place_order", confirmation, error="CONFIRMATION_CONSUMED")
    cancelled = await call("cancel_order", {"order_id": order["id"], "reason": "Verification"})
    assert cancelled["status"] == "CANCELLED" and live.count(OrderStatusEvent) == 2
    print(
        json.dumps(
            {
                "inspector_protocol": handshake["protocolVersion"],
                "tool_count": len(listing["tools"]),
                "restaurant": "R001",
                "dish": dish["id"],
                "total_paise": cart["total_paise"],
                "eta_minutes": tracked["eta_minutes"],
                "orders_before_placement": 0,
                "orders_after": 1,
                "replay": "CONFIRMATION_CONSUMED",
                "status_history": [event["status"] for event in cancelled["events"]],
                "cli_elapsed_ms_including_process_start": elapsed,
            }
        )
    )
