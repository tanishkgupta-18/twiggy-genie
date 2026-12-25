"""A bounded graph for proposals, entity resolution and trusted user actions."""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import time, timedelta
from decimal import Decimal
from typing import Any, Literal, TypedDict, get_args
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from app.catalog_types import MAX_BUDGET_RUPEES, canonical_allergens, canonical_city
from app.commerce_policy import lower_limit, strongest_diet, utc_now
from app.commerce_schemas import (
    ActiveCart,
    CartLine,
    CartSummary,
    CartView,
    Cuisine,
    MenuResult,
    SearchResult,
)
from app.genie_decisions import (
    advise,
    compare_candidates,
    compare_named_dishes,
    contextual_search,
    dish_reference,
    ground_objective,
    historical_only,
    literal_dish_comparison,
    pair,
    publish_context,
    show_restaurants,
    value_pick,
)
from app.genie_provider import IntentProvider, ProviderFailure
from app.genie_schemas import (
    ApprovalPrompt,
    CartControl,
    CartUpdated,
    ConversationState,
    HardLimits,
    Intent,
    IntentKind,
    OrderUpdated,
    PendingAction,
    PendingStage,
    Recommendation,
    Recommendations,
    SearchContext,
    SearchEvidence,
    Usage,
)
from app.genie_search import (
    descriptive_dish,
    discover,
    displayed_add,
    explicit_edit,
    explicit_order,
    ground_preferences,
    meal_context,
    search_plan,
    spice_range,
    summary,
    vague_food_request,
)
from app.genie_tools import Emit, GenieTools, WorkflowFailure
from app.order_models import ApprovalStage
from app.order_schemas import OrderResponse, PreviewResponse
from app.personalization import Preferences

ORDER_APPROVAL = frozenset(
    {
        "yes place the order",
        "yes confirm the order",
        "confirm the order",
        "place it",
        "haan order confirm kar do",
        "haan order confirm karo",
        "ha order confirm kar do",
        "हाँ ऑर्डर कर दो",
    }
)
APPROVE = frozenset({"yes", "haan", "हाँ", "yes i approve"})
BUDGET_APPROVAL = frozenset({"haan budget badha do", "yes increase the budget"})
DECLINE = frozenset({"no", "no thanks", "decline", "nahi", "नहीं", "cancel this preview"})
MUTATING = {
    IntentKind.ADD,
    IntentKind.INCREASE,
    IntentKind.DECREASE,
    IntentKind.QUANTITY,
    IntentKind.REMOVE,
    IntentKind.REPLACE,
    IntentKind.CLEAR,
}
AMOUNT = r"([0-9][0-9,]{0,10}(?:\.[0-9]{1,2})?)(?![0-9]|[.,][0-9])"
MONEY_UNIT = r"(?:₹\s*|(?:rs\.?|inr)\s*)?"
NON_MONEY = r"(?!\s*(?:minutes?|mins?|seconds?|hours?|grams?|kg|calories?|km)\b)"
STRICT_CAP = re.compile(
    rf"(?:\bunder|\bbelow|\bless than)\s+{MONEY_UNIT}{AMOUNT}{NON_MONEY}"
    rf"|{MONEY_UNIT}{AMOUNT}\s*(?:rupees?\s*)?(?:se kam|से कम)\b"
)
INCLUSIVE_CAP = re.compile(
    rf"(?:\bat most|\bup to)\s+{MONEY_UNIT}{AMOUNT}{NON_MONEY}"
    rf"|{MONEY_UNIT}{AMOUNT}\s*(?:rupees?\s*)?(?:ke andar|तक)\b"
)


def normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def approval_phrase(
    value: str,
    stage: PendingStage | None = None,
) -> Literal["approve", "decline"] | None:
    phrase = normalized(value).strip(".!").replace(",", "")
    if (
        phrase in APPROVE
        or (
            stage in (None, PendingStage.APPROVE, PendingStage.HIGH_VALUE)
            and phrase in ORDER_APPROVAL
        )
        or (stage in (None, PendingStage.BUDGET) and phrase in BUDGET_APPROVAL)
    ):
        return "approve"
    if phrase in DECLINE:
        return "decline"
    return None


def money(paise: int) -> str:
    rupees, cents = divmod(paise, 100)
    return f"₹{rupees:,}" if not cents else f"₹{rupees:,}.{cents:02}"


def literal_spending_cap(text: str) -> int | None:
    """Enforce literal comparisons independently of model rounding."""
    values = []
    for pattern, exclusive in ((STRICT_CAP, True), (INCLUSIVE_CAP, False)):
        for match in pattern.finditer(normalized(text)):
            raw = next(value for value in match.groups() if value is not None)
            amount = Decimal(raw.replace(",", ""))
            if 0 <= amount <= MAX_BUDGET_RUPEES:
                values.append(max(0, int(amount * 100) - int(exclusive)))
    return min(values, default=None)


@dataclass(frozen=True)
class TrustedAction:
    id: UUID
    reference: UUID
    stage: PendingStage
    decision: Literal["approve", "decline"]


