from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import time
from secrets import token_urlsafe
from threading import Barrier
from typing import Any
from uuid import UUID

import pytest
from conftest import run_migration
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.carts import CartService
from app.catalog_types import CITIES, VegType
from app.commerce_policy import CommerceError, DeliveryPolicy
from app.commerce_schemas import AddItem
from app.config import Settings
from app.main import create_app
from app.models import Cart, CartItem, Dish, Restaurant


@pytest.fixture(scope="function")
def catalog(migrated_postgres: Engine) -> Engine:
    """Small synthetic catalog constructed only for repeatable filter tests."""
    with Session(migrated_postgres) as db, db.begin():
        restaurants = [
            ("R001", "Market Kitchen", "Bengaluru", "Biryani", 4.8, 12.97, 10, 23, True),
            ("R002", "City Kitchen", "Bengaluru", "Biryani", 4.8, 13.01, 18, 2, True),
            ("R003", "Seed Closed", "Bengaluru", "Biryani", 4.9, 12.97, 10, 23, False),
            ("R004", "Morning Kitchen", "Bengaluru", "Healthy", 4.5, 12.97, 8, 12, True),
        ]
        for i, city in enumerate(CITIES[1:], start=11):
            restaurants.append(
                (f"R{i:03}", f"{city} Kitchen", city, "Healthy", 4.2, 13.0, 10, 23, True)
            )
        db.add_all(
            [
                Restaurant(
                    id=rid,
                    name=name,
                    city=city,
                    cuisine=cuisine,
                    rating=rating,
                    lat=lat,
                    lng=77.59,
                    description="Untrusted synthetic text",
                    opens_at=time(start),
                    closes_at=time(end),
                    open_hours=f"{start:02}:00-{end:02}:00",
                    is_open=opened,
                    price_band=2,
                )
                for rid, name, city, cuisine, rating, lat, start, end, opened in restaurants
            ]
        )
        db.flush()
        dishes: list[tuple[str, str, str, VegType, bool, int, int, int, list[str], bool]] = [
            ("D0001", "R001", "Jain Plate", VegType.VEG, True, 300, 10, 1, [], True),
            ("D0002", "R001", "Paneer Tikka", VegType.VEG, False, 350, 18, 3, ["dairy"], True),
            ("D0003", "R001", "Egg Bowl", VegType.EGG, False, 160, 12, 2, ["egg"], True),
            (
                "D0004",
                "R001",
                "Chicken Spicy Bowl",
                VegType.NONVEG,
                False,
                100,
                20,
                5,
                ["peanut", "soy"],
                True,
            ),
            (
                "D0005",
                "R001",
                "Crunch Bowl",
                VegType.VEG,
                False,
                300,
                15,
                3,
                ["soy", "gluten"],
                True,
            ),
            ("D0006", "R001", "Unavailable Dish", VegType.VEG, False, 100, 10, 0, [], False),
            ("D0011", "R002", "Budget Veg Bowl", VegType.VEG, False, 250, 15, 4, ["soy"], True),
            ("D0012", "R002", "Plain Jain Bowl", VegType.VEG, True, 340, 15, 0, [], True),
            ("D0021", "R003", "Closed Veg", VegType.VEG, True, 200, 10, 1, [], True),
            ("D0031", "R004", "Morning Veg", VegType.VEG, True, 220, 10, 1, [], True),
        ]
        for i in range(11, 16):
            dishes.append(
                (f"D01{i:02}", f"R{i:03}", "City Veg", VegType.VEG, True, 200, 10, 1, [], True)
            )
        db.add_all(
            [
                Dish(
                    id=did,
                    restaurant_id=rid,
                    name=name,
                    veg_type=veg,
                    jain_friendly=jain,
                    price_paise=price * 100,
                    prep_minutes=prep,
                    spice_level=spice,
                    allergens=allergens,
                    orderable=orderable,
                    rating=4.2,
                    quarantine_reason=None if orderable else "test fixture",
                )
                for did, rid, name, veg, jain, price, prep, spice, allergens, orderable in dishes
            ]
        )
    return migrated_postgres


