"""Private, bounded preference signals from completed orders."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.account_schemas import RequestModel
from app.accounts import CurrentUser, Db
from app.commerce_schemas import DishMatch
from app.models import Profile, Restaurant
from app.order_models import Order, OrderItem, OrderStatus

router = APIRouter(prefix="/api/profile/personalization")


class Favorite(BaseModel):
    key: str
    name: str
    orders: int
    recent_weight: int


class Preferences(BaseModel):
    enabled: bool
    completed_orders: int = 0
    dishes: list[Favorite] = []
    cuisines: list[Favorite] = []
    restaurants: list[Favorite] = []
    typical_spend_paise: tuple[int, int] | None = None
    spice_level: int | None = None

    def score(self, row: DishMatch) -> int:
        dish = next((f.recent_weight for f in self.dishes if f.key == row.dish.id), 0)
        restaurant = next(
            (f.recent_weight for f in self.restaurants if f.key == row.restaurant.id), 0
        )
        cuisine = next(
            (f.recent_weight for f in self.cuisines if f.key == row.restaurant.cuisine), 0
        )
        spice = int(self.spice_level is not None and row.dish.spice_level == self.spice_level)
        spend = self.typical_spend_paise
        price = int(spend is not None and spend[0] <= row.dish.unit_price_paise <= spend[1])
        return min(dish, 6) * 8 + min(restaurant, 6) * 4 + min(cuisine, 6) * 3 + spice + price


class PersonalizationPatch(RequestModel):
    enabled: StrictBool


def summarized(rows: list[tuple[str, str, int]]) -> list[Favorite]:
    counts = Counter(key for key, _, _ in rows)
    weights: Counter[str] = Counter()
    names: dict[str, str] = {}
    for key, name, weight in rows:
        names.setdefault(key, name)
        weights[key] += weight
    keys = sorted(counts, key=lambda key: (-weights[key], -counts[key], names[key], key))[:5]
    return [
        Favorite(key=key, name=names[key], orders=counts[key], recent_weight=weights[key])
        for key in keys
    ]


def learn(db: Session, profile: Profile, now: datetime | None = None) -> Preferences:
    if not profile.personalization_enabled:
        return Preferences(enabled=False)
    now = now or datetime.now(UTC)
    since = max(
        now - timedelta(days=180),
        profile.personalization_reset_at or datetime.min.replace(tzinfo=UTC),
    )
    orders = db.execute(
        select(Order, Restaurant.cuisine)
        .join(Restaurant, Order.restaurant_id == Restaurant.id)
        .where(
            Order.user_id == profile.user_id,
            Order.status == OrderStatus.DELIVERED,
            Order.placed_at > since,
        )
        .order_by(Order.placed_at.desc(), Order.id.desc())
        .limit(30)
    ).all()
    if not orders:
        return Preferences(enabled=True)
    weights = {
        order.id: 2 if now - order.placed_at <= timedelta(days=30) else 1 for order, _ in orders
    }
    items = db.scalars(
        select(OrderItem).where(OrderItem.order_id.in_(weights)).order_by(OrderItem.dish_id)
    ).all()
    spice: Counter[int] = Counter()
    for item in items:
        level = item.catalog_labels.get("spice_level")
        if type(level) is int and 0 <= level <= 5:
            spice[level] += weights[item.order_id]
    prices = sorted(order.total_paise for order, _ in orders)
    return Preferences(
        enabled=True,
        completed_orders=len(orders),
        dishes=summarized([(i.dish_id, i.name, weights[i.order_id]) for i in items]),
        cuisines=summarized([(c, c, weights[o.id]) for o, c in orders]),
        restaurants=summarized(
            [(o.restaurant_id, o.restaurant_name, weights[o.id]) for o, _ in orders]
        ),
        typical_spend_paise=(prices[(len(prices) - 1) // 4], prices[3 * len(prices) // 4]),
        spice_level=min(spice, key=lambda level: (-spice[level], level)) if spice else None,
    )


def profile_for(db: Session, owner: UUID, *, lock: bool = False) -> Profile:
    profile = db.get(Profile, owner, with_for_update=lock)
    if profile is None:
        raise HTTPException(404, "Profile unavailable")
    return profile


@router.get("")
def view_preferences(user: CurrentUser, db: Db) -> Preferences:
    return learn(db, profile_for(db, user.id))


@router.patch("")
def change_preferences(body: PersonalizationPatch, user: CurrentUser, db: Db) -> Preferences:
    profile = profile_for(db, user.id, lock=True)
    profile.personalization_enabled = body.enabled
    result = learn(db, profile)
    db.commit()
    return result


@router.post("/reset")
def reset_preferences(user: CurrentUser, db: Db) -> Preferences:
    profile = profile_for(db, user.id, lock=True)
    profile.personalization_reset_at = datetime.now(UTC)
    enabled = profile.personalization_enabled
    db.commit()
    return Preferences(enabled=enabled)
