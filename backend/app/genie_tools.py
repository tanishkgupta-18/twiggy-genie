"""Bounded, typed controller calls over the public MCP tool contracts."""

from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Any, TypeVar

from mcp import ClientSession
from pydantic import BaseModel, ValidationError

from app.genie_schemas import ToolActivity, TurnEvent, Usage

T = TypeVar("T", bound=BaseModel)
Emit = Callable[[TurnEvent], Awaitable[None]]

OPERATIONS = {
    "view_cart": "Read cart",
    "search_restaurants": "Find compatible restaurants",
    "search_dishes": "Find compatible dishes",
    "get_menu": "Read restaurant menu",
    "set_cart_constraints": "Save cart constraints",
    "add_to_cart": "Add dish",
    "update_cart_item": "Update quantity",
    "remove_from_cart": "Remove dish",
    "replace_cart_item": "Replace dish",
    "replace_cart_restaurant": "Replace cart restaurant",
    "clear_cart": "Clear cart",
    "preview_order": "Prepare checkout preview",
    "place_order": "Place approved order",
    "track_order": "Track order",
    "cancel_order": "Cancel order",
    "confirm_cart_budget_change": "Apply approved cart budget",
}
READ_ONLY = {"view_cart", "search_restaurants", "search_dishes", "get_menu"}

SAFE_ERRORS = {
    "ALLERGEN": "The dish conflicts with an allergy restriction.",
    "DIET": "The dish conflicts with your dietary restrictions.",
    "BUDGET_LIMIT": "That change would exceed the current spending limit.",
    "BUDGET_REVIEW_REQUIRED": "Raising the cart limit requires a separate approval.",
    "BUDGET_INCREASE_REQUIRED": "Enter a new limit above the current spending ceiling.",
    "ETA_LIMIT": "The dish exceeds your delivery time limit.",
    "CLOSED": "The restaurant is currently closed.",
    "NOT_FOUND": "The requested item or order is unavailable.",
    "EMPTY_CART": "Add a dish before checking out.",
    "STALE_CART": "Your cart changed. Review the current cart before trying again.",
    "CART_RESTAURANT_MISMATCH": "Your cart already has dishes from another restaurant.",
    "CONFIRMATION_EXPIRED": "The order preview expired.",
    "CONFIRMATION_STALE": "Checkout details changed. Review a new preview.",
    "CONFIRMATION_CONSUMED": "This preview was already used. Check your order status.",
    "CONFIRMATION_INVALID": "The order preview is no longer usable.",
    "CANNOT_CANCEL": "The order has already progressed beyond cancellation.",
    "PROFILE_CITY_REQUIRED": "Set your city in your profile before ordering.",
    "CITY_REQUIRED": "Set your city in your profile before ordering.",
    "CITY_MISMATCH": "Discovery and checkout use the delivery city saved in your profile.",
    "PROVIDER_RATE_LIMIT": "The language service is at its request limit. Try again shortly.",
    "PROVIDER_NOT_CONFIGURED": "The language service is unavailable in this environment.",
    "PROVIDER_TIMEOUT": "The language service took too long. Please try your request again.",
    "PROVIDER_INVALID_OUTPUT": "I couldn't interpret that request. Could you rephrase it?",
    "PROVIDER_UNAVAILABLE": "The language service is unreachable. Please try again shortly.",
    "PROVIDER_AUTH_FAILED": "The language service could not authenticate.",
    "PROVIDER_MODEL_UNAVAILABLE": "The configured language model is unavailable.",
    "PROVIDER_REQUEST_FAILED": "The language service rejected the request. Try rephrasing it.",
    "TOOL_FAILED": "The catalog or cart service couldn't complete this request. Please try again.",
    "GENIE_UNCERTAIN": "The response was interrupted. Review your current cart or order first.",
    "APPROVAL_REQUIRED": "Use the approval attached to the current preview.",
    "SPICE_CONFLICT": "Which spice limit should I use?",
    "CART_SPICE_CONFLICT": "That preference conflicts with this cart's spice limits.",
    "SPICE_LIMIT": "The dish falls outside your current spice limits.",
    "DISH_UNAVAILABLE": "The dish is no longer available.",
    "UNKNOWN_ALLERGEN": "Which specific ingredient or allergen should I exclude?",
}


class WorkflowFailure(ValueError):
    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        self.message = message or SAFE_ERRORS.get(code, "The request could not be completed.")
        super().__init__(self.message)


class GenieTools:
    def __init__(self, session: ClientSession, usage: Usage, emit: Emit) -> None:
        self.session = session
        self.usage = usage
        self.emit = emit

    async def call(self, name: str, schema: type[T], **arguments: Any) -> T:
        operation = OPERATIONS.get(name)
        if operation is None or self.usage.tool_calls >= 12:
            self.usage.blocked_actions += 1
            raise WorkflowFailure("TOOL_LIMIT")
        await self.emit(ToolActivity(type="tool_started", operation=operation, status="running"))
        code: str | None = None
        started = perf_counter()
        try:
            for attempt in range(2 if name in READ_ONLY else 1):
                if self.usage.tool_calls >= 12:
                    raise WorkflowFailure("TOOL_LIMIT")
                self.usage.tool_calls += 1
                try:
                    result = await self.session.call_tool(name, arguments)
                except Exception:
                    if name in READ_ONLY and attempt == 0:
                        continue
                    raise WorkflowFailure("GENIE_UNCERTAIN") from None
                payload = result.structured_content or {}
                if result.is_error:
                    raw = payload.get("error")
                    raw_code = raw.get("code") if isinstance(raw, dict) else None
                    if raw_code == "SERVICE_UNAVAILABLE" and name in READ_ONLY and attempt == 0:
                        continue
                    raise WorkflowFailure(
                        raw_code
                        if isinstance(raw_code, str) and raw_code in SAFE_ERRORS
                        else "TOOL_FAILED"
                    )
                if payload.get("ok") is not True:
                    raise WorkflowFailure("MCP_INVALID_RESULT")
                return schema.model_validate(payload.get("data"))
            raise WorkflowFailure("TOOL_FAILED")
        except ValidationError:
            code = "MCP_INVALID_RESULT"
            raise WorkflowFailure(code) from None
        except WorkflowFailure as exc:
            code = exc.code
            if code in {"BUDGET_LIMIT", "BUDGET_REVIEW_REQUIRED", "ALLERGEN", "DIET", "ETA_LIMIT"}:
                self.usage.blocked_actions += 1
            raise
        finally:
            elapsed = round((perf_counter() - started) * 1000)
            self.usage.tool_ms += elapsed
            if code:
                self.usage.tool_failures += 1
            await self.emit(
                ToolActivity(
                    type="tool_finished",
                    operation=operation,
                    status="error" if code else "ok",
                    code=code,
                    elapsed_ms=elapsed,
                )
            )