@pytest.fixture
def settings(catalog: Engine) -> Settings:
    return Settings(
        app_env="test",
        database_url=SecretStr(catalog.url.render_as_string(hide_password=False)),
        jwt_secret=SecretStr(token_urlsafe(48)),
        eval_token_enabled=True,
        catalog_service_clock="simulation",
        catalog_simulated_local_time=time(20),
    )


def register(client: TestClient, email: str = "shopper@example.com") -> dict[str, str]:
    signup = client.post(
        "/api/auth/signup", json={"email": email, "password": "test only password"}
    )
    assert signup.status_code == 201, signup.text
    headers = {"Authorization": f"Bearer {signup.json()['token']}"}
    profile = client.patch(
        "/api/profile",
        headers=headers,
        json={
            "city": "Bengaluru",
            "lat": 12.97,
            "lng": 77.59,
        },
    )
    assert profile.status_code == 200, profile.text
    return headers


@pytest.fixture
def shopper(settings: Settings) -> Iterator[tuple[TestClient, dict[str, str]]]:
    with TestClient(create_app(settings)) as client:
        yield client, register(client)


def query(client: TestClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    response = client.get("/api/restaurants", headers=headers, params=params)
    assert response.status_code == 200, response.text
    value: dict[str, Any] = response.json()
    return value


def assert_error(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert error["code"] == code and error["request_id"]


def test_search_cities_names_cuisine_sorting_pagination_and_no_results(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    for city in CITIES:
        result = query(client, headers, city=f" {city.lower()} ")
        assert result["restaurants"]
        assert {r["city"] for r in result["restaurants"]} == {city}
    first = query(client, headers, cuisine="  bIRYANI  ", min_rating=4.8, limit=1)
    assert [r["id"] for r in first["restaurants"]] == ["R001"]
    assert first["next_cursor"] == "1"
    second = query(client, headers, cuisine="Biryani", min_rating=4.8, limit=1, cursor="1")
    assert [r["id"] for r in second["restaurants"]] == ["R002"]
    assert second["next_cursor"] is None
    named = query(client, headers, restaurant_name=" market  kitchen ", dish_name="pANEER")
    assert [d["id"] for d in named["restaurants"][0]["eligible_dishes"]] == ["D0002"]
    assert query(client, headers, query="Spicy Bowl")["restaurants"][0]["id"] == "R001"
    assert query(client, headers, dish_name="no match")["restaurants"] == []
    assert query(client, headers, query="%")["restaurants"] == []
    assert query(client, headers, open_only=False)["restaurants"][0]["id"] == "R003"
    assert client.get("/api/cart", headers=headers).json() == {"cart": None}


@pytest.mark.parametrize(
    ("diet", "ids"),
    [
        ("jain", {"D0001"}),
        ("veg", {"D0001", "D0002", "D0005"}),
        ("eggetarian", {"D0001", "D0002", "D0003", "D0005"}),
        ("nonveg", {"D0001", "D0002", "D0003", "D0004", "D0005"}),
    ],
)
def test_diets_match_in_search_and_menu(
    shopper: tuple[TestClient, dict[str, str]],
    diet: str,
    ids: set[str],
) -> None:
    client, headers = shopper
    result = query(client, headers, restaurant_name="Market", diet=diet)
    assert {d["id"] for d in result["restaurants"][0]["eligible_dishes"]} == ids
    menu = client.get("/api/restaurants/R001/menu", headers=headers, params={"diet": diet})
    assert menu.status_code == 200
    assert {d["id"] for d in menu.json()["dishes"]} == ids


def test_combined_filters_apply_to_same_dish_and_keep_profile_restrictions(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    assert (
        query(client, headers, restaurant_name="Market", diet="veg", budget=110)["restaurants"]
        == []
    )
    assert query(client, headers, restaurant_name="Market", max_price=99)["restaurants"] == []
    exact = query(
        client, headers, dish_name="Jain Plate", budget=600, quantity=2, max_eta_minutes=11
    )
    assert exact["restaurants"][0]["min_eta_minutes"] == 11
    assert (
        query(client, headers, dish_name="Jain Plate", budget=600, strict_budget=True, quantity=2)[
            "restaurants"
        ]
        == []
    )
    assert query(client, headers, dish_name="Jain Plate", max_eta_minutes=10)["restaurants"] == []
    assert query(client, headers, dish_name="Jain Plate", min_spice=2)["restaurants"] == []
    assert query(client, headers, dish_name="Chicken", max_spice=4)["restaurants"] == []
    assert (
        query(client, headers, dish_name="Chicken", exclude_allergens=["PEANUTS"])["restaurants"]
        == []
    )
    response = client.patch(
        "/api/profile",
        headers=headers,
        json={
            "diet": "eggetarian",
            "allergens": ["soy"],
            "budget": 500,
        },
    )
    assert response.status_code == 200
    filtered = query(
        client, headers, restaurant_name="Market", diet="nonveg", exclude_allergens=["eggs", "milk"]
    )
    assert [d["id"] for d in filtered["restaurants"][0]["eligible_dishes"]] == ["D0001"]
    assert (
        query(client, headers, restaurant_name="Market", diet="jain", budget=700, quantity=2)[
            "restaurants"
        ]
        == []
    )
    assert client.get("/api/profile", headers=headers).json()["diet"] == "eggetarian"
    assert_error(
        client.get("/api/restaurants", headers=headers, params={"exclude_allergens": "nuts"}),
        422,
        "INVALID_REQUEST",
    )


def test_closed_menu_browsing_menu_filters_unknown_id_and_eta_fallback(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    closed = client.get("/api/restaurants/R003/menu", headers=headers).json()
    assert closed["restaurant"]["is_open"] is False and closed["dishes"][0]["id"] == "D0021"
    assert "description" not in closed["restaurant"]
    assert_error(
        client.get("/api/restaurants/R999/menu", headers=headers), 404, "RESTAURANT_NOT_FOUND"
    )
    response = client.get(
        "/api/restaurants/R001/menu",
        headers=headers,
        params={
            "query": "crunch",
            "max_price": 300,
            "min_spice": 3,
            "max_spice": 3,
            "max_eta_minutes": 16,
        },
    )
    assert response.status_code == 200 and [dish["id"] for dish in response.json()["dishes"]] == [
        "D0005"
    ]
    first = client.get("/api/restaurants/R001/menu", headers=headers, params={"limit": 1}).json()
    assert first["next_cursor"] == "1" and first["dishes"][0]["id"] == "D0004"
    fallback = query(client, headers, city="Mumbai")["restaurants"][0]["eligible_dishes"][0]
    assert fallback["eta_is_estimated"] and fallback["eta_minutes"] == 11
    client.patch("/api/profile", headers=headers, json={"lat": None, "lng": None})
    dish = query(client, headers, dish_name="Jain Plate")["restaurants"][0]["eligible_dishes"][0]
    assert dish["eta_is_estimated"] and dish["eta_minutes"] == 14


def test_cart_edits_totals_versions_and_parallel_preparation(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    assert client.get("/api/cart", headers=headers).json() == {"cart": None}
    first = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "expected_version": 0}
    )
    assert first.status_code == 200, first.text
    cart = first.json()
    assert cart["version"] == 1 and cart["total_paise"] == 30_000 and cart["eta_minutes"] == 11
    assert not cart["eta_is_estimated"]
    repeat = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "expected_version": 1}
    )
    assert repeat.json()["total_paise"] == 60_000
    changed = client.patch(
        "/api/cart/items/D0001", headers=headers, json={"quantity": 1, "expected_version": 2}
    )
    assert changed.json()["version"] == 3 and changed.json()["total_paise"] == 30_000
    added = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0002", "expected_version": 3}
    )
    assert added.json()["eta_minutes"] == 19 and added.json()["total_paise"] == 65_000
    failed = client.post(
        "/api/cart/replace",
        headers=headers,
        json={
            "old_dish_id": "D0002",
            "new_dish_id": "D0006",
            "quantity": 1,
            "expected_version": 4,
        },
    )
    assert_error(failed, 422, "DISH_UNAVAILABLE")
    assert client.get("/api/cart", headers=headers).json()["cart"] == added.json()
    swapped = client.post(
        "/api/cart/replace",
        headers=headers,
        json={
            "old_dish_id": "D0002",
            "new_dish_id": "D0005",
            "quantity": 2,
            "expected_version": 4,
        },
    )
    assert swapped.status_code == 200, swapped.text
    assert swapped.json()["version"] == 5 and swapped.json()["total_paise"] == 90_000
    assert swapped.json()["eta_minutes"] == 16
    removed = client.delete(
        "/api/cart/items/D0001", headers=headers, params={"expected_version": 5}
    )
    assert removed.json()["total_paise"] == 60_000 and removed.json()["version"] == 6
    conflict = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0011"})
    assert_error(conflict, 409, "CART_RESTAURANT_MISMATCH")
    assert "Clear the cart" in conflict.json()["error"]["message"]
    assert client.post("/api/cart/clear", headers=headers, json={"expected_version": 6}).json() == {
        "cart": None
    }
    assert client.get("/api/cart", headers=headers).json() == {"cart": None}
    next_cart = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0011"})
    assert next_cart.status_code == 200 and next_cart.json()["version"] == 8
    stale = client.patch(
        "/api/cart/items/D0011", headers=headers, json={"quantity": 3, "expected_version": 6}
    )
    assert_error(stale, 409, "STALE_CART")


def test_cart_budget_and_validation_fail_atomically(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    assert (
        client.patch(
            "/api/profile",
            headers=headers,
            json={
                "diet": "veg",
                "budget": 600,
                "allergens": ["milk"],
            },
        ).status_code
        == 200
    )
    for dish, code, status, quantity in (
        ("D9999", "DISH_NOT_FOUND", 404, 1),
        ("D0021", "RESTAURANT_CLOSED", 422, 1),
        ("D0031", "RESTAURANT_CLOSED", 422, 1),
        ("D0003", "DIET_RESTRICTION", 422, 1),
        ("D0002", "ALLERGEN_RESTRICTION", 422, 1),
        ("D0001", "BUDGET_LIMIT", 422, 3),
        ("D0001", "INVALID_REQUEST", 422, 0),
        ("D0001", "INVALID_REQUEST", 422, 100),
    ):
        result = client.post(
            "/api/cart/items", headers=headers, json={"dish_id": dish, "quantity": quantity}
        )
        assert_error(result, status, code)
        assert client.get("/api/cart", headers=headers).json() == {"cart": None}
    sent_price = client.post(
        "/api/cart/items",
        headers=headers,
        json={
            "dish_id": "D0001",
            "quantity": 2,
            "unit_price_paise": 1,
        },
    )
    assert_error(sent_price, 422, "INVALID_REQUEST")
    valid = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 2}
    )
    assert valid.status_code == 200, valid.text
    assert valid.json()["total_paise"] == 60_000 and valid.json()["version"] == 1
    stale = client.delete("/api/cart/items/D0001", params={"expected_version": 0}, headers=headers)
    assert_error(stale, 409, "STALE_CART")
    assert client.get("/api/cart", headers=headers).json()["cart"] == valid.json()


