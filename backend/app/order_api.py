"""First-party REST adapters for budget approval, checkout, and order history."""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.accounts import AppSettings, CurrentUser, Db
from app.checkout import CheckoutService
from app.commerce_policy import utc_now
from app.commerce_schemas import CartSummary, CommerceErrorResponse
from app.order_lifecycle import OrderService
from app.order_schemas import (
    ApprovalResponse,
    BudgetConfirmation,
    Cancellation,
    CheckoutApproval,
    OrderHistory,
    OrderResponse,
    Placement,
    PreviewResponse,
)

router = APIRouter(
    prefix="/api",
    tags=["orders"],
    responses={status: {"model": CommerceErrorResponse} for status in (401, 404, 409, 422, 503)},
)


def get_order_clock() -> Callable[[], datetime]:
    return utc_now


Clock = Annotated[Callable[[], datetime], Depends(get_order_clock)]


def get_checkout(db: Db, user: CurrentUser, settings: AppSettings, clock: Clock) -> CheckoutService:
    return CheckoutService(db, user.id, settings, clock=clock)


def get_orders(db: Db, user: CurrentUser, clock: Clock) -> OrderService:
    return OrderService(db, user.id, clock)


Checkout = Annotated[CheckoutService, Depends(get_checkout)]
Orders = Annotated[OrderService, Depends(get_orders)]


@router.post("/cart/budget-confirmations")
def approve_budget(command: BudgetConfirmation, checkout: Checkout) -> CartSummary:
    return checkout.approve_budget(command)


@router.post("/orders/preview")
def preview_order(checkout: Checkout) -> PreviewResponse:
    return checkout.preview()


@router.post("/orders/approvals")
def approve_order(command: CheckoutApproval, checkout: Checkout) -> ApprovalResponse:
    return checkout.approve(command)


@router.post("/orders", status_code=201)
def place_order(command: Placement, checkout: Checkout) -> OrderResponse:
    return checkout.place_order(command.confirmation_id)


@router.get("/orders")
def order_history(
    orders: Orders,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> OrderHistory:
    return orders.history(limit, offset)


@router.get("/orders/{order_id}")
def track_order(order_id: UUID, orders: Orders) -> OrderResponse:
    return orders.track(order_id)


@router.post("/orders/{order_id}/cancel")
def cancel_order(
    order_id: UUID, orders: Orders, command: Cancellation | None = None
) -> OrderResponse:
    return orders.cancel(order_id, command.reason if command is not None else None)
