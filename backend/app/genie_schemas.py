"""Typed turn proposals, persisted context and public conversation events."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.account_schemas import AllergenList, RequestModel
from app.catalog_types import MAX_BUDGET_RUPEES, Diet
from app.commerce_schemas import (
    CartSummary,
    Cuisine,
    DishId,
    DishSearchTerm,
    DishSummary,
    Quantity,
    RestaurantMatch,
    SearchRanking,
)
from app.order_schemas import OrderResponse


class IntentKind(StrEnum):
    DISCOVER = "discover"
    ADD = "add"
    INCREASE = "increase"
    DECREASE = "decrease"
    QUANTITY = "quantity"
    REMOVE = "remove"
    REPLACE = "replace"
    CLEAR = "clear"
    CART = "cart"
    CHECKOUT = "checkout"
    BUDGET = "budget"
    TRACK = "track"
    CANCEL = "cancel"
    RESPONSE = "pending_response"
    GENERAL = "general"


FoodPreference = Literal[
    "sweet",
    "tangy",
    "chatpata",
    "light",
    "filling",
    "crispy",
    "comfort",
    "healthy",
    "snack",
]
Meal = Literal["breakfast", "lunch", "dinner", "snack"]


class Intent(RequestModel):
    kind: IntentKind
    city: str | None = Field(default=None, max_length=32)
    restaurant: str | None = Field(default=None, max_length=120)
    dish: str | None = Field(default=None, max_length=120)
    replacement: str | None = Field(default=None, max_length=120)
    cuisine: str | None = Field(default=None, max_length=80)
    diet: Diet | None = None
    allergens: AllergenList = Field(default_factory=list)
    max_total_paise: int | None = Field(default=None, ge=0, le=MAX_BUDGET_RUPEES * 100)
    quantity: int | None = Field(default=None, ge=1, le=99)
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    max_eta_minutes: int | None = Field(default=None, ge=1, le=100000)
    option: int | None = Field(default=None, ge=1, le=5)
    less_spicy: bool = False
    delegated: bool = False
    checkout_after_add: bool = False
    order_id: UUID | None = None
    preferences: list[FoodPreference] = Field(default_factory=list, max_length=5)
    meal: Meal | None = None
    search_terms: list[DishSearchTerm] = Field(default_factory=list, max_length=8)
    cuisines: list[Cuisine] = Field(default_factory=list, max_length=6)
    ranking: SearchRanking = "relevance"
    follows_context: bool = False
    clarification_needed: bool = False
    objective: Literal[
        "dish", "restaurant", "menu", "refine", "pair", "compare", "explain", "advice", "value"
    ] = "dish"
    criterion: Literal["rating", "eta", "price", "value", "allergen", "diet", "spice"] | None = None
    changes: list[
        Literal["spicier", "milder", "faster", "cheaper", "better_rated", "lighter", "different"]
    ] = Field(default_factory=list, max_length=5)
    references: list[DishSearchTerm] = Field(default_factory=list, max_length=4)
    pairing_main: str | None = Field(default=None, max_length=120)
    advice_goal: Literal["choose", "avoid"] | None = None


class HardLimits(BaseModel):
    max_total_paise: int | None = None
    diet: Diet | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None


class Recommendation(BaseModel):
    restaurant: str
    dish: DishSummary
    reason: str | None = None


class RestaurantRecommendation(BaseModel):
    restaurant: RestaurantMatch
    reason: str


class SearchContext(BaseModel):
    intent: Intent
    limits: HardLimits
    dishes: list[Recommendation] = Field(default_factory=list, max_length=5)
    restaurants: list[RestaurantRecommendation] = Field(default_factory=list, max_length=5)
    pairing_main: Recommendation | None = None
    preferred_restaurant_id: str | None = None
    prefer_fast: bool = False
    relative_limits: HardLimits = Field(default_factory=HardLimits)


class RelevanceSelection(RequestModel):
    dish_id: DishId
    reason: Literal[
        "dessert",
        "breakfast_style",
        "tangy_style",
        "snack_style",
        "light_style",
        "filling_style",
        "crispy_style",
        "comfort_style",
        "catalog_match",
    ]


class RelevanceResult(RequestModel):
    items: list[RelevanceSelection] = Field(max_length=5)


class SearchEvidence(BaseModel):
    arguments: list[dict[str, object]] = Field(default_factory=list)
    candidates: list[str] = Field(default_factory=list)
    selected: list[str] = Field(default_factory=list)
    reranked: bool = False


class PendingStage(StrEnum):
    APPROVE = "approve"
    HIGH_VALUE = "high_value"
    BUDGET = "budget"
    SWITCH = "switch_restaurant"


class PendingAction(BaseModel):
    reference: UUID
    stage: PendingStage
    cart: CartSummary
    total_paise: int
    expires_at: datetime
    requires_extra_confirmation: bool = False
    switch_candidate: Recommendation | None = None
    switch_quantity: Quantity | None = None
    switch_limits: HardLimits | None = None


class ConversationState(BaseModel):
    catalog_context: SearchContext | None = None
    previous_catalog_context: SearchContext | None = None
    intent: Intent | None = None
    constraints: HardLimits = Field(default_factory=HardLimits)
    recommendations: list[Recommendation] = Field(default_factory=list)
    last_dish_id: str | None = None
    last_order_id: UUID | None = None
    cart_id: UUID | None = None
    cart_version: int | None = None
    clarification: str | None = None
    clarification_intent: Intent | None = None
    pending: PendingAction | None = None
    error_code: str | None = None
    discovery_limits: HardLimits | None = None
    discovery_restaurant: str | None = None
    search: SearchEvidence | None = None


class TurnRequest(RequestModel):
    turn_id: UUID
    text: str = Field(min_length=1, max_length=1600)
    expected_revision: int | None = Field(default=None, ge=0)
    preview_ref: UUID | None = None


class CartControl(RequestModel):
    operation: Literal[
        "add", "quantity", "remove", "clear", "review", "budget", "switch_restaurant"
    ]
    expected_cart_version: int = Field(strict=True, ge=0)
    dish_id: DishId | None = None
    quantity: Quantity | None = None
    new_limit_paise: int | None = Field(default=None, strict=True, ge=1, le=MAX_BUDGET_RUPEES * 100)

    @model_validator(mode="after")
    def validate_arguments(self) -> "CartControl":
        if (self.dish_id is not None) != (
            self.operation in {"add", "quantity", "remove", "switch_restaurant"}
        ):
            raise ValueError("This operation has different dish requirements")
        if (self.quantity is not None) != (self.operation == "quantity"):
            raise ValueError("Only quantity changes require a quantity")
        if (self.new_limit_paise is not None) != (self.operation == "budget"):
            raise ValueError("Only budget requests require a new limit")
        return self


class CartTurnRequest(RequestModel):
    turn_id: UUID
    expected_revision: int = Field(ge=0)
    cart_control: CartControl


class ActionRequest(RequestModel):
    action_id: UUID
    expected_revision: int = Field(ge=0)
    preview_ref: UUID
    stage: PendingStage
    decision: Literal["approve", "decline"]


class Message(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    artifacts: "MessageArtifacts | None" = None


class ConversationSummary(BaseModel):
    id: UUID
    revision: int
    updated_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[Message]
    state: ConversationState
    active_turn_id: UUID | None = None


class Usage(BaseModel):
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    model_ms: int = 0
    tool_calls: int = 0
    tool_ms: int = 0
    elapsed_ms: int = 0
    first_event_ms: int | None = None
    provider_failures: int = 0
    tool_failures: int = 0
    blocked_actions: int = 0


class Started(BaseModel):
    type: Literal["turn_started"] = "turn_started"
    turn_id: UUID


class ToolActivity(BaseModel):
    type: Literal["tool_started", "tool_finished"]
    operation: str
    status: Literal["running", "ok", "error"]
    code: str | None = None
    elapsed_ms: int | None = None


class MessageDelta(BaseModel):
    type: Literal["message_delta"] = "message_delta"
    text: str


class Recommendations(BaseModel):
    type: Literal["recommendations"] = "recommendations"
    items: list[Recommendation]
    restaurants: list[RestaurantRecommendation] = Field(default_factory=list)


class CartUpdated(BaseModel):
    type: Literal["cart_updated"] = "cart_updated"
    cart: CartSummary | None


class ApprovalPrompt(BaseModel):
    type: Literal["preview_ready", "approval_required"]
    action: PendingAction
    revision: int


class OrderUpdated(BaseModel):
    type: Literal["order_updated"] = "order_updated"
    order: OrderResponse


class MessageArtifacts(BaseModel):
    recommendations: list[Recommendation] = Field(default_factory=list)
    restaurants: list[RestaurantRecommendation] = Field(default_factory=list)
    activity: list[ToolActivity] = Field(default_factory=list)
    cart_snapshot: CartUpdated | None = None
    order_snapshot: OrderUpdated | None = None


class TurnError(BaseModel):
    type: Literal["turn_error"] = "turn_error"
    code: str
    message: str


class Finished(BaseModel):
    type: Literal["turn_finished"] = "turn_finished"
    revision: int
    metrics: Usage


TurnEvent = Annotated[
    Started
    | ToolActivity
    | MessageDelta
    | Recommendations
    | CartUpdated
    | ApprovalPrompt
    | OrderUpdated
    | TurnError
    | Finished,
    Field(discriminator="type"),
]
