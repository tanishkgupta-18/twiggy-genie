"""Shared deterministic eligibility, service clock, and distance calculations."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime, time
from math import asin, ceil, cos, radians, sin, sqrt
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.catalog_types import ALLERGENS, Diet, VegType
from app.commerce_schemas import ClockMode, CommerceIssue, DishSummary, RestaurantSummary
from app.config import Settings
from app.models import Dish, Profile, Restaurant

IST = ZoneInfo("Asia/Kolkata")


class CommerceError(Exception):
    def __init__(self, status: int, code: str, message: str, **details: str | int | None):
        self.status = status
        self.issue = CommerceIssue(code=code, message=message, details=details)
        super().__init__(message)


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Travel:
    minutes: int
    approximate_location: bool


class DeliveryPolicy:
    def __init__(self, settings: Settings, clock: Callable[[], datetime] = utc_now) -> None:
        self.settings = settings
        self.clock = clock

    @property
    def clock_mode(self) -> ClockMode:
        return self.settings.catalog_service_clock

    def local_time(self, at: datetime | None = None) -> time:
        if self.clock_mode == "simulation":
            value = self.settings.catalog_simulated_local_time
            if value is None:
                raise ValueError("A simulation time must be configured")
            return value
        return (at if at is not None else self.clock()).astimezone(IST).time()

    def travel(self, restaurant: Restaurant, location: Location) -> Travel:
        distance = haversine_km(location.lat, location.lng, restaurant.lat, restaurant.lng)
        minutes = max(
            self.settings.min_travel_minutes,
            ceil(distance * 60 / self.settings.delivery_speed_kmh),
        )
        return Travel(minutes, location.approximate)


@dataclass(frozen=True)
class Location:
    lat: float
    lng: float
    approximate: bool


def delivery_location(db: Session, profile: Profile, city: str) -> Location | None:
    if profile.city == city and profile.lat is not None and profile.lng is not None:
        return Location(profile.lat, profile.lng, False)
    lat, lng = db.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == city)
    ).one()
    return Location(float(lat), float(lng), True) if lat is not None and lng is not None else None


def haversine_km(lat_a: float, lng_a: float, lat_b: float, lng_b: float) -> float:
    a_lat, b_lat = radians(lat_a), radians(lat_b)
    delta_lat = b_lat - a_lat
    delta_lng = radians(lng_b - lng_a)
    term = sin(delta_lat / 2) ** 2 + cos(a_lat) * cos(b_lat) * sin(delta_lng / 2) ** 2
    return 6371 * 2 * asin(sqrt(min(1.0, max(0.0, term))))


def restaurant_open(restaurant: Restaurant, local_time: time) -> bool:
    if not restaurant.is_open:
        return False
    start, end = restaurant.opens_at, restaurant.closes_at
    if start < end:
        return start <= local_time < end
    return local_time >= start or local_time < end


_DIET_RESTRICTIVENESS = {Diet.NONVEG: 0, Diet.EGGETARIAN: 1, Diet.VEG: 2, Diet.JAIN: 3}


def strongest_diet(*diets: Diet | None) -> Diet | None:
    return max(
        (diet for diet in diets if diet is not None),
        key=_DIET_RESTRICTIVENESS.__getitem__,
        default=None,
    )


def allows_diet(diet: Diet | None, dish: Dish | DishSummary) -> bool:
    if diet is None or diet == Diet.NONVEG:
        return True
    if diet == Diet.EGGETARIAN:
        return dish.veg_type in (VegType.VEG, VegType.EGG)
    return dish.veg_type == VegType.VEG and (diet != Diet.JAIN or dish.jain_friendly)


def dish_issue(dish: Dish, diet: Diet | None, exclusions: Collection[str]) -> CommerceIssue | None:
    details: dict[str, str | int | None] = {"dish_id": dish.id}
    if not dish.orderable or dish.allergens is None or not set(dish.allergens).issubset(ALLERGENS):
        return CommerceIssue(
            code="DISH_UNAVAILABLE",
            message="Dish metadata is unavailable for ordering",
            details=details,
        )
    if not allows_diet(diet, dish):
        return CommerceIssue(
            code="DIET_RESTRICTION",
            message="Dish conflicts with the applicable diet",
            details=details,
        )
    if set(dish.allergens).intersection(exclusions):
        return CommerceIssue(
            code="ALLERGEN_RESTRICTION",
            message="Dish has an excluded catalog allergen",
            details=details,
        )
    return None


def lower_limit(*values: int | None) -> int | None:
    return min((value for value in values if value is not None), default=None)


def within_spice(spice: int, minimum: int | None, maximum: int | None) -> bool:
    return (minimum is None or spice >= minimum) and (maximum is None or spice <= maximum)


def load_profile(
    db: Session, owner: UUID, *, lock: Literal["read", "write"] | None = None
) -> Profile:
    stmt = select(Profile).where(Profile.user_id == owner)
    if lock is not None:
        stmt = stmt.with_for_update(read=lock == "read").execution_options(populate_existing=True)
    profile = db.scalar(stmt)
    if profile is None:
        raise CommerceError(404, "PROFILE_UNAVAILABLE", "Profile unavailable")
    return profile


def restaurant_summary(restaurant: Restaurant, local_time: time) -> RestaurantSummary:
    return RestaurantSummary(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        rating=restaurant.rating,
        price_band=restaurant.price_band,
        open_hours=restaurant.open_hours,
        is_open=restaurant_open(restaurant, local_time),
    )


def dish_summary(dish: Dish, travel: Travel | None) -> DishSummary:
    return DishSummary(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        unit_price_paise=dish.price_paise,
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        eta_minutes=dish.prep_minutes + travel.minutes if travel is not None else None,
        eta_is_estimated=travel.approximate_location if travel is not None else False,
    )