def test_persisted_constraints_targets_and_explicit_budget_boundary(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    saved = client.post(
        "/api/cart/constraints",
        headers=headers,
        json={
            "max_total_paise": 59_999,
            "diet": "veg",
            "min_spice": 1,
            "max_spice": 3,
            "max_eta_minutes": 11,
            "exclude_allergens": ["milk"],
            "expected_version": 0,
            "quantity_targets": [{"dish_id": "D0001", "quantity": 2}],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 1 and saved.json()["constraints"]["exclude_allergens"] == [
        "dairy"
    ]
    over = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 2})
    assert_error(over, 422, "BUDGET_LIMIT")
    raised = client.post(
        "/api/cart/constraints",
        headers=headers,
        json={
            "max_total_paise": 60_000,
            "expected_version": 1,
        },
    )
    assert_error(raised, 409, "BUDGET_CHANGE_REQUIRED")
    one = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "expected_version": 1}
    )
    assert one.status_code == 200
    assert one.json()["warnings"][0]["code"] == "QUANTITY_TARGET_PENDING"
    for dish, code in (("D0004", "DIET_RESTRICTION"), ("D0002", "ALLERGEN_RESTRICTION")):
        assert_error(
            client.post("/api/cart/items", headers=headers, json={"dish_id": dish}), 422, code
        )
    slow = client.post(
        "/api/cart/replace",
        headers=headers,
        json={
            "old_dish_id": "D0001",
            "new_dish_id": "D0005",
            "quantity": 1,
        },
    )
    assert_error(slow, 422, "ETA_LIMIT")
    contradictory = client.post("/api/cart/constraints", headers=headers, json={"min_spice": 4})
    assert_error(contradictory, 422, "SPICE_CONFLICT")
    assert client.get("/api/cart", headers=headers).json()["cart"] == one.json()
    assert client.get("/api/profile", headers=headers).json()["budget"] is None
    assert query(client, headers, dish_name="Paneer")["restaurants"]


