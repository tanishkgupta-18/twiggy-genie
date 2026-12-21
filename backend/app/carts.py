"""Owner-scoped, transactional cart use cases shared across the API adapters."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.commerce_policy import (
    CommerceError,
    DeliveryPolicy,
    delivery_location,
    dish_issue,
    dish_summary,
    load_profile,
    lower_limit,
    restaurant_open,
    strongest_diet,
    within_spice,
)
from app.commerce_schemas import (
    ActiveCart,
    AddItem,
    CartConstraints,
    CartLine,
    CartSummary,
    CommerceIssue,
    ConstraintPatch,
    QuantityTarget,
    ReplaceItem,
    SetQuantity,
)
from app.models import Cart, CartItem, CartQuantityTarget, Dish, Profile, Restaurant


class CartService:
    def __init__(self, db: Session, owner: UUID, delivery: DeliveryPolicy) -> None:
        self.db = db
        self.owner = owner
        self.delivery = delivery

    def _active_cart(self, *, lock: bool = False) -> Cart | None:
        stmt = select(Cart).where(Cart.user_id == self.owner, Cart.status == "ACTIVE")
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(stmt)

    @contextmanager
    def _edit(
        self,
        expected_version: int | None,
        *,
        create: bool = False,
    ) -> Iterator[tuple[Profile, Cart, bool]]:
        try:
            # Lock even when the user has no cart. Initial adds and profile
            # changes must serialize with edits to an already active cart.
            profile = load_profile(self.db, self.owner, lock="write")
            cart = self._active_cart(lock=True)
            last_version = (
                cart.version
                if cart is not None
                else self.db.scalar(
                    select(func.max(Cart.version)).where(Cart.user_id == self.owner)
                )
            )
            current_version = cart.version if cart is not None else None
            if expected_version is not None and not (
                expected_version == current_version
                or (expected_version == 0 and last_version is None)
            ):
                raise CommerceError(
                    409,
                    "STALE_CART",
                    "Reload the cart before editing",
                    current_version=current_version,
                )
            created = cart is None
            if cart is None:
                if not create:
                    raise CommerceError(404, "CART_NOT_FOUND", "No active cart")
                cart = Cart(user_id=self.owner, version=(last_version or 0) + 1, allergens=[])
                self.db.add(cart)
                self.db.flush()
            yield profile, cart, created
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def _dish(self, dish_id: str) -> Dish:
        dish = self.db.get(Dish, dish_id)
        if dish is None:
            raise CommerceError(404, "DISH_NOT_FOUND", "Dish not found", dish_id=dish_id)
        return dish

    def _line(self, cart: Cart, dish_id: str) -> CartItem:
        line = self.db.get(CartItem, (cart.id, dish_id))
        if line is None:
            raise CommerceError(404, "CART_ITEM_NOT_FOUND", "Dish is not in the active cart")
        return line

    def _bind_restaurant(self, cart: Cart, dish: Dish) -> None:
        if cart.restaurant_id is not None and cart.restaurant_id != dish.restaurant_id:
            raise CommerceError(
                409,
                "CART_RESTAURANT_MISMATCH",
                "Clear the cart before switching restaurants",
                current_restaurant_id=cart.restaurant_id,
                requested_restaurant_id=dish.restaurant_id,
            )
        if cart.restaurant_id is None:
            cart.restaurant_id = dish.restaurant_id
            self.db.flush()

    def _add_quantity(self, cart: Cart, dish: Dish, quantity: int) -> None:
        self._bind_restaurant(cart, dish)
        line = self.db.get(CartItem, (cart.id, dish.id))
        if line is None:
            self.db.add(
                CartItem(
                    cart_id=cart.id,
                    dish_id=dish.id,
                    restaurant_id=dish.restaurant_id,
                    quantity=quantity,
                )
            )
        elif line.quantity + quantity <= 99:
            line.quantity += quantity
        else:
            raise CommerceError(
                422, "QUANTITY_LIMIT", "A cart item cannot exceed 99 units", dish_id=dish.id
            )

    def _finish(
        self,
        profile: Profile,
        cart: Cart,
        *,
        changed: bool,
        created: bool = False,
        validate_contents: bool = False,
    ) -> CartSummary:
        if changed and not created:
            cart.version += 1
        self.db.flush()
        summary = self._summary(profile, cart)
        if validate_contents:
            for issue in summary.warnings:
                if issue.code != "QUANTITY_TARGET_PENDING":
                    raise CommerceError(422, issue.code, issue.message, **issue.details)
        return summary

    def view(self) -> ActiveCart:
        # The shared owner lock keeps multi-query summaries consistent with writes.
        profile = load_profile(self.db, self.owner, lock="read")
        cart = self._active_cart()
        return ActiveCart(cart=self._summary(profile, cart) if cart is not None else None)

    def add(self, command: AddItem) -> CartSummary:
        with self._edit(command.expected_version, create=True) as (profile, cart, created):
            self._add_quantity(cart, self._dish(command.dish_id), command.quantity)
            return self._finish(
                profile, cart, changed=True, created=created, validate_contents=True
            )

    def set_quantity(self, dish_id: str, command: SetQuantity) -> CartSummary:
        with self._edit(command.expected_version) as (profile, cart, _):
            line = self._line(cart, dish_id)
            previous = line.quantity
            line.quantity = command.quantity
            return self._finish(
                profile,
                cart,
                changed=command.quantity != previous,
                validate_contents=command.quantity > previous,
            )

    def remove(self, dish_id: str, expected_version: int | None = None) -> CartSummary:
        with self._edit(expected_version) as (profile, cart, _):
            self.db.delete(self._line(cart, dish_id))
            return self._finish(profile, cart, changed=True)

    def replace(self, command: ReplaceItem) -> CartSummary:
        with self._edit(command.expected_version) as (profile, cart, _):
            old = self._line(cart, command.old_dish_id)
            if command.old_dish_id == command.new_dish_id:
                # The quantity endpoint distinguishes reductions from replacements.
                raise CommerceError(
                    422, "SAME_DISH", "Use the quantity operation for the same dish"
                )
            dish = self._dish(command.new_dish_id)
            self._add_quantity(cart, dish, command.quantity)
            self.db.delete(old)
            return self._finish(profile, cart, changed=True, validate_contents=True)

    def clear(self, expected_version: int | None = None) -> ActiveCart:
        with self._edit(expected_version) as (_, cart, _):
            cart.status = "ABANDONED"
            cart.version += 1
            return ActiveCart(cart=None)

    def set_constraints(self, command: ConstraintPatch) -> CartSummary:
        with self._edit(command.expected_version, create=True) as (profile, cart, created):
            cap = lower_limit(cart.max_total_paise, profile.budget_paise)
            if (
                command.max_total_paise is not None
                and cap is not None
                and command.max_total_paise > cap
            ):
                raise CommerceError(
                    409,
                    "BUDGET_CHANGE_REQUIRED",
                    "Raising the cart ceiling requires explicit budget approval",
                    effective_max_total_paise=cap,
                    current_version=cart.version if not created else None,
                )
            cart.max_total_paise = lower_limit(cart.max_total_paise, command.max_total_paise)
            cart.diet = strongest_diet(cart.diet, command.diet)
            cart.allergens = sorted(set(cart.allergens).union(command.exclude_allergens))
            cart.max_eta_minutes = lower_limit(cart.max_eta_minutes, command.max_eta_minutes)
            if command.min_spice is not None:
                cart.min_spice = max(cart.min_spice or 0, command.min_spice)
            cart.max_spice = lower_limit(cart.max_spice, command.max_spice)
            if (
                cart.min_spice is not None
                and cart.max_spice is not None
                and cart.min_spice > cart.max_spice
            ):
                raise CommerceError(422, "SPICE_CONFLICT", "Minimum spice exceeds the cart maximum")
            updated = self.db.is_modified(cart)
            for requested in command.quantity_targets:
                dish = self._dish(requested.dish_id)
                self._bind_restaurant(cart, dish)
                target = self.db.get(CartQuantityTarget, (cart.id, dish.id))
                if target is None:
                    self.db.add(
                        CartQuantityTarget(
                            cart_id=cart.id,
                            dish_id=dish.id,
                            restaurant_id=dish.restaurant_id,
                            quantity=requested.quantity,
                        )
                    )
                    updated = True
                elif target.quantity != requested.quantity:
                    target.quantity = requested.quantity
                    updated = True
            return self._finish(profile, cart, changed=updated, created=created)

    def _summary(self, profile: Profile, cart: Cart) -> CartSummary:
        rows = self.db.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.dish_id)
        ).all()
        targets = [
            QuantityTarget(dish_id=row.dish_id, quantity=row.quantity)
            for row in self.db.scalars(
                select(CartQuantityTarget)
                .where(CartQuantityTarget.cart_id == cart.id)
                .order_by(CartQuantityTarget.dish_id)
            )
        ]
        cap = lower_limit(profile.budget_paise, cart.max_total_paise)
        constraints = CartConstraints(
            max_total_paise=cart.max_total_paise,
            effective_max_total_paise=cap,
            diet=cart.diet,
            exclude_allergens=cart.allergens,
            max_eta_minutes=cart.max_eta_minutes,
            min_spice=cart.min_spice,
            max_spice=cart.max_spice,
            quantity_targets=targets,
        )
        restaurant = self.db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
        warnings: list[CommerceIssue] = []
        travel = None
        if restaurant is not None and rows:
            if restaurant.city != profile.city:
                warnings.append(
                    CommerceIssue(
                        code="CART_CITY_MISMATCH" if profile.city else "CITY_REQUIRED",
                        message="Cart restaurant must match the delivery city in your profile",
                    )
                )
            else:
                location = delivery_location(self.db, profile, restaurant.city)
                if location is not None:
                    travel = self.delivery.travel(restaurant, location)
            if not restaurant_open(restaurant, self.delivery.local_time()):
                warnings.append(
                    CommerceIssue(code="RESTAURANT_CLOSED", message="Restaurant is closed")
                )

        items = [
            CartLine(
                dish=dish_summary(dish, travel),
                quantity=line.quantity,
                line_total_paise=line.quantity * dish.price_paise,
            )
            for line, dish in rows
        ]
        total = sum(line.line_total_paise for line in items)
        eta = (
            max(dish.prep_minutes for _, dish in rows) + travel.minutes
            if travel is not None and rows
            else None
        )
        diet = strongest_diet(profile.diet, cart.diet)
        exclusions = set(profile.allergens).union(cart.allergens)
        for _, dish in rows:
            issue = dish_issue(dish, diet, exclusions)
            if issue is not None:
                warnings.append(issue)
            if not within_spice(dish.spice_level, cart.min_spice, cart.max_spice):
                warnings.append(
                    CommerceIssue(
                        code="SPICE_LIMIT",
                        message="Dish exceeds the cart's spice limits",
                        details={"dish_id": dish.id},
                    )
                )
        if cap is not None and total > cap:
            warnings.append(
                CommerceIssue(
                    code="BUDGET_LIMIT",
                    message="Cart total exceeds the applicable ceiling",
                    details={"total_paise": total, "max_total_paise": cap},
                )
            )
        if cart.max_eta_minutes is not None and eta is not None and eta > cart.max_eta_minutes:
            warnings.append(
                CommerceIssue(
                    code="ETA_LIMIT",
                    message="Estimated delivery exceeds the cart's time limit",
                    details={"eta_minutes": eta, "max_eta_minutes": cart.max_eta_minutes},
                )
            )
        quantities = {line.dish.id: line.quantity for line in items}
        for target in targets:
            quantity = quantities.get(target.dish_id, 0)
            if quantity != target.quantity:
                warnings.append(
                    CommerceIssue(
                        code="QUANTITY_TARGET_PENDING"
                        if quantity < target.quantity
                        else "QUANTITY_TARGET_EXCEEDED",
                        message="Cart quantity does not match the saved target",
                        details={
                            "dish_id": target.dish_id,
                            "quantity": quantity,
                            "target_quantity": target.quantity,
                        },
                    )
                )
        return CartSummary(
            id=cart.id,
            version=cart.version,
            restaurant_id=cart.restaurant_id,
            items=items,
            total_paise=total,
            eta_minutes=eta,
            eta_is_estimated=bool(travel and travel.approximate_location),
            service_clock=self.delivery.clock_mode,
            constraints=constraints,
            warnings=warnings,
        )