@dataclass
class Workflow:
    tools: GenieTools
    provider: IntentProvider
    usage: Usage
    emit: Emit
    saved: ConversationState
    profile: dict[str, Any]
    text: str
    revision: int
    result: str
    action: TrustedAction | None
    protected: str | None
    seal: Callable[[UUID, str], str]
    open_preview: Callable[[UUID, str], str]
    record: Callable[[UUID, ApprovalStage, UUID], Awaitable[None]]
    recover_order: Callable[[UUID | None], Awaitable[UUID | None]]
    cart: CartSummary | None = None
    cart_restaurant: str | None = None
    intent: Intent | None = None
    temporary_limits: HardLimits | None = None
    original_limits: HardLimits | None = None
    cart_control: CartControl | None = None
    preference_memory: Callable[[], Awaitable[Preferences]] | None = None
    local_time: time | None = None

    def ask(self, question: str, *, retain: bool = False) -> None:
        self.saved.clarification = question
        self.saved.clarification_intent = self.intent if retain else None
        self.result = question

    async def refresh_cart(self, *, report: bool = False) -> None:
        view = await self.tools.call("view_cart", CartView)
        self.cart_restaurant = view.restaurant.name if view.restaurant else None
        self.set_cart(view.cart)
        if report:
            await self.emit(CartUpdated(cart=view.cart))

    def set_cart(self, cart: CartSummary | None) -> None:
        self.cart = cart
        self.saved.cart_id = cart.id if cart else None
        self.saved.cart_version = cart.version if cart else None

    def clear_pending(self) -> None:
        self.saved.pending = None
        self.protected = None

    async def controlled_cart_edit(self, control: CartControl) -> None:
        if control.expected_cart_version != (self.cart.version if self.cart else 0):
            raise WorkflowFailure("STALE_CART")
        operation = control.operation
        if operation == "budget":
            await self.budget(
                Intent(kind=IntentKind.BUDGET, max_total_paise=control.new_limit_paise)
            )
            return
        if operation == "review":
            if self.cart:
                await self.persist_limits()
            await self.preview()
            return
        if operation == "switch_restaurant":
            if not self.cart or not self.cart.restaurant_id:
                raise WorkflowFailure("STALE_CART")
            assert control.dish_id is not None
            await self.switch_restaurant(control.dish_id, 1, self.cart.version)
            return
        if operation in ("add", "quantity"):
            await self.persist_limits()
        version = self.cart.version if self.cart else 0
        if operation == "clear":
            await self.tools.call("clear_cart", ActiveCart, expected_version=version)
            self.set_cart(None)
            self.saved.constraints = HardLimits()
            self.saved.last_dish_id = None
        else:
            name = {
                "add": "add_to_cart",
                "remove": "remove_from_cart",
                "quantity": "update_cart_item",
            }[operation]
            arguments: dict[str, object] = {"dish_id": control.dish_id, "expected_version": version}
            if control.quantity is not None:
                arguments["quantity"] = control.quantity
            self.set_cart(await self.tools.call(name, CartSummary, **arguments))
            self.saved.last_dish_id = control.dish_id if operation != "remove" else None
        self.clear_pending()
        await self.emit(CartUpdated(cart=self.cart))
        self.result = "Your cart was cleared." if operation == "clear" else "Your cart was updated."

    def merge_limits(self, intent: Intent) -> None:
        limits = self.saved.constraints
        try:
            allergens = canonical_allergens(intent.allergens)
        except ValueError:
            raise WorkflowFailure("UNKNOWN_ALLERGEN") from None
        merged = HardLimits(
            max_total_paise=lower_limit(
                limits.max_total_paise,
                None if intent.kind == IntentKind.BUDGET else intent.max_total_paise,
            ),
            diet=strongest_diet(limits.diet, intent.diet),
            exclude_allergens=sorted(set(limits.exclude_allergens).union(allergens)),
            max_eta_minutes=lower_limit(limits.max_eta_minutes, intent.max_eta_minutes),
            min_spice=max(limits.min_spice or 0, intent.min_spice or 0) or None,
            max_spice=lower_limit(limits.max_spice, intent.max_spice),
        )
        if merged.max_spice is not None and (merged.min_spice or 0) > merged.max_spice:
            raise WorkflowFailure("SPICE_CONFLICT")
        self.saved.constraints = merged

    async def persist_limits(self) -> None:
        payload = self.saved.constraints.model_dump(mode="json", exclude_none=True)
        payload = {key: value for key, value in payload.items() if value != []}
        if not payload:
            return
        # Higher discovery ceilings cannot raise the actual ceiling. Persist only the tighter cap.
        cap = (
            self.cart.constraints.effective_max_total_paise
            if self.cart
            else self.profile.get("budget_paise")
        )
        if cap is not None and payload.get("max_total_paise", 0) > cap:
            payload["max_total_paise"] = cap
        self.set_cart(
            await self.tools.call(
                "set_cart_constraints",
                CartSummary,
                expected_version=self.cart.version if self.cart else 0,
                **payload,
            )
        )

    def search_filters(self, quantity: int) -> dict[str, Any]:
        limits = self.saved.constraints
        current = self.cart.constraints if self.cart else None
        cap = current.effective_max_total_paise if current else self.profile.get("budget_paise")
        cap = lower_limit(cap, limits.max_total_paise)
        allergens = set(limits.exclude_allergens)
        if current:
            allergens.update(current.exclude_allergens)
        return {
            key: value
            for key, value in {
                "diet": strongest_diet(limits.diet, current.diet if current else None),
                "exclude_allergens": sorted(allergens),
                "min_spice": max(limits.min_spice or 0, current.min_spice or 0 if current else 0),
                "max_spice": lower_limit(limits.max_spice, current.max_spice if current else None),
                "max_eta_minutes": lower_limit(
                    limits.max_eta_minutes,
                    current.max_eta_minutes if current else None,
                ),
                "budget": cap // 100 if cap is not None else None,
                "strict_budget": False,
                "quantity": quantity,
                "limit": 20,
            }.items()
            if value is not None
        }

    def spending_cap(self) -> int | None:
        current = self.cart.constraints if self.cart else None
        cap = current.effective_max_total_paise if current else self.profile.get("budget_paise")
        return lower_limit(cap, self.saved.constraints.max_total_paise)

    async def discover(
        self, intent: Intent, *, expanded: bool = False, relative: HardLimits | None = None
    ) -> list[Recommendation]:
        filters = self.search_filters(intent.quantity or 1)
        if relative:
            filters["min_spice"] = max(filters["min_spice"], relative.min_spice or 0)
            for name in ("max_spice", "max_eta_minutes"):
                ceiling = lower_limit(filters.get(name), getattr(relative, name))
                if ceiling is not None:
                    filters[name] = ceiling
        if filters["min_spice"] > filters.get("max_spice", 5):
            if relative is not None:
                return []
            raise WorkflowFailure("CART_SPICE_CONFLICT")
        cap = lower_limit(self.spending_cap(), relative.max_total_paise if relative else None)
        plan = search_plan(intent, filters, cap)
        if expanded:
            plan = plan.model_copy(update={"limit": 20})
        contextual = (
            not expanded
            and intent.kind is IntentKind.DISCOVER
            and not intent.follows_context
            and intent.ranking == "relevance"
            and not (intent.dish or intent.restaurant or intent.cuisine or intent.cuisines)
            and not (intent.preferences or intent.meal or plan.queries)
        )
        memory = await self.preference_memory() if contextual and self.preference_memory else None
        meal = (
            meal_context(self.text, self.local_time)
            if contextual and self.local_time and (intent.city or self.profile.get("city"))
            else None
        )
        return await discover(
            intent,
            plan,
            self.tools,
            self.provider,
            self.usage,
            self.save_search,
            take=20 if expanded else 5,
            rerank=not expanded,
            memory=memory,
            meal=meal,
        )

    def save_search(self, evidence: SearchEvidence) -> None:
        self.saved.search = evidence

    async def candidates(
        self,
        intent: Intent,
        *,
        terms: bool = True,
        restricted_to: str | None = None,
        less_than: int | None = None,
    ) -> list[Recommendation]:
        quantity = intent.quantity or 1
        filters = self.search_filters(quantity)
        if less_than is not None:
            if less_than <= 0:
                return []
            filters["max_spice"] = min(less_than - 1, filters.get("max_spice", 5))
            if filters["max_spice"] < filters["min_spice"]:
                return []
        if restricted_to:
            menu_filters = {
                key: value
                for key, value in filters.items()
                if key not in {"budget", "strict_budget", "quantity"}
            }
            if "budget" in filters:
                menu_filters["max_price"] = filters["budget"] // quantity
            if terms and intent.dish:
                menu_filters["dish_name"] = intent.dish
            menu = await self.tools.call(
                "get_menu",
                MenuResult,
                restaurant_id=restricted_to,
                **menu_filters,
            )
            return [
                Recommendation(restaurant=menu.restaurant.name, dish=dish)
                for dish in menu.dishes
                if menu.restaurant.is_open
            ]
        if terms:
            for key, value in {
                "restaurant_name": intent.restaurant,
                "dish_name": intent.dish,
                "cuisine": intent.cuisine,
            }.items():
                if value:
                    filters[key] = value
        matches = await self.tools.call("search_restaurants", SearchResult, **filters)
        return [
            Recommendation(restaurant=row.name, dish=dish)
            for row in matches.restaurants
            for dish in row.eligible_dishes
        ]

    async def suggest(self, candidates: list[Recommendation]) -> None:
        # Restaurant rating and stable ID order come from discovery. Menus use price/prep/ID.
        self.saved.recommendations = candidates[:5]
        await self.emit(Recommendations(items=self.saved.recommendations))

    def line(self, intent: Intent) -> CartLine | None:
        items = self.cart.items if self.cart else []
        if intent.dish:
            term = normalized(intent.dish)
            exact = [
                line for line in items if term in (line.dish.id.lower(), normalized(line.dish.name))
            ]
            found = exact or [line for line in items if term in normalized(line.dish.name)]
        else:
            found = [line for line in items if line.dish.id == self.saved.last_dish_id] or items
        if len(found) == 1:
            return found[0]
        self.ask("Which cart item should I change?", retain=True)
        return None

    async def add(self, intent: Intent) -> None:
        selected: Recommendation | None = None
        shown = self.saved.recommendations
        if intent.option is not None:
            if intent.option <= len(shown):
                selected = shown[intent.option - 1]
            else:
                self.ask("Which of the displayed options should I add?", retain=True)
                return
        elif not (intent.dish or intent.restaurant or intent.delegated or intent.cuisine):
            self.ask("Which dish would you like me to add?", retain=True)
            return
        else:
            choices = await self.candidates(
                intent,
                restricted_to=(
                    self.cart.restaurant_id
                    if self.cart and self.cart.items and not intent.restaurant
                    else None
                ),
            )
            if not choices and self.cart and intent.dish and not intent.restaurant:
                choices = await self.candidates(intent)
            exact = [
                item
                for item in choices
                if intent.dish and (normalized(item.dish.name) == normalized(intent.dish))
            ]
            choices = exact or choices
            if not choices:
                alternatives = await self.candidates(intent, terms=False)
                await self.suggest(alternatives)
                self.ask(
                    "That request has no available match within your limits. Which listed "
                    "alternative would you like?"
                    if alternatives
                    else "No option matches those limits. Is there a different dish to try?",
                    retain=True,
                )
                return
            if len(choices) > 1 and not intent.delegated:
                await self.suggest(choices)
                self.ask("Which of these matches should I add?", retain=True)
                return
            selected = choices[0]
        if (
            self.cart
            and self.cart.items
            and self.cart.restaurant_id
            and self.cart.restaurant_id != selected.dish.restaurant_id
        ):
            self.saved.pending = PendingAction(
                reference=uuid4(),
                stage=PendingStage.SWITCH,
                cart=self.cart,
                total_paise=self.cart.total_paise,
                expires_at=utc_now() + timedelta(minutes=5),
                switch_candidate=selected,
                switch_quantity=intent.quantity or 1,
                switch_limits=self.saved.constraints,
            )
            if self.original_limits is not None:
                self.saved.constraints = self.original_limits
            await self.prompt()
            return
        await self.persist_limits()
        self.set_cart(
            await self.tools.call(
                "add_to_cart",
                CartSummary,
                dish_id=selected.dish.id,
                quantity=intent.quantity or 1,
                expected_version=self.cart.version if self.cart else 0,
            )
        )
        self.saved.last_dish_id = selected.dish.id
        await self.emit(CartUpdated(cart=self.cart))
        self.result = "Added the selected dish to your cart."
        if intent.checkout_after_add:
            await self.preview()

    async def edit(self, intent: Intent) -> None:
        line = self.line(intent)
        if line is None:
            return
        if intent.kind is IntentKind.REPLACE:
            local_intent = intent.model_copy(
                update={"dish": intent.replacement, "quantity": line.quantity}
            )
            options = await self.candidates(
                local_intent,
                restricted_to=line.dish.restaurant_id,
                less_than=line.dish.spice_level if intent.less_spicy else None,
            )
            options = [item for item in options if item.dish.id != line.dish.id]
            if not options:
                self.ask(
                    "No eligible replacement matches. Which other dish should I look for?",
                    retain=True,
                )
                return
            if len(options) > 1 and intent.replacement and not intent.delegated:
                await self.suggest(options)
                self.ask("Which replacement did you mean?", retain=True)
                return
            dish_id = options[0].dish.id
            operation = "replace_cart_item"
            parameters = {
                "old_dish_id": line.dish.id,
                "new_dish_id": dish_id,
                "quantity": line.quantity,
            }
        else:
            dish_id = line.dish.id
            quantity = intent.quantity
            if intent.kind is IntentKind.INCREASE:
                quantity = line.quantity + (quantity or 1)
            elif intent.kind is IntentKind.DECREASE:
                quantity = line.quantity - (quantity or 1)
            parameters = {"dish_id": dish_id}
            if intent.kind is IntentKind.REMOVE or (quantity is not None and quantity <= 0):
                operation = "remove_from_cart"
            else:
                if quantity is None or quantity > 99:
                    self.ask("What quantity from 1 to 99 should I use?", retain=True)
                    return
                operation = "update_cart_item"
                parameters["quantity"] = quantity
        await self.persist_limits()
        assert self.cart is not None
        self.set_cart(
            await self.tools.call(
                operation,
                CartSummary,
                expected_version=self.cart.version,
                **parameters,
            )
        )
        self.saved.last_dish_id = None if operation == "remove_from_cart" else dish_id
        await self.emit(CartUpdated(cart=self.cart))
        self.result = "Updated your cart."

    async def preview(self) -> None:
        self.clear_pending()
        preview = await self.tools.call("preview_order", PreviewResponse)
        self.set_cart(preview.cart)
        self.protected = self.seal(preview.preview_ref, preview.confirmation_id)
        self.saved.pending = PendingAction(
            reference=preview.preview_ref,
            stage=PendingStage.APPROVE,
            cart=preview.cart,
            total_paise=preview.cart.total_paise,
            expires_at=preview.expires_at,
            requires_extra_confirmation=preview.requires_extra_confirmation,
        )
        await self.emit(
            ApprovalPrompt(
                type="preview_ready",
                action=self.saved.pending,
                revision=self.revision,
            )
        )
        await self.prompt()

    async def prompt(self) -> None:
        pending = self.saved.pending
        assert pending is not None
        amount = money(pending.total_paise)
        if pending.stage is PendingStage.BUDGET:
            self.result = f"Raise the spending limit for this cart to {amount}?"
        elif pending.stage is PendingStage.SWITCH:
            assert pending.switch_candidate is not None
            target = pending.switch_candidate
            source = self.cart_restaurant or "your current restaurant"
            self.result = (
                f"Your cart has items from {source}. Replace them with "
                f"{target.dish.name} from {target.restaurant}, or keep the current cart?"
            )
        elif pending.stage is PendingStage.HIGH_VALUE:
            self.result = f"The total is {amount}, above ₹2,000. Please approve it separately."
        else:
            eta = pending.cart.eta_minutes
            self.result = (
                f"Review the cart. The total is {amount}, with an ETA of {eta} minutes. Approve?"
            )
        await self.emit(
            ApprovalPrompt(
                type="approval_required",
                action=pending,
                revision=self.revision,
            )
        )

    async def budget(self, intent: Intent) -> None:
        if intent.max_total_paise is None:
            self.ask("What new spending limit should I ask you to approve?", retain=True)
            return
        cap = (
            self.cart.constraints.effective_max_total_paise
            if self.cart
            else (self.profile.get("budget_paise"))
        )
        if cap is None or intent.max_total_paise <= cap:
            raise WorkflowFailure("BUDGET_INCREASE_REQUIRED")
        if self.cart is None:
            self.set_cart(
                await self.tools.call(
                    "set_cart_constraints",
                    CartSummary,
                    expected_version=0,
                    max_total_paise=cap,
                )
            )
        assert self.cart is not None
        self.clear_pending()
        self.saved.pending = PendingAction(
            reference=uuid4(),
            stage=PendingStage.BUDGET,
            cart=self.cart,
            total_paise=intent.max_total_paise,
            expires_at=utc_now() + timedelta(minutes=5),
        )
        await self.prompt()

    async def approved(self) -> None:
        action = self.action
        pending = self.saved.pending
        if (
            action is None
            or pending is None
            or (action.reference != pending.reference or action.stage != pending.stage)
        ):
            self.usage.blocked_actions += 1
            raise WorkflowFailure("APPROVAL_REQUIRED")
        if action.decision == "decline":
            self.clear_pending()
            self.result = "Declined. Your cart is available for changes."
            return
        if pending.stage is PendingStage.SWITCH:
            if not self.current_preview(pending) or pending.expires_at <= utc_now():
                self.clear_pending()
                raise WorkflowFailure("STALE_CART")
            assert pending.switch_candidate is not None and pending.switch_quantity is not None
            await self.switch_restaurant(
                pending.switch_candidate.dish.id,
                pending.switch_quantity,
                pending.cart.version,
                pending.switch_limits,
            )
            return
        if pending.stage is PendingStage.BUDGET:
            self.clear_pending()
            if not self.current_preview(pending) or pending.expires_at <= utc_now():
                raise WorkflowFailure("STALE_CART")
            self.set_cart(
                await self.tools.call(
                    "confirm_cart_budget_change",
                    CartSummary,
                    expected_version=pending.cart.version,
                    new_max_total_paise=pending.total_paise,
                    acknowledged=True,
                )
            )
            self.saved.constraints.max_total_paise = pending.total_paise
            await self.emit(CartUpdated(cart=self.cart))
            self.result = "The approved spending limit was applied."
            return
        if not self.current_preview(pending) or pending.expires_at <= utc_now():
            await self.preview()
            return
        if self.protected is None:
            raise WorkflowFailure("APPROVAL_REQUIRED")
        stage = (
            ApprovalStage.HIGH_VALUE
            if pending.stage is PendingStage.HIGH_VALUE
            else (ApprovalStage.APPROVE)
        )
        try:
            await self.record(pending.reference, stage, action.id)
        except WorkflowFailure as exc:
            if exc.code in ("CONFIRMATION_STALE", "CONFIRMATION_EXPIRED"):
                await self.preview()
                return
            raise
        if stage is ApprovalStage.APPROVE and pending.requires_extra_confirmation:
            pending.stage = PendingStage.HIGH_VALUE
            await self.prompt()
            return
        secret = self.open_preview(pending.reference, self.protected)
        try:
            order = await self.tools.call("place_order", OrderResponse, confirmation_id=secret)
        except WorkflowFailure as exc:
            self.clear_pending()
            if exc.code in ("CONFIRMATION_STALE", "CONFIRMATION_EXPIRED"):
                await self.preview()
                return
            if exc.code not in ("CONFIRMATION_CONSUMED", "GENIE_UNCERTAIN"):
                raise
            known_order = await self.recover_order(pending.reference)
            if known_order is None:
                raise
            order = await self.tools.call("track_order", OrderResponse, order_id=str(known_order))
        self.clear_pending()
        self.set_cart(None)
        self.saved.constraints = HardLimits()
        self.saved.last_dish_id = None
        await self.emit(CartUpdated(cart=None))
        await self.show_order(order)

    async def switch_restaurant(
        self,
        dish_id: str,
        quantity: int,
        version: int,
        requested_limits: HardLimits | None = None,
    ) -> None:
        limits = (requested_limits or self.saved.constraints).model_dump(
            mode="json", exclude_none=True
        )
        limits = {key: value for key, value in limits.items() if value != []}
        assert self.cart is not None
        cap = self.cart.constraints.effective_max_total_paise
        if cap is not None and limits.get("max_total_paise", 0) > cap:
            limits["max_total_paise"] = cap
        self.set_cart(
            await self.tools.call(
                "replace_cart_restaurant",
                CartSummary,
                dish_id=dish_id,
                quantity=quantity,
                expected_version=version,
                acknowledged=True,
                limits=limits or None,
            )
        )
        self.clear_pending()
        self.saved.constraints = HardLimits.model_validate(limits)
        self.saved.last_dish_id = dish_id
        await self.emit(CartUpdated(cart=self.cart))
        self.result = "Replaced the cart with items from the selected restaurant."

    def current_preview(self, pending: PendingAction) -> bool:
        return self.cart is not None and (self.cart.id, self.cart.version) == (
            pending.cart.id,
            pending.cart.version,
        )

    async def show_order(self, order: OrderResponse) -> None:
        self.saved.last_order_id = order.id
        await self.emit(OrderUpdated(order=order))
        self.result = f"Order status: {order.status.value.replace('_', ' ').title()}."


