"""Persistent order scheduling, status catch-up and serialized cancellation."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.commerce_policy import CommerceError, utc_now
from app.config import Settings
from app.database import database_failure_details
from app.order_models import Order, OrderItem, OrderStatus, OrderStatusEvent
from app.order_schemas import (
    CatalogLabels,
    DeliverySnapshot,
    OrderHistory,
    OrderLineSnapshot,
    OrderResponse,
    StatusEventResponse,
)

logger = logging.getLogger(__name__)
STAGES = (
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.DELIVERED,
)


@dataclass(frozen=True)
class OrderSchedule:
    accept_at: datetime
    prepare_at: datetime
    dispatch_at: datetime
    deliver_at: datetime


def make_schedule(
    settings: Settings,
    now: datetime,
    max_prep_minutes: int,
    eta_minutes: int,
) -> OrderSchedule:
    if settings.order_simulation_mode == "accelerated":
        step = timedelta(seconds=settings.order_accelerated_step_seconds)
        return OrderSchedule(now + step, now + 2 * step, now + 3 * step, now + 4 * step)
    prepare_at = now + timedelta(seconds=settings.order_prepare_seconds)
    dispatch_at = max(now + timedelta(minutes=max_prep_minutes), prepare_at + timedelta(seconds=1))
    return OrderSchedule(
        now + timedelta(seconds=settings.order_accept_seconds),
        prepare_at,
        dispatch_at,
        dispatch_at + timedelta(minutes=eta_minutes - max_prep_minutes),
    )


def catch_up(db: Session, order: Order, now: datetime) -> int:
    """Advance a locked order, recording each transition at its scheduled time."""
    if order.status in (OrderStatus.CANCELLED, OrderStatus.DELIVERED):
        return 0
    schedule = (order.accept_at, order.prepare_at, order.dispatch_at, order.deliver_at)
    index = STAGES.index(order.status)
    initial = index
    while index < len(schedule) and schedule[index] <= now:
        effective_at = schedule[index]
        index += 1
        order.status = STAGES[index]
        db.add(
            OrderStatusEvent(
                order_id=order.id,
                sequence=index,
                status=order.status,
                effective_at=effective_at,
            )
        )
    order.next_transition_at = schedule[index] if index < len(schedule) else None
    return index - initial


def process_due_orders(engine: Engine, now: datetime, limit: int = 50) -> int:
    with Session(engine) as db, db.begin():
        due = db.scalars(
            select(Order)
            .where(Order.next_transition_at <= now)
            .order_by(Order.next_transition_at, Order.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        return sum(catch_up(db, order, now) for order in due)


async def run_simulator(engine: Engine, stop: asyncio.Event, interval: float) -> None:
    last_failure: str | None = None
    while not stop.is_set():
        try:
            await asyncio.to_thread(process_due_orders, engine, utc_now())
            last_failure = None
        except SQLAlchemyError as exc:
            details = database_failure_details(exc)
            if details != last_failure:
                logger.warning("Order simulator database operation failed: %s", details)
                last_failure = details
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            continue


def order_responses(db: Session, orders: Sequence[Order]) -> list[OrderResponse]:
    if not orders:
        return []
    ids = [order.id for order in orders]
    items: dict[UUID, list[OrderLineSnapshot]] = defaultdict(list)
    for row in db.scalars(
        select(OrderItem).where(OrderItem.order_id.in_(ids)).order_by(OrderItem.dish_id)
    ):
        items[row.order_id].append(
            OrderLineSnapshot(
                dish_id=row.dish_id,
                name=row.name,
                quantity=row.quantity,
                unit_price_paise=row.unit_price_paise,
                prep_minutes=row.prep_minutes,
                line_total_paise=row.unit_price_paise * row.quantity,
                labels=CatalogLabels.model_validate(row.catalog_labels),
            )
        )
    events: dict[UUID, list[StatusEventResponse]] = defaultdict(list)
    for event in db.scalars(
        select(OrderStatusEvent)
        .where(OrderStatusEvent.order_id.in_(ids))
        .order_by(OrderStatusEvent.sequence)
    ):
        events[event.order_id].append(
            StatusEventResponse(
                status=event.status,
                effective_at=event.effective_at,
                reason=event.reason,
            )
        )
    responses = []
    for order in orders:
        simulation: Literal["standard", "accelerated"] = (
            "accelerated" if order.simulation_mode == "accelerated" else "standard"
        )
        responses.append(
            OrderResponse(
                id=order.id,
                restaurant_id=order.restaurant_id,
                restaurant_name=order.restaurant_name,
                city=DeliverySnapshot.model_validate(order.delivery).city,
                items=items[order.id],
                total_paise=order.total_paise,
                status=order.status,
                placed_at=order.placed_at,
                estimated_delivery_at=order.estimated_delivery_at,
                eta_minutes=order.eta_minutes,
                eta_is_estimated=order.eta_is_estimated,
                simulation_mode=simulation,
                events=events[order.id],
            )
        )
    return responses


class OrderService:
    def __init__(self, db: Session, owner: UUID, clock: Callable[[], datetime] = utc_now) -> None:
        self.db = db
        self.owner = owner
        self.clock = clock

    def _locked_order(self, order_id: UUID) -> Order:
        order = self.db.scalar(
            select(Order)
            .where(Order.id == order_id, Order.user_id == self.owner)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if order is None:
            raise CommerceError(404, "ORDER_NOT_FOUND", "Order not found")
        return order

    def track(self, order_id: UUID) -> OrderResponse:
        order = self._locked_order(order_id)
        catch_up(self.db, order, self.clock())
        result = order_responses(self.db, [order])[0]
        self.db.commit()
        return result

    def history(self, limit: int, offset: int) -> OrderHistory:
        orders = self.db.scalars(
            select(Order)
            .where(Order.user_id == self.owner)
            .order_by(Order.placed_at.desc(), Order.id.desc())
            .offset(offset)
            .limit(limit + 1)
            .with_for_update()
        ).all()
        now = self.clock()
        for order in orders[:limit]:
            catch_up(self.db, order, now)
        result = OrderHistory(
            orders=order_responses(self.db, orders[:limit]),
            next_offset=offset + limit if len(orders) > limit else None,
        )
        self.db.commit()
        return result

    def cancel(self, order_id: UUID, reason: str | None = None) -> OrderResponse:
        order = self._locked_order(order_id)
        now = self.clock()
        catch_up(self.db, order, now)
        if order.status not in (OrderStatus.PLACED, OrderStatus.ACCEPTED):
            status = order.status
            self.db.commit()  # Preserve overdue transitions even when the cancellation is denied.
            raise CommerceError(
                409,
                "CANCELLATION_NOT_ALLOWED",
                "Order can no longer be cancelled",
                order_status=status,
            )
        sequence = STAGES.index(order.status) + 1
        order.status = OrderStatus.CANCELLED
        order.next_transition_at = None
        self.db.add(
            OrderStatusEvent(
                order_id=order.id,
                sequence=sequence,
                status=OrderStatus.CANCELLED,
                effective_at=now,
                reason=reason,
            )
        )
        result = order_responses(self.db, [order])[0]
        self.db.commit()
        return result
