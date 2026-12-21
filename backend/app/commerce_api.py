"""Authenticated REST adapters for reusable discovery and cart services."""

from collections.abc import Mapping
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse

from app.accounts import AppSettings, CurrentUser, Db
from app.carts import CartService
from app.commerce_policy import CommerceError, DeliveryPolicy
from app.commerce_schemas import (
    ActiveCart,
    AddItem,
    CartSummary,
    CommerceErrorDetail,
    CommerceErrorResponse,
    ConstraintPatch,
    MenuFilters,
    MenuResult,
    ReplaceItem,
    SearchFilters,
    SearchResult,
    SetQuantity,
    VersionCheck,
)
from app.discovery import get_menu, search_restaurants

router = APIRouter(
    prefix="/api",
    tags=["commerce"],
    responses={status: {"model": CommerceErrorResponse} for status in (401, 404, 409, 422, 503)},
)


def is_commerce_path(path: str) -> bool:
    return any(
        path == base or path.startswith(base + "/")
        for base in ("/api/cart", "/api/restaurants", "/api/orders")
    )


def error_response(
    status: int,
    code: str,
    message: str,
    *,
    details: dict[str, str | int | None] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = CommerceErrorResponse(
        error=CommerceErrorDetail(
            code=code,
            message=message,
            details=details or {},
            request_id=uuid4().hex,
        )
    )
    return JSONResponse(status_code=status, content=body.model_dump(), headers=headers)


async def handle_commerce_error(request: Request, exc: CommerceError) -> JSONResponse:
    return error_response(exc.status, exc.issue.code, exc.issue.message, details=exc.issue.details)


def get_delivery(settings: AppSettings) -> DeliveryPolicy:
    return DeliveryPolicy(settings)


Delivery = Annotated[DeliveryPolicy, Depends(get_delivery)]


def get_cart_service(db: Db, user: CurrentUser, delivery: Delivery) -> CartService:
    return CartService(db, user.id, delivery)


Carts = Annotated[CartService, Depends(get_cart_service)]
DishPath = Annotated[str, Path(pattern=r"^D[0-9]{4}$")]


@router.get("/restaurants")
def restaurants(
    db: Db,
    user: CurrentUser,
    delivery: Delivery,
    filters: Annotated[SearchFilters, Query()],
) -> SearchResult:
    return search_restaurants(db, user.id, filters, delivery)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(
    restaurant_id: Annotated[str, Path(pattern=r"^R[0-9]{3}$")],
    db: Db,
    user: CurrentUser,
    delivery: Delivery,
    filters: Annotated[MenuFilters, Query()],
) -> MenuResult:
    return get_menu(db, user.id, restaurant_id, filters, delivery)


@router.get("/cart")
def view_cart(carts: Carts) -> ActiveCart:
    return carts.view()


@router.post("/cart/items")
def add_item(command: AddItem, carts: Carts) -> CartSummary:
    return carts.add(command)


@router.patch("/cart/items/{dish_id}")
def change_quantity(dish_id: DishPath, command: SetQuantity, carts: Carts) -> CartSummary:
    return carts.set_quantity(dish_id, command)


@router.delete("/cart/items/{dish_id}")
def remove_item(
    dish_id: DishPath,
    carts: Carts,
    expected_version: Annotated[int | None, Query(ge=0, le=2**63 - 1)] = None,
) -> CartSummary:
    return carts.remove(dish_id, expected_version)


@router.post("/cart/replace")
def replace_item(command: ReplaceItem, carts: Carts) -> CartSummary:
    return carts.replace(command)


@router.post("/cart/clear")
def clear_cart(carts: Carts, command: VersionCheck | None = None) -> ActiveCart:
    return carts.clear(command.expected_version if command is not None else None)


@router.post("/cart/constraints")
def set_constraints(command: ConstraintPatch, carts: Carts) -> CartSummary:
    return carts.set_constraints(command)