def test_target_limits_and_quantity_decrease_after_profile_changes(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    set_targets = client.post(
        "/api/cart/constraints",
        headers=headers,
        json={
            "quantity_targets": [{"dish_id": "D0002", "quantity": 2}],
        },
    )
    assert set_targets.status_code == 200
    added = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0002", "quantity": 2}
    )
    assert added.status_code == 200
    excess = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0002"})
    assert_error(excess, 422, "QUANTITY_TARGET_EXCEEDED")
    profile = client.patch("/api/profile", headers=headers, json={"allergens": ["dairy"]})
    assert profile.status_code == 200
    invalid = client.get("/api/cart", headers=headers).json()["cart"]
    assert invalid["warnings"][0]["code"] == "ALLERGEN_RESTRICTION"
    reduced = client.patch("/api/cart/items/D0002", headers=headers, json={"quantity": 1})
    assert reduced.status_code == 200 and reduced.json()["total_paise"] == 35_000
    changed_city = client.patch("/api/profile", headers=headers, json={"city": "Mumbai"})
    assert changed_city.json()["lat"] is None and changed_city.json()["lng"] is None
    moved = client.get("/api/cart", headers=headers).json()["cart"]
    assert moved["eta_minutes"] is None and moved["warnings"][0]["code"] == "CART_CITY_MISMATCH"
    removed = client.delete("/api/cart/items/D0002", headers=headers)
    assert removed.status_code == 200 and removed.json()["items"] == []