Route = Literal["interpret", "execute", "approve", "finish"]


class GraphState(TypedDict):
    route: Route


async def load(state: GraphState, *, runtime: Runtime[Workflow]) -> GraphState:
    work = runtime.context
    if work.cart_control is not None or work.action is not None or not historical_only(work.text):
        await work.refresh_cart()
    if work.cart_control is not None:
        return {"route": "execute"}
    return {"route": "approve" if work.action is not None else "interpret"}


async def interpret(state: GraphState, *, runtime: Runtime[Workflow]) -> GraphState:
    work = runtime.context
    if approval_phrase(work.text) is not None:
        work.usage.blocked_actions += 1
        raise WorkflowFailure("APPROVAL_REQUIRED")
    without_punctuation = normalized(work.text.replace(",", " ")).rstrip(".!")
    if work.saved.pending and without_punctuation in {
        "no change the quantity",
        "no change quantity",
        "nahi quantity change karo",
        "नहीं मात्रा बदलो",
    }:
        work.clear_pending()
        work.intent = Intent(kind=IntentKind.QUANTITY)
        work.ask("What quantity should I use?", retain=True)
        return {"route": "finish"}
    limits = work.saved.constraints
    work.original_limits = limits
    cart = work.cart.items if work.cart else []
    prior = contextual_search(work)
    context = {
        "profile": work.profile,
        "supported_cuisines": get_args(Cuisine),
        "hard_limits": limits.model_dump(mode="json"),
        "cart": [{"dish": line.dish.name, "quantity": line.quantity} for line in cart[:12]],
        "recommendations": [item.dish.name for item in work.saved.recommendations],
        "displayed_catalog": {
            "dishes": [
                {
                    "id": item.dish.id,
                    "name": item.dish.name,
                    "price_paise": item.dish.unit_price_paise,
                    "spice": item.dish.spice_level,
                    "eta": item.dish.eta_minutes,
                    "rating": item.dish.rating,
                }
                for item in prior.dishes
            ],
            "restaurants": [
                {"id": item.restaurant.id, "name": item.restaurant.name}
                for item in prior.restaurants
            ],
            "last_objective": prior.intent.objective,
            "pairing_main": prior.pairing_main.dish.name if prior.pairing_main else None,
        }
        if prior
        else None,
        "pending_clarification": work.saved.clarification,
        "clarification_intent": (
            work.saved.clarification_intent.model_dump(mode="json", exclude_none=True)
            if work.saved.clarification_intent
            else None
        ),
    }
    try:
        proposal = await work.provider.propose(work.text, context, work.usage)
    except ProviderFailure as exc:
        work.usage.provider_failures += 1
        raise WorkflowFailure(str(exc)) from None
    previous = work.saved.clarification_intent
    if (
        previous
        and proposal.kind == previous.kind
        and (proposal.follows_context or proposal.kind in MUTATING)
    ):
        proposal = Intent.model_validate(
            {
                **previous.model_dump(),
                **proposal.model_dump(exclude_unset=True, exclude_none=True),
            }
        )
    ground_preferences(proposal, work.text)
    ground_objective(proposal, work.text)
    if re.fullmatch(
        r"(?:cart dikhao|(?:cart|order) ka total kitna hai)[.!?]?",
        normalized(work.text),
    ):
        proposal = Intent(kind=IntentKind.CART)
    if selection := displayed_add(work.text):
        proposal = Intent(kind=IntentKind.ADD, option=selection[0], quantity=selection[1])
    if vague_food_request(work.text) and previous is None:
        work.ask("What kind of food would you like, or is there a budget I should use?")
        return {"route": "finish"}
    if not explicit_edit(work.text) and proposal.objective == "dish":
        described = descriptive_dish(work.text, proposal.dish)
        if described and (
            proposal.kind in MUTATING
            or (
                described[1] is not None
                and proposal.kind in {IntentKind.DISCOVER, IntentKind.GENERAL}
            )
        ):
            proposal.kind = IntentKind.DISCOVER
            proposal.dish, proposal.quantity = described
            proposal.checkout_after_add = False
    if previous and previous.objective == "advice" and previous.advice_goal == "avoid":
        answer = normalized(work.text).strip(".!?")
        criterion = {
            "allergens": "allergen",
            "diet": "diet",
            "spice": "spice",
            "price": "price",
            "budget": "price",
            "delivery time": "eta",
        }.get(answer)
        if criterion:
            proposal = Intent(
                kind=IntentKind.DISCOVER,
                objective="advice",
                advice_goal="avoid",
                criterion=Intent.model_validate(
                    {"kind": "discover", "criterion": criterion}
                ).criterion,
            )
    if proposal.objective != "dish" and not explicit_edit(work.text):
        proposal.kind = IntentKind.DISCOVER
    if proposal.kind is IntentKind.REPLACE and re.search(
        r"\b(?:something|anything|another dish|a dish) (?:that(?:'s| is) )?less spicy\b"
        r"|\bkuch kam (?:teekha|tikha|spicy)\b",
        normalized(work.text),
    ):
        proposal.replacement = None
        proposal.delegated = proposal.less_spicy = True
        if not re.search(r"\b(?:spice level|spice rating)\b|[0-5]\s*/\s*5", work.text, re.I):
            proposal.min_spice = proposal.max_spice = None
    spice = (
        spice_range(work.text)
        if proposal.kind is not IntentKind.REPLACE and proposal.objective != "refine"
        else None
    )
    if spice:
        proposal.min_spice, proposal.max_spice = spice
    if proposal.kind in MUTATING and not explicit_edit(work.text):
        if spice or proposal.preferences or proposal.meal:
            proposal = proposal.model_copy(
                update={
                    "kind": IntentKind.DISCOVER,
                    "quantity": None,
                    "option": None,
                    "checkout_after_add": False,
                }
            )
        elif not (previous and previous.kind == proposal.kind and proposal.follows_context):
            work.usage.blocked_actions += 1
            work.ask("Which cart change would you like me to make?")
            return {"route": "finish"}
    if proposal.kind is IntentKind.GENERAL and (spice or proposal.preferences or proposal.meal):
        proposal.kind = IntentKind.DISCOVER
    if proposal.kind is IntentKind.ADD and explicit_order(work.text):
        proposal.checkout_after_add = True
    if proposal.kind is not IntentKind.BUDGET:
        proposal.max_total_paise = lower_limit(
            proposal.max_total_paise,
            literal_spending_cap(work.text),
        )
    work.intent = proposal
    work.saved.intent = proposal
    work.saved.search = None
    work.saved.clarification = work.saved.clarification_intent = None
    if proposal.city:
        try:
            city = canonical_city(proposal.city)
        except ValueError:
            raise WorkflowFailure("CITY_MISMATCH") from None
        if city != work.profile.get("city"):
            raise WorkflowFailure("CITY_MISMATCH")
    try:
        previous_search = work.saved.discovery_limits
        if proposal.objective == "refine" and prior:
            work.merge_limits(
                Intent(
                    kind=IntentKind.DISCOVER,
                    **prior.limits.model_dump(exclude={"exclude_allergens"}),
                    allergens=prior.limits.exclude_allergens,
                )
            )
        previous_choice = (
            proposal.option is not None
            or (
                bool(proposal.restaurant)
                and normalized(proposal.restaurant or "")
                == normalized(work.saved.discovery_restaurant or "")
            )
            or (
                bool(proposal.dish)
                and any(
                    normalized(proposal.dish or "") == normalized(item.dish.name)
                    for item in work.saved.recommendations
                )
            )
        )
        if proposal.kind is IntentKind.ADD and previous_search and previous_choice:
            work.merge_limits(
                Intent(
                    kind=IntentKind.ADD,
                    **previous_search.model_dump(exclude={"exclude_allergens"}),
                    allergens=previous_search.exclude_allergens,
                )
            )
        work.merge_limits(proposal)
    except WorkflowFailure as exc:
        work.saved.constraints = limits
        work.ask(exc.message, retain=True)
        return {"route": "finish"}
    if proposal.kind is IntentKind.DISCOVER:
        work.temporary_limits = limits
        temporary_only = any(
            phrase in normalized(work.text)
            for phrase in ("only for this search", "just for this search", "sirf is search")
        )
        work.saved.discovery_limits = None if temporary_only else work.saved.constraints
        work.saved.discovery_restaurant = proposal.restaurant
    elif work.saved.constraints != limits:
        work.clear_pending()
    return {"route": "execute"}


