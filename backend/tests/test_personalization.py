"""Owner-scoped preference memory and contextual ranking over real MCP."""

import json
import os
from datetime import time, timedelta
from typing import Any
from uuid import UUID

import httpx2
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from test_commerce import catalog as catalog
from test_genie import chat, event, no_error, proposal
from test_genie import original_db as original_db
from test_mcp import serve

from app.genie_provider import ScriptedProvider
from app.genie_schemas import IntentKind
from app.genie_search import displayed_add, meal_context
from app.models import Dish
from app.order_lifecycle import process_due_orders
from app.order_models import Order


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def tool(events: list[dict[str, Any]], name: str) -> bool:
    return any(item["type"] == "tool_started" and item["operation"] == name for item in events)


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        (0, "late night"),
        (6, "breakfast"),
        (11, "lunch"),
        (16, "snack"),
        (19, "dinner"),
        (23, "late night"),
    ],
)
def test_meal_windows(hour: int, expected: str) -> None:
    assert meal_context("Suggest food right now", time(hour)) == expected
    assert meal_context("Suggest food", time(hour)) is None


def test_hinglish_ordinal_requires_an_explicit_add() -> None:
    assert displayed_add("Pehle wale ke do add karo.") == (1, 2)
    assert displayed_add("Doosre wale ka naam batao.") is None


@pytest.mark.anyio
async def test_delivered_memory_controls_and_isolation(catalog: Engine) -> None:
    endpoint = "/api/profile/personalization"
    provider = ScriptedProvider(
        {
            "Add Jain Plate": proposal(IntentKind.ADD, dish="Jain Plate"),
            "Add Paneer Tikka": proposal(IntentKind.ADD, dish="Paneer Tikka"),
            "Order this": proposal(IntentKind.CHECKOUT),
            "Show food suggestions": proposal(IntentKind.DISCOVER),
            "Find Jain Plate": proposal(IntentKind.DISCOVER, dish="Jain Plate"),
        }
    )
    with serve(catalog, provider=provider) as live:
        async with (
            httpx2.AsyncClient(base_url=live.base, trust_env=False, timeout=50) as one,
            httpx2.AsyncClient(base_url=live.base, trust_env=False, timeout=50) as two,
        ):
            owner = await chat(one)
            peer = await chat(two)
            assert (await one.get(endpoint)).json()["completed_orders"] == 0
            assert (
                await two.patch(endpoint, json={"enabled": False, "user_id": "anything"})
            ).status_code == 422
            no_error(await owner.send("Add Paneer Tikka"))
            preview = event(await owner.send("Order this"), "preview_ready")["action"]
            result, _ = await owner.approve(preview)
            placed = event(result, "order_updated")["order"]
            assert (await one.get(endpoint)).json()["completed_orders"] == 0
            with Session(catalog) as db:
                order = db.get(Order, UUID(placed["id"]))
                assert order is not None
                delivered_at = order.deliver_at + timedelta(seconds=1)
            assert process_due_orders(catalog, delivered_at) > 0
            no_error(await owner.send("Add Jain Plate"))
            preview = event(await owner.send("Order this"), "preview_ready")["action"]
            result, _ = await owner.approve(preview)
            cancelled = event(result, "order_updated")["order"]
            assert (await one.post(f"/api/orders/{cancelled['id']}/cancel")).status_code == 200
            summary = (await one.get(endpoint)).json()
            assert summary["completed_orders"] == 1
            assert [dish["name"] for dish in summary["dishes"]] == ["Paneer Tikka"]
            assert summary["cuisines"] and summary["restaurants"] and summary["typical_spend_paise"]
            assert summary["spice_level"] is not None
            assert (await two.get(endpoint)).json()["completed_orders"] == 0
            suggestions = await owner.send("Show food suggestions")
            peer_suggestions = await peer.send("Show food suggestions")
            assert tool(suggestions, "Find compatible dishes")
            assert (
                event(suggestions, "recommendations")["items"][0]["dish"]["name"] == "Paneer Tikka"
            )
            assert (
                event(peer_suggestions, "recommendations")["items"][0]["dish"]["name"]
                != "Paneer Tikka"
            )
            explicit = await owner.send("Find Jain Plate")
            assert event(explicit, "recommendations")["items"][0]["dish"]["name"] == "Jain Plate"
            disabled = (await one.patch(endpoint, json={"enabled": False})).json()
            assert not disabled["enabled"] and not disabled["dishes"]
            off = await owner.send("Show food suggestions")
            assert event(off, "recommendations") == event(peer_suggestions, "recommendations")
            assert (await one.patch(endpoint, json={"enabled": True})).json()[
                "completed_orders"
            ] == 1
            assert (await one.post(endpoint + "/reset")).json()["completed_orders"] == 0
            assert (await one.get(endpoint)).json()["completed_orders"] == 0
            assert len((await one.get("/api/orders")).json()["orders"]) == 2


