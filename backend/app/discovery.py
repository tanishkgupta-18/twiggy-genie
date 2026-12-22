"""Read-only catalog use cases with same-dish filter intersections."""

from typing import TypeVar
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.carts import CartService, effective_cart_budget
from app.commerce_policy import (
    CommerceError,
    DeliveryPolicy,
    Travel,
    delivery_location,
    dish_issue,
    dish_summary,
    load_profile,
    lower_limit,
    restaurant_summary,
    strongest_diet,
    within_spice,
)
from app.commerce_schemas import (
    MenuFilters,
    MenuResult,
    RestaurantMatch,
    SearchFilters,
    SearchResult,
)
from app.models import Dish, Profile, Restaurant

T = TypeVar("T")


def page(rows: list[T], filters: MenuFilters) -> tuple[list[T], str | None]:
    offset = int(filters.cursor or "0")
    end = offset + filters.limit
    return rows[offset:end], str(end) if end < len(rows) else None


def eligible(dish: Dish, profile: Profile, filters: MenuFilters, travel: Travel) -> bool:
    return (
        dish_issue(
            dish,
            strongest_diet(profile.diet, filters.diet),
            set(profile.allergens).union(filters.exclude_allergens),
        )
        is None
        and within_spice(dish.spice_level, filters.min_spice, filters.max_spice)
        and (filters.max_price is None or dish.price_paise <= filters.max_price * 100)
        and (
            filters.max_eta_minutes is None
            or dish.prep_minutes + travel.minutes <= filters.max_eta_minutes
        )
    )


def search_restaurants(
    db: Session,
    owner: UUID,
    filters: SearchFilters,
    delivery: DeliveryPolicy,
    *,
    use_active_cart_budget: bool = False,
) -> SearchResult:
    profile = load_profile(db, owner)
    city = filters.city or profile.city
    if city is None:
        raise CommerceError(422, "CITY_REQUIRED", "Choose a city before searching")
    location = delivery_location(db, profile, city)
    if location is None:
        return SearchResult(restaurants=[], next_cursor=None, service_clock=delivery.clock_mode)

    local_time = delivery.local_time()
    request_cap = (
        filters.budget * 100 - int(filters.strict_budget) if filters.budget is not None else None
    )
    budget = lower_limit(profile.budget_paise, request_cap)
    if use_active_cart_budget:
        # An approved cart override is a durable, owner-scoped fact.
        cart = CartService(db, owner, delivery).active_cart()
        if cart is not None:
            budget = lower_limit(effective_cart_budget(profile, cart), request_cap)
    query = (
        select(Restaurant, Dish)
        .join(Dish, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == city, Dish.orderable.is_(True))
        .order_by(
            Restaurant.rating.desc(), Restaurant.id, Dish.price_paise, Dish.prep_minutes, Dish.id
        )
    )
    if filters.cuisine:
        query = query.where(func.lower(Restaurant.cuisine) == filters.cuisine.lower())
    if filters.restaurant_name:
        query = query.where(Restaurant.name.icontains(filters.restaurant_name, autoescape=True))
    if filters.dish_name:
        query = query.where(Dish.name.icontains(filters.dish_name, autoescape=True))
    if filters.query:
        query = query.where(
            or_(
                Restaurant.name.icontains(filters.query, autoescape=True),
                Dish.name.icontains(filters.query, autoescape=True),
            )
        )
    if filters.min_rating is not None:
        query = query.where(Restaurant.rating >= filters.min_rating)
    if budget is not None:
        query = query.where(Dish.price_paise * filters.quantity <= budget)

    candidates: dict[str, tuple[Restaurant, Travel, list[Dish]]] = {}
    for restaurant, dish in db.execute(query):
        if restaurant.id not in candidates:
            candidates[restaurant.id] = (restaurant, delivery.travel(restaurant, location), [])
        _, travel, dishes = candidates[restaurant.id]
        if eligible(dish, profile, filters, travel):
            dishes.append(dish)

    matches = []
    for restaurant, travel, dishes in candidates.values():
        summary = restaurant_summary(restaurant, local_time)
        if not dishes or (filters.open_only and not summary.is_open):
            continue
        matches.append(
            RestaurantMatch(
                **summary.model_dump(),
                eligible_dishes=[dish_summary(dish, travel) for dish in dishes[:5]],
                matched_dish_count=len(dishes),
                min_price_paise=min(dish.price_paise for dish in dishes),
                min_eta_minutes=min(dish.prep_minutes for dish in dishes) + travel.minutes,
            )
        )
    rows, cursor = page(matches, filters)
    return SearchResult(restaurants=rows, next_cursor=cursor, service_clock=delivery.clock_mode)


def get_menu(
    db: Session,
    owner: UUID,
    restaurant_id: str,
    filters: MenuFilters,
    delivery: DeliveryPolicy,
) -> MenuResult:
    profile = load_profile(db, owner)
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise CommerceError(404, "RESTAURANT_NOT_FOUND", "Restaurant not found")
    location = delivery_location(db, profile, restaurant.city)
    if location is None:
        raise CommerceError(503, "LOCATION_UNAVAILABLE", "Delivery estimate unavailable")
    travel = delivery.travel(restaurant, location)
    query = (
        select(Dish)
        .where(Dish.restaurant_id == restaurant_id, Dish.orderable.is_(True))
        .order_by(Dish.price_paise, Dish.prep_minutes, Dish.id)
    )
    for term in (filters.query, filters.dish_name):
        if term:
            query = query.where(Dish.name.icontains(term, autoescape=True))
    rows, cursor = page(
        [dish for dish in db.scalars(query) if eligible(dish, profile, filters, travel)],
        filters,
    )
    return MenuResult(
        restaurant=restaurant_summary(restaurant, delivery.local_time()),
        dishes=[dish_summary(dish, travel) for dish in rows],
        next_cursor=cursor,
        service_clock=delivery.clock_mode,
    )