async def execute(state: GraphState, *, runtime: Runtime[Workflow]) -> GraphState:
    work = runtime.context
    if work.cart_control is not None:
        await work.controlled_cart_edit(work.cart_control)
        return {"route": "finish"}
    assert work.intent is not None
    intent = work.intent
    kind = intent.kind
    # A fresh edit intent withdraws any pending approval before the cart is touched.
    if kind in MUTATING or kind is IntentKind.CHECKOUT:
        work.clear_pending()
    if kind is IntentKind.DISCOVER:
        try:
            if intent.objective != "dish":
                await decide_catalog(work, intent)
                return {"route": "finish"}
            choices = await work.discover(intent)
            publish_context(
                work,
                SearchContext(intent=intent, limits=work.saved.constraints, dishes=choices[:5]),
            )
        finally:
            if work.temporary_limits is not None:
                work.saved.constraints = work.temporary_limits
        await work.suggest(choices)
        if intent.restaurant and len({item.dish.restaurant_id for item in choices}) > 1:
            work.ask("Which restaurant from the listed matches did you mean?", retain=True)
        else:
            work.result = summary(
                intent, choices, work.saved.search.arguments[0] if work.saved.search else {}
            )
    elif kind is IntentKind.ADD:
        await work.add(intent)
    elif kind is IntentKind.CLEAR:
        if not re.search(r"\b(clear|empty|reset|khali|khaali)\b|खाली", normalized(work.text)):
            work.ask("Do you want to clear the entire cart?")
        elif work.cart is None:
            work.result = "Your cart is already empty."
        else:
            await work.tools.call("clear_cart", ActiveCart, expected_version=work.cart.version)
            work.saved.constraints = HardLimits()
            work.saved.last_dish_id = None
            work.set_cart(None)
            await work.emit(CartUpdated(cart=None))
            work.result = "Cleared your cart."
    elif kind in MUTATING:
        await work.edit(intent)
    elif kind is IntentKind.CART:
        await work.emit(CartUpdated(cart=work.cart))
        work.result = "Here is your cart." if work.cart else "Your cart is empty."
    elif kind is IntentKind.CHECKOUT:
        if work.cart:
            await work.persist_limits()
        await work.preview()
    elif kind is IntentKind.BUDGET:
        await work.budget(intent)
    elif kind in (IntentKind.TRACK, IntentKind.CANCEL):
        order_id = intent.order_id or work.saved.last_order_id or await work.recover_order(None)
        if order_id is None:
            work.ask("Which order should I look up?")
        elif kind is IntentKind.CANCEL and not re.search(
            r"\b(cancel|radd|rad)\b|रद्द", normalized(work.text)
        ):
            work.ask("Do you want to cancel this order?")
        else:
            name = "track_order" if kind is IntentKind.TRACK else "cancel_order"
            await work.show_order(
                await work.tools.call(name, OrderResponse, order_id=str(order_id))
            )
    elif kind is IntentKind.RESPONSE:
        work.usage.blocked_actions += 1
        work.result = "Use the approval attached to the displayed preview, or describe the change."
    else:
        work.result = "I can find dishes, modify your cart, help with checkout, and track orders."
    return {"route": "finish"}