@pytest.mark.anyio
async def test_time_ranks_open_meal_suggestions_without_overriding_named_dish(
    catalog: Engine,
) -> None:
    with Session(catalog) as db, db.begin():
        dish = db.scalar(select(Dish).where(Dish.name == "Morning Veg"))
        assert dish is not None
        dish.name = "Plain Breakfast Idli"
    provider = ScriptedProvider(
        {
            "Suggest something I can eat right now": proposal(IntentKind.DISCOVER),
            "Find Paneer Tikka right now": proposal(IntentKind.DISCOVER, dish="Paneer Tikka"),
        }
    )
    for at, expected in [(time(10), "breakfast-style"), (time(20), None)]:
        with serve(catalog, at=at, provider=provider) as live:
            async with httpx2.AsyncClient(base_url=live.base, trust_env=False, timeout=50) as http:
                user = await chat(http)
                suggested = await user.send("Suggest something I can eat right now")
                first = event(suggested, "recommendations")["items"][0]
                if expected:
                    assert first["dish"]["name"] == "Plain Breakfast Idli"
                    assert expected in first["reason"]
                else:
                    assert "breakfast-style" not in (first["reason"] or "")
                assert all(
                    row["dish"]["restaurant_id"] != "R003"
                    for row in event(suggested, "recommendations")["items"]
                )
                exact = await user.send("Find Paneer Tikka right now")
                assert event(exact, "recommendations")["items"][0]["dish"]["name"] == "Paneer Tikka"


@pytest.mark.anyio
async def test_phase9_live_hinglish_ordering(request: pytest.FixtureRequest) -> None:
    if os.getenv("TWIGGY_RUN_PHASE9_HINGLISH") != "1":
        pytest.skip("Set TWIGGY_RUN_PHASE9_HINGLISH=1 to verify the live Hinglish conversation")
    original: Engine = request.getfixturevalue("original_db")
    with serve(original) as live:
        async with httpx2.AsyncClient(base_url=live.base, trust_env=False, timeout=50) as http:
            user = await chat(http, budget=700, allergens=["peanut"])

            async def measured(prompt: str, ref: str | None = None) -> list[dict[str, Any]]:
                events = await user.send(prompt, reference=ref)
                print(
                    json.dumps(
                        {
                            "request": prompt,
                            "reply": event(events, "message_delta")["text"],
                            "tools": [
                                item["operation"]
                                for item in events
                                if item["type"] == "tool_started"
                            ],
                            "metrics": event(events, "turn_finished")["metrics"],
                        },
                        ensure_ascii=True,
                    )
                )
                no_error(events)
                return events

            desserts = await measured("Kuch meetha suggest karo.")
            assert event(desserts, "recommendations")["items"]
            spicy = await measured("₹300 ke andar kuch tikha batao.")
            choices = event(spicy, "recommendations")["items"]
            assert choices and all(
                row["dish"]["spice_level"] >= 3
                and row["dish"]["unit_price_paise"] <= 30000
                and "peanut" not in row["dish"]["allergens"]
                for row in choices
            )
            quicker = await measured("Thoda aur jaldi deliver hone wala.")
            assert tool(quicker, "Find compatible dishes")
            assert live.count(Order) == 0
            serving = await measured("Do logon ke liye ₹300 ke andar kuch tikha veg suggest karo.")
            first = event(serving, "recommendations")["items"][0]["dish"]
            assert first["unit_price_paise"] * 2 <= 30000
            added = await measured("Pehle wale ke do add karo.")
            cart = event(added, "cart_updated")["cart"]
            assert cart["items"][0]["dish"]["id"] == first["id"]
            assert cart["items"][0]["quantity"] == 2 and cart["total_paise"] <= 30000
            await measured("Cart dikhao.")
            await measured("Order ka total kitna hai?")
            assert live.count(Order) == 0
            preview = event(await measured("Mera cart checkout karo."), "preview_ready")["action"]
            assert preview["total_paise"] == cart["total_paise"] and live.count(Order) == 0
            committed = await measured("Haan, order confirm karo.", preview["reference"])
            order = event(committed, "order_updated")["order"]
            assert order["total_paise"] == cart["total_paise"] and live.count(Order) == 1
            tracked = await measured("Mera order kaha tak aaya?")
            assert tool(tracked, "Track order")
            assert event(tracked, "order_updated")["order"]["id"] == order["id"]


@pytest.mark.anyio
async def test_phase9_live_breakfast_context(request: pytest.FixtureRequest) -> None:
    if os.getenv("TWIGGY_RUN_PHASE9_HINGLISH") != "1":
        pytest.skip("Set TWIGGY_RUN_PHASE9_HINGLISH=1 for live Phase 9 Gemini checks")
    original: Engine = request.getfixturevalue("original_db")
    with serve(original, at=time(10)) as live:
        async with httpx2.AsyncClient(base_url=live.base, trust_env=False, timeout=50) as http:
            user = await chat(http, budget=500, allergens=["peanut"])
            events = await user.send("Suggest something available right now.")
            no_error(events)
            choices = event(events, "recommendations")["items"]
            assert choices
            assert tool(events, "Find compatible dishes")
            assert "breakfast-style" in (choices[0]["reason"] or "")
            assert all("peanut" not in item["dish"]["allergens"] for item in choices)
            print(
                json.dumps(
                    {
                        "scenario": "10:00 IST breakfast context",
                        "first_catalog_dish": choices[0]["dish"]["id"],
                        "reason": choices[0]["reason"],
                        "metrics": event(events, "turn_finished")["metrics"],
                    },
                    ensure_ascii=True,
                )
            )
