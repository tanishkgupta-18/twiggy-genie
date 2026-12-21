from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session
from test_checkout import ManualClock, add, approve, place, preview
from test_checkout import clock as clock
from test_checkout import settings as settings
from test_checkout import shopper as shopper
from test_commerce import assert_error
from test_commerce import catalog as catalog

from app.config import Settings
from app.order_lifecycle import make_schedule, process_due_orders
from app.order_models import Order, OrderStatusEvent


def new_order(shopper: tuple[TestClient, dict[str, str]]) -> dict[str, Any]:
    client, headers = shopper
    add(client, headers)
    result = preview(client, headers)
    approve(client, headers, result["preview_ref"])
    return place(client, headers, result["confirmation_id"])


def test_accelerated_timeline_advances_each_state_without_changing_eta(
    shopper: tuple[TestClient, dict[str, str]],
    clock: ManualClock,
    settings: Settings,
) -> None:
    settings.order_simulation_mode = "accelerated"
    order = new_order(shopper)
    client, headers = shopper
    placed_at = clock.value
    expected = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    for step, status in enumerate(expected):
        clock.value = placed_at + timedelta(seconds=step * settings.order_accelerated_step_seconds)
        result = client.get(f"/api/orders/{order['id']}", headers=headers).json()
        assert (
            result["status"] == status
            and [event["status"] for event in result["events"]] == expected[: step + 1]
        )
        assert datetime.fromisoformat(result["events"][-1]["effective_at"]) == clock.value
        assert result["eta_minutes"] == order["eta_minutes"] == 11
        assert datetime.fromisoformat(result["estimated_delivery_at"]) == placed_at + timedelta(
            minutes=11
        )
        assert result["simulation_mode"] == "accelerated"
    standard = make_schedule(
        settings.model_copy(update={"order_simulation_mode": "standard"}), placed_at, 10, 11
    )
    assert standard.deliver_at == placed_at + timedelta(minutes=11)
    assert clock.value == placed_at + timedelta(seconds=20)


def test_restart_catches_up_using_persisted_schedule(
    shopper: tuple[TestClient, dict[str, str]],
    clock: ManualClock,
    catalog: Engine,
) -> None:
    order = new_order(shopper)
    original = clock.value
    clock.value += timedelta(hours=2)
    restarted_engine = create_engine(catalog.url)
    try:
        assert process_due_orders(restarted_engine, clock()) == 4
        assert process_due_orders(restarted_engine, clock()) == 0
    finally:
        restarted_engine.dispose()
    client, headers = shopper
    tracked = client.get(f"/api/orders/{order['id']}", headers=headers).json()
    assert tracked["status"] == "DELIVERED" and tracked["simulation_mode"] == "standard"
    offsets = [0, 15, 30, 600, 660]
    assert [datetime.fromisoformat(event["effective_at"]) for event in tracked["events"]] == [
        original + timedelta(seconds=offset) for offset in offsets
    ]


@pytest.mark.parametrize(("seconds", "predecessor"), [(0, "PLACED"), (15, "ACCEPTED")])
def test_cancellation_in_allowed_states_is_terminal(
    shopper: tuple[TestClient, dict[str, str]],
    clock: ManualClock,
    catalog: Engine,
    seconds: int,
    predecessor: str,
) -> None:
    order = new_order(shopper)
    client, headers = shopper
    clock.value += timedelta(seconds=seconds)
    result = client.post(
        f"/api/orders/{order['id']}/cancel", headers=headers, json={"reason": "Changed plans"}
    )
    assert result.status_code == 200, result.text
    events = result.json()["events"]
    assert events[-2]["status"] == predecessor and events[-1]["status"] == "CANCELLED"
    assert events[-1]["reason"] == "Changed plans"
    clock.value += timedelta(hours=3)
    assert process_due_orders(catalog, clock()) == 0
    assert client.get(f"/api/orders/{order['id']}", headers=headers).json()["events"] == events
    assert_error(
        client.post(f"/api/orders/{order['id']}/cancel", headers=headers),
        409,
        "CANCELLATION_NOT_ALLOWED",
    )


@pytest.mark.parametrize(
    ("seconds", "state"), [(30, "PREPARING"), (600, "OUT_FOR_DELIVERY"), (660, "DELIVERED")]
)
def test_cancellation_catches_up_then_rejects_prohibited_states(
    shopper: tuple[TestClient, dict[str, str]],
    clock: ManualClock,
    catalog: Engine,
    seconds: int,
    state: str,
) -> None:
    order = new_order(shopper)
    client, headers = shopper
    clock.value += timedelta(seconds=seconds)
    result = client.post(f"/api/orders/{order['id']}/cancel", headers=headers)
    assert_error(result, 409, "CANCELLATION_NOT_ALLOWED")
    assert result.json()["error"]["details"]["order_status"] == state
    with Session(catalog) as db:
        stored = db.get(Order, UUID(order["id"]))
        assert stored is not None and stored.status == state


def test_concurrent_cancellation_and_worker_respect_persisted_deadline(
    shopper: tuple[TestClient, dict[str, str]],
    clock: ManualClock,
    catalog: Engine,
) -> None:
    order = new_order(shopper)
    client, headers = shopper
    clock.value += timedelta(seconds=30)
    barrier = Barrier(2, timeout=10)

    def worker() -> int:
        barrier.wait()
        return process_due_orders(catalog, clock())

    def cancel() -> int:
        barrier.wait()
        result = client.post(f"/api/orders/{order['id']}/cancel", headers=headers)
        assert_error(result, 409, "CANCELLATION_NOT_ALLOWED")
        return result.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        processed = executor.submit(worker)
        attempt = executor.submit(cancel)
        assert attempt.result(timeout=10) == 409
        assert processed.result(timeout=10) in (0, 2)
    with Session(catalog) as db:
        events = db.scalars(
            select(OrderStatusEvent)
            .where(OrderStatusEvent.order_id == UUID(order["id"]))
            .order_by(OrderStatusEvent.sequence),
        ).all()
        assert [event.status for event in events] == ["PLACED", "ACCEPTED", "PREPARING"]


def test_two_simulator_workers_do_not_append_duplicate_events(
    shopper: tuple[TestClient, dict[str, str]],
    clock: ManualClock,
    catalog: Engine,
) -> None:
    order = new_order(shopper)
    clock.value += timedelta(hours=1)
    barrier = Barrier(2, timeout=10)

    def worker(_: int) -> int:
        barrier.wait()
        return process_due_orders(catalog, clock())

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(worker, range(2))) == [0, 4]
    with Session(catalog) as db:
        events = db.scalars(
            select(OrderStatusEvent)
            .where(OrderStatusEvent.order_id == UUID(order["id"]))
            .order_by(OrderStatusEvent.sequence),
        ).all()
        assert [event.sequence for event in events] == [0, 1, 2, 3, 4]