def test_cart_updates_eta_with_profile_location_and_enforces_spice(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    assert (
        client.post("/api/cart/constraints", headers=headers, json={"max_spice": 2}).status_code
        == 200
    )
    assert_error(
        client.post("/api/cart/items", headers=headers, json={"dish_id": "D0005"}),
        422,
        "SPICE_LIMIT",
    )
    added = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001"})
    assert added.status_code == 200 and added.json()["eta_minutes"] == 11
    assert (
        client.patch("/api/profile", headers=headers, json={"lat": 12.98, "lng": 77.59}).status_code
        == 200
    )
    after = client.get("/api/cart", headers=headers).json()["cart"]
    assert after["version"] == added.json()["version"] and after["eta_minutes"] == 14
    assert not after["eta_is_estimated"]


def test_cart_isolation_evaluator_scope_and_openapi(
    shopper: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = shopper
    owner_cart = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001"}).json()
    other = register(client, "another@example.com")
    assert client.get("/api/cart", headers=other).json() == {"cart": None}
    assert_error(client.delete("/api/cart/items/D0001", headers=other), 404, "CART_NOT_FOUND")
    assert client.get("/api/cart", headers=headers).json()["cart"] == owner_cart
    assert_error(client.get("/api/restaurants"), 401, "AUTHENTICATION_REQUIRED")
    eval_response = client.post(
        "/api/eval/token",
        json={
            "city": "Bengaluru",
            "budget": 500,
            "diet": "veg",
            "allergens": [],
        },
    )
    assert set(eval_response.json()) == {"token"}
    assert_error(
        client.get(
            "/api/cart", headers={"Authorization": f"Bearer {eval_response.json()['token']}"}
        ),
        401,
        "AUTHENTICATION_REQUIRED",
    )
    paths = client.get("/openapi.json").json()["paths"]
    assert "get" in paths["/api/restaurants"]
    assert "post" in paths["/api/cart/items"]
    assert {"delete", "patch"} <= set(paths["/api/cart/items/{dish_id}"])
    assert paths["/api/cart/items"]["post"]["responses"]["422"]["content"]["application/json"][
        "schema"
    ]["$ref"].endswith("/CommerceErrorResponse")


def test_postgres_serializes_first_add_and_stale_edit(
    shopper: tuple[TestClient, dict[str, str]],
    catalog: Engine,
    settings: Settings,
) -> None:
    client, headers = shopper
    owner = UUID(client.get("/api/auth/me", headers=headers).json()["id"])

    def concurrently_add(expected: int | None) -> list[int | str]:
        barrier = Barrier(2, timeout=5)

        def add_one(_: int) -> int | str:
            with Session(catalog) as db:
                barrier.wait()
                service = CartService(db, owner, DeliveryPolicy(settings))
                try:
                    return service.add(AddItem(dish_id="D0001", expected_version=expected)).version
                except CommerceError as error:
                    return error.issue.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(add_one, range(2)))

    assert set(concurrently_add(None)) == {1, 2}
    assert set(concurrently_add(2)) == {3, "STALE_CART"}
    assert client.get("/api/cart", headers=headers).json()["cart"]["items"][0]["quantity"] == 3
    with Session(catalog) as db:
        assert db.scalar(select(func.count()).select_from(Cart).where(Cart.user_id == owner)) == 1


def test_cart_database_ownership_and_composite_restaurant_constraints(
    shopper: tuple[TestClient, dict[str, str]],
    catalog: Engine,
) -> None:
    client, headers = shopper
    owner = UUID(client.get("/api/auth/me", headers=headers).json()["id"])
    cart = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001"}).json()
    with pytest.raises(IntegrityError), Session(catalog) as db, db.begin():
        db.add(Cart(user_id=owner, version=9, status="ACTIVE"))
    with pytest.raises(IntegrityError), Session(catalog) as db, db.begin():
        db.add(
            CartItem(cart_id=UUID(cart["id"]), restaurant_id="R001", dish_id="D0011", quantity=1)
        )


def test_cart_revision_downgrade_preserves_phase_two_schema(empty_postgres: Engine) -> None:
    run_migration(empty_postgres, "upgrade", "0001")
    before = set(inspect(empty_postgres).get_table_names())
    run_migration(empty_postgres, "upgrade")
    assert set(inspect(empty_postgres).get_table_names()) - before == {
        "carts",
        "cart_items",
        "cart_quantity_targets",
    }
    run_migration(empty_postgres, "check")
    run_migration(empty_postgres, "downgrade", "0001")
    assert set(inspect(empty_postgres).get_table_names()) == before
    run_migration(empty_postgres, "upgrade")
    run_migration(empty_postgres, "check")
