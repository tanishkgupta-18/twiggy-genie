"""Structured checkout requests, immutable snapshots, and order responses."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.account_schemas import RequestModel
from app.catalog_types import MAX_BUDGET_RUPEES, VegType
from app.commerce_schemas import CartSummary
from app.order_models import ApprovalStage, OrderStatus


class BudgetConfirmation(RequestModel):
    cart_id: UUID
    expected_version: int = Field(strict=True, ge=1, le=2**63 - 1)
    new_max_total_paise: int = Field(strict=True, ge=1, le=MAX_BUDGET_RUPEES * 100)
    action_id: UUID
    acknowledged: Literal[True]


class CheckoutApproval(RequestModel):
    preview_ref: UUID
    stage: ApprovalStage
    action_id: UUID


class Placement(RequestModel):
    confirmation_id: str = Field(max_length=256)


class Cancellation(RequestModel):
    reason: str | None = Field(default=None, max_length=300)


class CatalogLabels(BaseModel):
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]


class OrderLineSnapshot(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price_paise: int
    prep_minutes: int
    line_total_paise: int
    labels: CatalogLabels


class DeliverySnapshot(BaseModel):
    city: str
    address: str | None
    lat: float | None
    lng: float | None


class CheckoutSnapshot(BaseModel):
    restaurant_id: str
    restaurant_name: str
    delivery: DeliverySnapshot
    items: list[OrderLineSnapshot]
    total_paise: int
    eta_minutes: int
    eta_is_estimated: bool


class PreviewResponse(BaseModel):
    preview_ref: UUID
    confirmation_id: str
    cart: CartSummary
    expires_at: datetime
    requires_extra_confirmation: bool


class ApprovalResponse(BaseModel):
    preview_ref: UUID
    stage: ApprovalStage
    expires_at: datetime
    requires_extra_confirmation: bool


class StatusEventResponse(BaseModel):
    status: OrderStatus
    effective_at: datetime
    reason: str | None


class OrderResponse(BaseModel):
    id: UUID
    restaurant_id: str
    restaurant_name: str
    city: str
    items: list[OrderLineSnapshot]
    total_paise: int
    currency: Literal["INR"] = "INR"
    status: OrderStatus
    placed_at: datetime
    estimated_delivery_at: datetime
    eta_minutes: int
    eta_is_estimated: bool
    simulation_mode: Literal["standard", "accelerated"]
    events: list[StatusEventResponse]


class OrderHistory(BaseModel):
    orders: list[OrderResponse]
    next_offset: int | None
