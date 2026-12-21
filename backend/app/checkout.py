"""Preview, budget approval, and atomic placement on the shared commerce rules."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.carts import CartService, effective_cart_budget
from app.commerce_policy import (
    CommerceError,
    DeliveryPolicy,
    load_profile,
    restaurant_open,
    utc_now,
)
from app.commerce_schemas import CartSummary
from app.config import Settings
from app.models import Cart, Profile, Restaurant
from app.order_lifecycle import make_schedule, order_responses
from app.order_models import (
    HIGH_VALUE_PAISE,
    ApprovalEvent,
    ApprovalStage,
    BudgetApproval,
    CheckoutChannel,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatus,
    OrderStatusEvent,
)
from app.order_schemas import (
    ApprovalResponse,
    BudgetConfirmation,
    CatalogLabels,
    CheckoutApproval,
    CheckoutSnapshot,
    DeliverySnapshot,
    OrderLineSnapshot,
    OrderResponse,
    PreviewResponse,
)

CONFIRMATION_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")


def _digest(confirmation_id: str) -> str:
    return sha256(confirmation_id.encode("ascii")).hexdigest()


class CheckoutService:
    def __init__(
        self,
        db: Session,
        owner: UUID,
        settings: Settings,
        *,
        clock: Callable[[], datetime] = utc_now,
        delivery: DeliveryPolicy | None = None,
    ) -> None:
        self.db = db
        self.owner = owner
        self.settings = settings
        self.clock = clock
        self.carts = CartService(
            db, owner, delivery if delivery is not None else DeliveryPolicy(settings, clock)
        )

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        try:
            yield
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def _locked_cart(self) -> tuple[Profile, Cart | None]:
        profile = load_profile(self.db, self.owner, lock="write")
        return profile, self.carts.active_cart(lock=True)

    def _invalidate_previews(self, cart: Cart, now: datetime) -> None:
        self.db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.cart_id == cart.id,
                OrderConfirmation.user_id == self.owner,
                OrderConfirmation.consumed_at.is_(None),
                OrderConfirmation.invalidated_at.is_(None),
            )
            .values(invalidated_at=now)
        )

    def approve_budget(self, command: BudgetConfirmation) -> CartSummary:
        with self._transaction():
            profile, cart = self._locked_cart()
            if (
                cart is None
                or cart.id != command.cart_id
                or cart.version != command.expected_version
            ):
                raise CommerceError(
                    409, "STALE_CART", "Review the current cart before approving a budget"
                )
            self._require_new_action(command.action_id)
            current = effective_cart_budget(profile, cart)
            if current is None or command.new_max_total_paise <= current:
                raise CommerceError(
                    422, "BUDGET_INCREASE_REQUIRED", "Approval requires a higher finite ceiling"
                )
            now = self.clock()
            self.db.add(
                BudgetApproval(
                    user_id=self.owner,
                    action_id=command.action_id,
                    cart_id=cart.id,
                    cart_version=cart.version,
                    profile_revision=profile.revision,
                    previous_max_paise=current,
                    new_max_paise=command.new_max_total_paise,
                    approved_at=now,
                )
            )
            cart.max_total_paise = command.new_max_total_paise
            if (
                profile.budget_paise is not None
                and command.new_max_total_paise > profile.budget_paise
            ):
                cart.budget_override_paise = command.new_max_total_paise
                cart.budget_override_profile_revision = profile.revision
            else:
                cart.budget_override_paise = None
                cart.budget_override_profile_revision = None
            cart.version += 1
            self._invalidate_previews(cart, now)
            self.db.flush()
            return self.carts.summary(profile, cart)

    def _priced_snapshot(
        self, profile: Profile, cart: Cart
    ) -> tuple[CartSummary, CheckoutSnapshot]:
        current = self.carts.summary(profile, cart, lock_catalog=True)
        if not current.items:
            raise CommerceError(422, "EMPTY_CART", "Add an item before checkout")
        for issue in current.warnings:
            raise CommerceError(422, issue.code, issue.message, **issue.details)
        restaurant = self.db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
        if restaurant is None or profile.city is None or current.eta_minutes is None:
            raise CommerceError(
                422, "DELIVERY_UNAVAILABLE", "Cannot determine restaurant or delivery ETA"
            )
        return current, CheckoutSnapshot(
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            delivery=DeliverySnapshot(
                city=profile.city, address=profile.address, lat=profile.lat, lng=profile.lng
            ),
            items=[
                OrderLineSnapshot(
                    dish_id=line.dish.id,
                    name=line.dish.name,
                    quantity=line.quantity,
                    unit_price_paise=line.dish.unit_price_paise,
                    prep_minutes=line.dish.prep_minutes,
                    line_total_paise=line.line_total_paise,
                    labels=CatalogLabels(
                        veg_type=line.dish.veg_type,
                        jain_friendly=line.dish.jain_friendly,
                        spice_level=line.dish.spice_level,
                        allergens=line.dish.allergens or [],
                    ),
                )
                for line in current.items
            ],
            total_paise=current.total_paise,
            eta_minutes=current.eta_minutes,
            eta_is_estimated=current.eta_is_estimated,
        )

    def preview(self, *, channel: CheckoutChannel = CheckoutChannel.WEB) -> PreviewResponse:
        with self._transaction():
            profile, cart = self._locked_cart()
            if cart is None:
                raise CommerceError(422, "EMPTY_CART", "Add an item before checkout")
            summary, snapshot = self._priced_snapshot(profile, cart)
            now = self.clock()
            self._invalidate_previews(cart, now)
            raw = token_urlsafe(32)
            confirmation = OrderConfirmation(
                cart_id=cart.id,
                user_id=self.owner,
                digest=_digest(raw),
                channel=channel,
                cart_version=cart.version,
                profile_revision=profile.revision,
                total_paise=snapshot.total_paise,
                snapshot=snapshot.model_dump(mode="json"),
                requires_extra_confirmation=snapshot.total_paise > HIGH_VALUE_PAISE,
                created_at=now,
                expires_at=now + timedelta(seconds=self.settings.confirmation_ttl_seconds),
            )
            self.db.add(confirmation)
            self.db.flush()
            return PreviewResponse(
                preview_ref=confirmation.id,
                confirmation_id=raw,
                cart=summary,
                expires_at=confirmation.expires_at,
                requires_extra_confirmation=confirmation.requires_extra_confirmation,
            )

    def _find_confirmation(
        self,
        channel: CheckoutChannel,
        *,
        confirmation_id: str | None = None,
        preview_ref: UUID | None = None,
    ) -> OrderConfirmation:
        query = select(OrderConfirmation).where(
            OrderConfirmation.user_id == self.owner,
            OrderConfirmation.channel == channel,
        )
        if confirmation_id is not None:
            if CONFIRMATION_FORMAT.fullmatch(confirmation_id) is None:
                raise CommerceError(422, "CONFIRMATION_INVALID", "Invalid confirmation ID")
            query = query.where(OrderConfirmation.digest == _digest(confirmation_id))
        else:
            query = query.where(OrderConfirmation.id == preview_ref)
        result = self.db.scalar(query.with_for_update().execution_options(populate_existing=True))
        if result is None:
            raise CommerceError(404, "CONFIRMATION_NOT_FOUND", "Order preview not found")
        return result

    def _require_current(
        self,
        confirmation: OrderConfirmation,
        profile: Profile,
        cart: Cart | None,
        now: datetime,
    ) -> Cart:
        if confirmation.consumed_at is not None:
            raise CommerceError(409, "CONFIRMATION_CONSUMED", "Order preview already used")
        if confirmation.expires_at <= now:
            raise CommerceError(409, "CONFIRMATION_EXPIRED", "Order preview expired")
        if (
            cart is None
            or confirmation.cart_id != cart.id
            or confirmation.cart_version != cart.version
        ):
            raise CommerceError(409, "CONFIRMATION_CART_CHANGED", "The cart changed after preview")
        if confirmation.profile_revision != profile.revision:
            raise CommerceError(
                409, "CONFIRMATION_PROFILE_CHANGED", "The profile changed after preview"
            )
        if confirmation.invalidated_at is not None:
            raise CommerceError(409, "CONFIRMATION_INVALIDATED", "Order preview was replaced")
        return cart

    def _require_new_action(self, action_id: UUID) -> None:
        order_action = self.db.scalar(
            select(ApprovalEvent.action_id).where(
                ApprovalEvent.user_id == self.owner,
                ApprovalEvent.action_id == action_id,
            )
        )
        if (
            order_action is not None
            or self.db.get(BudgetApproval, (self.owner, action_id)) is not None
        ):
            raise CommerceError(409, "APPROVAL_REPLAY", "This approval action was already used")

    def _approval(
        self,
        confirmation: OrderConfirmation,
        stage: ApprovalStage,
        action_id: UUID,
        now: datetime,
    ) -> ApprovalResponse:
        self._require_new_action(action_id)
        if self.db.get(ApprovalEvent, (confirmation.id, stage)) is not None:
            raise CommerceError(409, "APPROVAL_REPLAY", "This approval stage was already completed")
        if stage == ApprovalStage.HIGH_VALUE:
            if not confirmation.requires_extra_confirmation:
                raise CommerceError(
                    422, "HIGH_VALUE_NOT_REQUIRED", "This preview does not need extra approval"
                )
            if (
                confirmation.channel != CheckoutChannel.EXTERNAL
                and self.db.get(ApprovalEvent, (confirmation.id, ApprovalStage.APPROVE)) is None
            ):
                raise CommerceError(
                    409, "APPROVAL_REQUIRED", "Approve the order before the high-value step"
                )
        self.db.add(
            ApprovalEvent(
                confirmation_id=confirmation.id,
                user_id=self.owner,
                stage=stage,
                action_id=action_id,
                approved_at=now,
            )
        )
        return ApprovalResponse(
            preview_ref=confirmation.id,
            stage=stage,
            expires_at=confirmation.expires_at,
            requires_extra_confirmation=confirmation.requires_extra_confirmation,
        )

    def approve(
        self,
        command: CheckoutApproval,
        *,
        channel: CheckoutChannel = CheckoutChannel.WEB,
    ) -> ApprovalResponse:
        if channel == CheckoutChannel.EXTERNAL:
            raise ValueError("External clients use the external attestation interface")
        with self._transaction():
            profile, cart = self._locked_cart()
            confirmation = self._find_confirmation(channel, preview_ref=command.preview_ref)
            now = self.clock()
            self._require_current(confirmation, profile, cart, now)
            return self._approval(confirmation, command.stage, command.action_id, now)

    def acknowledge_external_high_value(
        self,
        confirmation_id: str,
        *,
        acknowledged: bool,
    ) -> ApprovalResponse:
        """Called only by a future adapter after validating an external identity."""
        if acknowledged is not True:
            raise CommerceError(422, "APPROVAL_REQUIRED", "Explicit acknowledgement is required")
        with self._transaction():
            profile, cart = self._locked_cart()
            confirmation = self._find_confirmation(
                CheckoutChannel.EXTERNAL,
                confirmation_id=confirmation_id,
            )
            now = self.clock()
            self._require_current(confirmation, profile, cart, now)
            return self._approval(confirmation, ApprovalStage.HIGH_VALUE, uuid4(), now)

    def place_order(
        self,
        confirmation_id: str,
        *,
        channel: CheckoutChannel = CheckoutChannel.WEB,
    ) -> OrderResponse:
        try:
            with self._transaction():
                profile, active = self._locked_cart()
                confirmation = self._find_confirmation(channel, confirmation_id=confirmation_id)
                now = self.clock()
                cart = self._require_current(confirmation, profile, active, now)
                if (
                    channel != CheckoutChannel.EXTERNAL
                    and self.db.get(
                        ApprovalEvent,
                        (confirmation.id, ApprovalStage.APPROVE),
                    )
                    is None
                ):
                    raise CommerceError(
                        409, "APPROVAL_REQUIRED", "Approve this preview before placing the order"
                    )
                if (
                    confirmation.requires_extra_confirmation
                    and self.db.get(
                        ApprovalEvent,
                        (confirmation.id, ApprovalStage.HIGH_VALUE),
                    )
                    is None
                ):
                    raise CommerceError(
                        409,
                        "HIGH_VALUE_APPROVAL_REQUIRED",
                        "Confirm the high-value order separately",
                    )

                _, current = self._priced_snapshot(profile, cart)
                if (
                    current.total_paise != confirmation.total_paise
                    or current.model_dump(mode="json") != confirmation.snapshot
                ):
                    raise CommerceError(
                        409, "CONFIRMATION_SNAPSHOT_CHANGED", "Order details changed after preview"
                    )
                # Recheck expiration after catalog reads and any lock waits.
                now = self.clock()
                self._require_current(confirmation, profile, cart, now)
                restaurant = self.db.get(Restaurant, current.restaurant_id)
                if restaurant is None or not restaurant_open(
                    restaurant,
                    self.carts.delivery.local_time(now),
                ):
                    raise CommerceError(422, "RESTAURANT_CLOSED", "Restaurant is closed")
                if channel == CheckoutChannel.EXTERNAL:
                    self._approval(confirmation, ApprovalStage.APPROVE, uuid4(), now)
                order = self._create_order(confirmation, current, now)
                confirmation.consumed_at = now
                cart.status = "ORDERED"
                cart.version += 1
                return order_responses(self.db, [order])[0]
        except IntegrityError as error:
            constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            if constraint in {"orders_cart_id_key", "orders_confirmation_id_key"}:
                raise CommerceError(
                    409, "ORDER_ALREADY_PLACED", "Review your order history"
                ) from None
            raise

    def _create_order(
        self,
        confirmation: OrderConfirmation,
        snapshot: CheckoutSnapshot,
        now: datetime,
    ) -> Order:
        schedule = make_schedule(
            self.settings,
            now,
            max(item.prep_minutes for item in snapshot.items),
            snapshot.eta_minutes,
        )
        order = Order(
            id=uuid4(),
            user_id=self.owner,
            cart_id=confirmation.cart_id,
            confirmation_id=confirmation.id,
            restaurant_id=snapshot.restaurant_id,
            restaurant_name=snapshot.restaurant_name,
            delivery=snapshot.delivery.model_dump(mode="json"),
            total_paise=snapshot.total_paise,
            eta_minutes=snapshot.eta_minutes,
            eta_is_estimated=snapshot.eta_is_estimated,
            status=OrderStatus.PLACED,
            simulation_mode=self.settings.order_simulation_mode,
            placed_at=now,
            estimated_delivery_at=now + timedelta(minutes=snapshot.eta_minutes),
            accept_at=schedule.accept_at,
            prepare_at=schedule.prepare_at,
            dispatch_at=schedule.dispatch_at,
            deliver_at=schedule.deliver_at,
            next_transition_at=schedule.accept_at,
        )
        self.db.add(order)
        self.db.flush()
        self.db.add_all(
            [
                OrderItem(
                    order_id=order.id,
                    dish_id=item.dish_id,
                    name=item.name,
                    quantity=item.quantity,
                    unit_price_paise=item.unit_price_paise,
                    prep_minutes=item.prep_minutes,
                    catalog_labels=item.labels.model_dump(mode="json"),
                )
                for item in snapshot.items
            ]
        )
        self.db.add(
            OrderStatusEvent(
                order_id=order.id,
                sequence=0,
                status=OrderStatus.PLACED,
                effective_at=now,
            )
        )
        return order
