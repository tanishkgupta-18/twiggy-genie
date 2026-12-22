"""Typed MCP tool contracts that delegate to Twiggy's existing domain services."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar, cast
from uuid import UUID, uuid4

from mcp_types import CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.account_schemas import RequestModel
from app.carts import CartService
from app.catalog_types import MAX_BUDGET_RUPEES
from app.checkout import CheckoutService
from app.commerce_policy import CommerceError, DeliveryPolicy, restaurant_summary
from app.commerce_schemas import (
    ActiveCart,
    AddItem,
    CartSummary,
    CartView,
    CommerceErrorDetail,
    ConstraintPatch,
    DishId,
    DishSearchFilters,
    DishSearchResult,
    MenuFilters,
    MenuResult,
    ReplaceItem,
    RestaurantReplacement,
    SearchFilters,
    SearchResult,
    SetQuantity,
)
from app.config import Settings
from app.discovery import get_menu, search_dishes, search_restaurants
from app.models import Restaurant
from app.order_lifecycle import OrderService
from app.order_models import CheckoutChannel
from app.order_schemas import BudgetConfirmation, OrderResponse, Placement, PreviewResponse

logger = logging.getLogger(__name__)
Revision = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
ArgsT = TypeVar("ArgsT", bound=RequestModel)
ResultT = TypeVar("ResultT", bound=BaseModel)


class MenuArguments(MenuFilters):
    restaurant_id: str = Field(
        pattern=r"^R[0-9]{3}$", description="Stable restaurant ID such as R001."
    )


class UpdateArguments(SetQuantity):
    dish_id: DishId
    expected_version: Revision


class RemoveArguments(RequestModel):
    dish_id: DishId
    expected_version: Revision


class ReplaceArguments(ReplaceItem):
    expected_version: Revision


class ClearArguments(RequestModel):
    expected_version: Revision


class OrderArguments(RequestModel):
    order_id: UUID


class CancelArguments(OrderArguments):
    reason: str | None = Field(default=None, max_length=300)


class Acknowledgement(RequestModel):
    acknowledged: Literal[True]

    @field_validator("acknowledged", mode="before")
    @classmethod
    def validate_acknowledged(cls, value: object) -> object:
        if value is not True:
            raise ValueError("Explicit acknowledgement must be true")
        return value


class BudgetArguments(Acknowledgement):
    expected_version: Revision
    new_max_total_paise: int = Field(strict=True, ge=1, le=MAX_BUDGET_RUPEES * 100)


class RestaurantReplacementArguments(RestaurantReplacement, Acknowledgement):
    expected_version: Revision


class HighValueArguments(Placement, Acknowledgement):
    pass


class AcknowledgedResult(BaseModel):
    acknowledged: Literal[True] = True
    expires_at: datetime


class ToolSuccess(BaseModel, Generic[ResultT]):
    ok: Literal[True] = True
    data: ResultT


class ToolFailure(BaseModel):
    ok: Literal[False] = False
    error: CommerceErrorDetail


@dataclass(frozen=True)
class ToolServices:
    db: Session
    owner: UUID
    settings: Settings
    channel: CheckoutChannel = CheckoutChannel.EXTERNAL

    def delivery(self) -> DeliveryPolicy:
        return DeliveryPolicy(self.settings)

    def carts(self) -> CartService:
        # For Genie, revision zero asserts that there is currently no active cart.
        return CartService(
            self.db,
            self.owner,
            self.delivery(),
            allow_empty_version=self.channel is CheckoutChannel.GENIE,
        )

    def checkout(self) -> CheckoutService:
        return CheckoutService(self.db, self.owner, self.settings, delivery=self.delivery())

    def orders(self) -> OrderService:
        return OrderService(self.db, self.owner)


@dataclass(frozen=True)
class RegisteredTool:
    schema: Tool
    invoke: Callable[[ToolServices, dict[str, object]], CallToolResult]


_CODES = {
    "DISH_NOT_FOUND": "NOT_FOUND",
    "RESTAURANT_NOT_FOUND": "NOT_FOUND",
    "ORDER_NOT_FOUND": "NOT_FOUND",
    "CART_NOT_FOUND": "NOT_FOUND",
    "CART_ITEM_NOT_FOUND": "NOT_FOUND",
    "RESTAURANT_CLOSED": "CLOSED",
    "DIET_RESTRICTION": "DIET",
    "ALLERGEN_RESTRICTION": "ALLERGEN",
    "BUDGET_CHANGE_REQUIRED": "BUDGET_REVIEW_REQUIRED",
    "CONFIRMATION_NOT_FOUND": "CONFIRMATION_INVALID",
    "CONFIRMATION_CART_CHANGED": "CONFIRMATION_STALE",
    "CONFIRMATION_PROFILE_CHANGED": "CONFIRMATION_STALE",
    "CONFIRMATION_INVALIDATED": "CONFIRMATION_STALE",
    "CONFIRMATION_SNAPSHOT_CHANGED": "CONFIRMATION_STALE",
    "CANCELLATION_NOT_ALLOWED": "CANNOT_CANCEL",
}


def result(payload: dict[str, object], *, is_error: bool = False) -> CallToolResult:
    return CallToolResult(
        structured_content=payload,
        content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
        is_error=is_error,
    )


def failure(
    code: str,
    message: str,
    details: dict[str, str | int | None] | None = None,
) -> CallToolResult:
    payload = ToolFailure(
        error=CommerceErrorDetail(
            code=code,
            message=message,
            details=details or {},
            request_id=uuid4().hex,
        )
    )
    return result(payload.model_dump(mode="json"), is_error=True)


def register(
    name: str,
    description: str,
    args: type[ArgsT],
    output: TypeAdapter[ToolSuccess[ResultT] | ToolFailure],
    invoke: Callable[[ToolServices, ArgsT], ResultT],
    *,
    read_only: bool = False,
    destructive: bool = False,
) -> RegisteredTool:
    schema = Tool(
        name=name,
        description=description,
        input_schema=args.model_json_schema(),
        output_schema={"type": "object", **output.json_schema()},
        annotations=ToolAnnotations(
            read_only_hint=read_only,
            destructive_hint=destructive,
            idempotent_hint=read_only,
            open_world_hint=False,
        ),
    )

    def execute(services: ToolServices, raw: dict[str, object]) -> CallToolResult:
        try:
            # JSON-mode strict validation accepts string enum and UUID wire values,
            # while rejecting numeric strings, unknown arguments and coercions.
            command = args.model_validate_json(json.dumps(raw, allow_nan=False), strict=True)
        except ValidationError as exc:
            for issue in exc.errors(include_input=False, include_url=False):
                loc = issue["loc"]
                if loc and loc[0] == "exclude_allergens" and "Unknown or ambiguous" in issue["msg"]:
                    return failure(
                        "UNKNOWN_ALLERGEN", "Use a supported catalog allergen label or alias"
                    )
                if loc == ("confirmation_id",) and issue["type"] == "missing":
                    return failure(
                        "CONFIRMATION_REQUIRED", "Provide the confirmation ID from the preview"
                    )
            return failure("INVALID_ARGUMENT", "Arguments do not match the tool schema")
        except (TypeError, ValueError):
            return failure("INVALID_ARGUMENT", "Arguments do not match the tool schema")
        try:
            data = invoke(services, command)
            validated = output.validate_python({"ok": True, "data": data})
            return result(cast(dict[str, object], output.dump_python(validated, mode="json")))
        except CommerceError as exc:
            code = _CODES.get(exc.issue.code, exc.issue.code)
            details = dict(exc.issue.details)
            if code != exc.issue.code and exc.issue.code != "CONFIRMATION_NOT_FOUND":
                details["domain_code"] = exc.issue.code
            return failure(code, exc.issue.message, details)
        except SQLAlchemyError:
            logger.warning("MCP database operation failed for %s", name)
            return failure("SERVICE_UNAVAILABLE", "Database operation unavailable")
        except Exception:
            logger.error("MCP tool execution failed for %s", name)
            return failure("INTERNAL_ERROR", "Tool execution failed")

    return RegisteredTool(schema, execute)


def view_cart(services: ToolServices, _: RequestModel) -> CartView:
    active = services.carts().view()
    restaurant = (
        services.db.get(Restaurant, active.cart.restaurant_id)
        if active.cart is not None and active.cart.restaurant_id is not None
        else None
    )
    return CartView(
        cart=active.cart,
        restaurant=restaurant_summary(restaurant, services.delivery().local_time())
        if restaurant
        else None,
    )


def confirm_budget(services: ToolServices, command: BudgetArguments) -> CartSummary:
    cart = services.carts().active_cart()
    if cart is None:
        raise CommerceError(404, "CART_NOT_FOUND", "No active cart")
    return services.checkout().approve_budget(
        BudgetConfirmation(
            cart_id=cart.id,
            expected_version=command.expected_version,
            new_max_total_paise=command.new_max_total_paise,
            action_id=uuid4(),
            acknowledged=command.acknowledged,
        )
    )


def acknowledge_high_value(
    services: ToolServices, command: HighValueArguments
) -> AcknowledgedResult:
    if services.channel is not CheckoutChannel.EXTERNAL:
        raise CommerceError(403, "APPROVAL_REQUIRED", "Use the authenticated approval surface")
    result = services.checkout().acknowledge_external_high_value(
        command.confirmation_id,
        acknowledged=command.acknowledged,
    )
    return AcknowledgedResult(expires_at=result.expires_at)


TOOLS = {
    item.schema.name: item
    for item in (
        register(
            "search_dishes",
            "Find eligible dishes with up to eight alternative names and optional cuisine signals. "
            "Reads the current profile and active cart constraints. Supports exact, normalized, "
            "and fuzzy name matching for discovery only. Returns stable IDs and catalog fields. "
            "Money is in paise for max_total_paise; max_price and budget are rupees.",
            DishSearchFilters,
            TypeAdapter(ToolSuccess[DishSearchResult] | ToolFailure),
            lambda s, a: search_dishes(s.db, s.owner, a, s.delivery()),
            read_only=True,
        ),
        register(
            "search_restaurants",
            "Find eligible restaurants and dishes. All filters are optional and read-only. Diets: "
            "veg, jain, eggetarian, nonveg. Exclude allergens by catalog label or alias. "
            "max_price is INR per dish; budget is INR for the requested quantity. ETA is minutes. "
            "The default is open restaurants, quantity 1 and page size 10. Return source IDs and a "
            "next cursor. Persist hard filters with set_cart_constraints before adding items.",
            SearchFilters,
            TypeAdapter(ToolSuccess[SearchResult] | ToolFailure),
            lambda s, a: search_restaurants(
                s.db,
                s.owner,
                a,
                s.delivery(),
                use_active_cart_budget=s.channel is CheckoutChannel.GENIE,
            ),
            read_only=True,
        ),
        register(
            "get_menu",
            "Browse eligible dishes for a stable restaurant ID such as R001. Optional name, diet, "
            "allergen, spice, ETA, INR max_price and pagination filters. Returns dish IDs such as "
            "D0001, price in paise, prep and ETA in minutes, labels, and restaurant availability. "
            "Browsing a closed restaurant does not allow adding items.",
            MenuArguments,
            TypeAdapter(ToolSuccess[MenuResult] | ToolFailure),
            lambda s, a: get_menu(s.db, s.owner, a.restaurant_id, a, s.delivery()),
            read_only=True,
        ),
        register(
            "add_to_cart",
            "Add a dish by stable ID using the saved profile and cart constraints. "
            "Quantity defaults to one (1–99). Supply expected_version if known. Returns cart "
            "lines, total in paise, ETA and version. Persist hard constraints before adding.",
            AddItem,
            TypeAdapter(ToolSuccess[CartSummary] | ToolFailure),
            lambda s, a: s.carts().add(a),
        ),
        register(
            "view_cart",
            "Read this user's active cart or null, plus the restaurant summary when available. "
            "Includes items, quantities, unit prices and total in paise, constraints, ETA, "
            "version and warnings.",
            RequestModel,
            TypeAdapter(ToolSuccess[CartView] | ToolFailure),
            view_cart,
            read_only=True,
        ),
        register(
            "preview_order",
            "Validate the active cart and return its snapshot, payable in paise, ETA, confirmation "
            "ID and expiry. Takes no arguments. A new preview invalidates older ones and creates "
            "no order. Display it and get approval. The result flags orders above 200000 paise.",
            RequestModel,
            TypeAdapter(ToolSuccess[PreviewResponse] | ToolFailure),
            lambda s, _: s.checkout().preview(channel=s.channel),
        ),
        register(
            "place_order",
            "Place the exact preview once using its required confirmation_id. Call only after the "
            "user approves the displayed payable. This request attests user approval. Above INR "
            "2000, obtain separate approval and call acknowledge_high_value_order first. "
            "Returns the committed order snapshot and timeline.",
            Placement,
            TypeAdapter(ToolSuccess[OrderResponse] | ToolFailure),
            lambda s, a: s.checkout().place_order(a.confirmation_id, channel=s.channel),
            destructive=True,
        ),
        register(
            "track_order",
            "Retrieve this user's order by order_id UUID, including total in paise, ETA "
            "and persisted status history. Reconciles due simulation events before returning.",
            OrderArguments,
            TypeAdapter(ToolSuccess[OrderResponse] | ToolFailure),
            lambda s, a: s.orders().track(a.order_id),
        ),
        register(
            "cancel_order",
            "Cancel this user's order by order_id UUID with an optional reason. Allowed in PLACED "
            "or ACCEPTED. Returns the updated order and terminal status event.",
            CancelArguments,
            TypeAdapter(ToolSuccess[OrderResponse] | ToolFailure),
            lambda s, a: s.orders().cancel(a.order_id, a.reason),
            destructive=True,
        ),
        register(
            "update_cart_item",
            "Set an existing dish's quantity (1–99) with dish_id and expected_version from "
            "view_cart. Returns a revised cart. Use remove_from_cart to remove a line.",
            UpdateArguments,
            TypeAdapter(ToolSuccess[CartSummary] | ToolFailure),
            lambda s, a: s.carts().set_quantity(a.dish_id, a),
            destructive=True,
        ),
        register(
            "remove_from_cart",
            "Remove an existing line by dish_id and expected_version. Returns the remaining cart. "
            "Can resolve items incompatible with updated restrictions.",
            RemoveArguments,
            TypeAdapter(ToolSuccess[CartSummary] | ToolFailure),
            lambda s, a: s.carts().remove(a.dish_id, a.expected_version),
            destructive=True,
        ),
        register(
            "replace_cart_item",
            "Atomically swap old_dish_id for new_dish_id and quantity (1–99) at expected_version. "
            "The replacement must belong to the same restaurant. A refusal preserves the "
            "original cart.",
            ReplaceArguments,
            TypeAdapter(ToolSuccess[CartSummary] | ToolFailure),
            lambda s, a: s.carts().replace(a),
            destructive=True,
        ),
        register(
            "replace_cart_restaurant",
            "Replace all items with a dish from another restaurant only after explicit user "
            "confirmation. Requires acknowledged=true and the current cart version. Keeps hard "
            "constraints and preserves the original cart if the new dish is rejected.",
            RestaurantReplacementArguments,
            TypeAdapter(ToolSuccess[CartSummary] | ToolFailure),
            lambda s, a: s.carts().replace_restaurant(a),
            destructive=True,
        ),
        register(
            "clear_cart",
            "Explicitly abandon the active cart and its constraints using expected_version. "
            "Returns cart null. Reapply hard requirements before adding to another restaurant.",
            ClearArguments,
            TypeAdapter(ToolSuccess[ActiveCart] | ToolFailure),
            lambda s, a: s.carts().clear(a.expected_version),
            destructive=True,
        ),
        register(
            "set_cart_constraints",
            "Persist hard user requirements before editing. Supports max_total_paise, diet, "
            "exclude_allergens, max_eta_minutes, min/max spice and dish quantity_targets. "
            "Supply expected_version when known. Saved profile restrictions still apply.",
            ConstraintPatch,
            TypeAdapter(ToolSuccess[CartSummary] | ToolFailure),
            lambda s, a: s.carts().set_constraints(a),
        ),
        register(
            "confirm_cart_budget_change",
            "After the user explicitly accepts a higher spending ceiling, send expected_version, "
            "new_max_total_paise and acknowledged=true. Returns the updated cart and invalidates "
            "old previews. This approval does not authorize checkout.",
            BudgetArguments,
            TypeAdapter(ToolSuccess[CartSummary] | ToolFailure),
            confirm_budget,
        ),
        register(
            "acknowledge_high_value_order",
            "For a preview above INR 2000, get a separate user approval of the exact payable. "
            "Send confirmation_id and acknowledged=true before place_order. The response records "
            "the acknowledgement and expiry. Placement remains a separate call.",
            HighValueArguments,
            TypeAdapter(ToolSuccess[AcknowledgedResult] | ToolFailure),
            acknowledge_high_value,
        ),
    )
}