async def decide_catalog(work: Workflow, intent: Intent) -> None:
    previous = contextual_search(work)
    if intent.objective == "compare" and (names := literal_dish_comparison(work.text)):
        await compare_named_dishes(work, intent, names)
        return
    if intent.objective in {"restaurant", "menu"}:
        await show_restaurants(work, intent, previous)
        return
    if intent.objective == "pair":
        await pair(work, intent, previous)
        return
    items = previous.dishes if previous else work.saved.recommendations
    if intent.objective == "refine":
        if previous is None or not items:
            work.ask("Which previous dishes should I use as the comparison?", retain=True)
            return
        reference = dish_reference(items, intent, work.text)
        anchors = [reference] if reference else items
        if (intent.option or intent.references or intent.dish) and not reference:
            work.ask("Which displayed dish should I use as the comparison?", retain=True)
            return
        ranking = (
            "eta"
            if "faster" in intent.changes
            else (
                "price"
                if "cheaper" in intent.changes
                else "rating"
                if "better_rated" in intent.changes
                else previous.intent.ranking
            )
        )
        preferred_fast = previous.prefer_fast or previous.intent.ranking == "eta"
        if preferred_fast and ranking == "relevance":
            ranking = "eta"
        preferences = [*previous.intent.preferences]
        if "lighter" in intent.changes and "light" not in preferences:
            preferences = [*preferences[:4], "light"]
        query = previous.intent.model_copy(
            update={
                "objective": "refine",
                "changes": intent.changes,
                "ranking": ranking,
                "preferences": preferences,
            }
        )
        retained = previous.relative_limits.model_copy(deep=True)
        if set(intent.changes) & {"milder", "spicier"}:
            retained.min_spice = retained.max_spice = None
        pool = await work.discover(query, expanded=True, relative=retained)
        if re.search(r"without (?:increasing|raising) (?:the )?price", work.text, re.I):
            cap = min(item.dish.unit_price_paise for item in anchors)
            pool = [item for item in pool if item.dish.unit_price_paise <= cap]
        if "lighter" in intent.changes:
            pool = [item for item in pool if item.dish.id not in {old.dish.id for old in anchors}]
        choices, exact = compare_candidates(
            anchors, pool, list(intent.changes), prefer_fast=preferred_fast
        )
        if work.saved.search:
            work.saved.search.selected = [item.dish.id for item in choices]
        if not choices:
            work.result = (
                "I found no compatible improvement for that comparison. "
                "The previous options are still above."
            )
            return
        if exact:
            if "spicier" in intent.changes:
                retained.min_spice = min(item.dish.spice_level for item in choices)
            if "milder" in intent.changes:
                retained.max_spice = max(item.dish.spice_level for item in choices)
            if "faster" in intent.changes:
                retained.max_eta_minutes = max(
                    (
                        item.dish.eta_minutes
                        for item in choices
                        if item.dish.eta_minutes is not None
                    ),
                    default=None,
                )
            if "cheaper" in intent.changes:
                retained.max_total_paise = max(item.dish.unit_price_paise for item in choices)
        await work.suggest(choices)
        publish_context(
            work,
            SearchContext(
                intent=query,
                limits=work.saved.constraints,
                dishes=choices,
                prefer_fast=preferred_fast or "faster" in intent.changes,
                relative_limits=retained,
            ),
        )
        work.result = (
            "These options improve the requested measures against the previous reference."
            if exact
            and set(intent.changes) & {"spicier", "milder", "faster", "cheaper", "better_rated"}
            else "Here are other compatible choices."
            if exact
            else "I found no option that improves every requested measure. Here are the trade-offs."
        )
        return
    if intent.objective == "compare" and previous and previous.restaurants:
        rows = previous.restaurants
        choice = min(
            rows,
            key=lambda row: (
                {
                    "eta": row.restaurant.min_eta_minutes,
                    "price": row.restaurant.min_price_paise,
                }.get(intent.criterion or "rating", -row.restaurant.rating),
                row.restaurant.id,
            ),
        ).restaurant
        work.result = (
            f"Among the displayed restaurants, I'd pick {choice.name}. It was rated "
            f"{choice.rating:g}/5, with eligible options from {money(choice.min_price_paise)} "
            f"and its fastest eligible estimate at {choice.min_eta_minutes} minutes."
        )
        return
    if intent.objective == "value" and not (intent.follows_context and items):
        query = intent.model_copy(update={"ranking": "price"})
        items = await work.discover(query, expanded=True)
        if items:
            displayed = items[:5]
            winner = value_pick(displayed)
            displayed = [
                row.model_copy(
                    update={
                        "reason": (
                            "Lowest price per rating point among the displayed options"
                            if row.dish.id == winner.dish.id
                            else "Among the lower-priced eligible options"
                        )
                    }
                )
                for row in displayed
            ]
            await work.suggest(displayed)
            publish_context(
                work, SearchContext(intent=intent, limits=work.saved.constraints, dishes=displayed)
            )
            items = displayed
    advise(work, intent, previous, items)


async def approve(state: GraphState, *, runtime: Runtime[Workflow]) -> GraphState:
    await runtime.context.approved()
    return {"route": "finish"}


def route(state: GraphState) -> Route:
    return state["route"]


builder = StateGraph(GraphState, context_schema=Workflow)
builder.add_node("load", load)
builder.add_node("interpret", interpret)
builder.add_node("execute", execute)
builder.add_node("approve", approve)
builder.add_edge(START, "load")
builder.add_conditional_edges(
    "load",
    route,
    {"interpret": "interpret", "approve": "approve", "execute": "execute"},
)
builder.add_conditional_edges("interpret", route, {"execute": "execute", "finish": END})
builder.add_edge("execute", END)
builder.add_edge("approve", END)
GRAPH = builder.compile()


async def run_graph(work: Workflow) -> None:
    with tracing_context(enabled=False):
        await GRAPH.ainvoke({"route": "interpret"}, context=work, config={"recursion_limit": 6})
