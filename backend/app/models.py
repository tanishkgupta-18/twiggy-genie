"""PostgreSQL mappings for accounts and the supplied catalog."""

from datetime import datetime, time
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.catalog_types import ALLERGENS, CITIES, MAX_BUDGET_RUPEES, Diet, VegType


class Base(DeclarativeBase):
    pass


_CITY_CHECK = f"city IN ({', '.join(repr(city) for city in CITIES)})"
_ALLERGEN_CHECK = f"allergens <@ ARRAY[{', '.join(repr(a) for a in ALLERGENS)}]::varchar[]"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'web' AND email IS NOT NULL AND password_hash IS NOT NULL) OR "
            "(kind = 'eval' AND email IS NULL AND password_hash IS NULL)",
            name="ck_users_credentials_by_kind",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(4))
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint(_CITY_CHECK, name="ck_profiles_city"),
        CheckConstraint(
            "(lat IS NULL AND lng IS NULL) OR "
            "(lat IS NOT NULL AND lng IS NOT NULL AND city IS NOT NULL "
            "AND lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180)",
            name="ck_profiles_coordinates",
        ),
        CheckConstraint(_ALLERGEN_CHECK, name="ck_profiles_allergens"),
        CheckConstraint(
            f"budget_paise BETWEEN 0 AND {MAX_BUDGET_RUPEES * 100}",
            name="ck_profiles_budget",
        ),
        CheckConstraint("revision >= 0", name="ck_profiles_revision"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    address: Mapped[str | None] = mapped_column(String(500))
    personalization_enabled: Mapped[bool] = mapped_column(server_default=text("true"))
    personalization_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    city: Mapped[str | None] = mapped_column(String(32))
    lat: Mapped[float | None]
    lng: Mapped[float | None]
    diet: Mapped[Diet | None] = mapped_column(
        Enum(
            Diet,
            values_callable=lambda enum: [item.value for item in enum],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            name="ck_profiles_diet",
        )
    )
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::varchar[]")
    )
    budget_paise: Mapped[int | None] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WebSession(Base):
    __tablename__ = "web_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_digest: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RateLimitWindow(Base):
    __tablename__ = "rate_limit_windows"
    __table_args__ = (CheckConstraint("hits > 0", name="ck_rate_limit_positive_hits"),)

    action: Mapped[str] = mapped_column(String(20), primary_key=True)
    bucket: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, index=True
    )
    hits: Mapped[int]


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint(_CITY_CHECK, name="ck_restaurants_city"),
        CheckConstraint(
            "lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180", name="ck_restaurants_coordinates"
        ),
        CheckConstraint("rating BETWEEN 0 AND 5", name="ck_restaurants_rating"),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="ck_restaurants_price_band"),
        CheckConstraint("opens_at <> closes_at", name="ck_restaurants_hours"),
        Index("ix_restaurants_city_cuisine", "city", "cuisine"),
    )

    id: Mapped[str] = mapped_column(String(4), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(32))
    cuisine: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text)
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str] = mapped_column(String(11))
    opens_at: Mapped[time]
    closes_at: Mapped[time]
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        UniqueConstraint("id", "restaurant_id", name="uq_dishes_id_restaurant"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="ck_dishes_rating"),
        CheckConstraint("price_paise > 0", name="ck_dishes_price"),
        CheckConstraint("prep_minutes BETWEEN 1 AND 1440", name="ck_dishes_prep"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="ck_dishes_spice"),
        CheckConstraint(
            f"NOT orderable OR (allergens IS NOT NULL AND {_ALLERGEN_CHECK})",
            name="ck_dishes_orderable_allergens",
        ),
        CheckConstraint(
            "NOT orderable OR (NOT jain_friendly OR veg_type = 'veg') "
            "AND (veg_type <> 'veg' OR NOT ('egg' = ANY(allergens))) "
            "AND (veg_type <> 'egg' OR 'egg' = ANY(allergens))",
            name="ck_dishes_orderable_diet",
        ),
        Index("ix_dishes_restaurant_diet", "restaurant_id", "veg_type", "jain_friendly"),
    )

    id: Mapped[str] = mapped_column(String(5), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(200))
    veg_type: Mapped[VegType] = mapped_column(
        Enum(
            VegType,
            values_callable=lambda enum: [item.value for item in enum],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            name="ck_dishes_veg_type",
        )
    )
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    price_paise: Mapped[int] = mapped_column(BigInteger)
    prep_minutes: Mapped[int]
    rating: Mapped[float]
    orderable: Mapped[bool]
    quarantine_reason: Mapped[str | None] = mapped_column(Text)


class Cart(Base):
    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE', 'ORDERED', 'ABANDONED')", name="ck_carts_status"),
        CheckConstraint("version > 0", name="ck_carts_version"),
        CheckConstraint(_ALLERGEN_CHECK, name="ck_carts_allergens"),
        CheckConstraint(
            f"max_total_paise BETWEEN 0 AND {MAX_BUDGET_RUPEES * 100}",
            name="ck_carts_budget",
        ),
        CheckConstraint("max_eta_minutes > 0", name="ck_carts_eta"),
        CheckConstraint(
            "min_spice BETWEEN 0 AND 5 AND max_spice BETWEEN 0 AND 5 AND min_spice <= max_spice",
            name="ck_carts_spice",
        ),
        UniqueConstraint("id", "restaurant_id", name="uq_carts_id_restaurant"),
        UniqueConstraint("id", "user_id", name="uq_carts_id_owner"),
        UniqueConstraint("user_id", "version", name="uq_carts_user_version"),
        CheckConstraint(
            "(budget_override_paise IS NULL AND budget_override_profile_revision IS NULL) OR "
            "(budget_override_paise > 0 AND budget_override_profile_revision IS NOT NULL "
            "AND budget_override_paise IS NOT NULL AND budget_override_profile_revision >= 0)",
            name="ck_carts_budget_override",
        ),
        Index(
            "uq_carts_active_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str | None] = mapped_column(
        ForeignKey("restaurants.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(String(9), server_default="ACTIVE")
    version: Mapped[int] = mapped_column(BigInteger)
    max_total_paise: Mapped[int | None] = mapped_column(BigInteger)
    budget_override_paise: Mapped[int | None] = mapped_column(BigInteger)
    budget_override_profile_revision: Mapped[int | None]
    diet: Mapped[Diet | None] = mapped_column(
        Enum(
            Diet,
            values_callable=lambda enum: [item.value for item in enum],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            name="ck_carts_diet",
        )
    )
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::varchar[]")
    )
    max_eta_minutes: Mapped[int | None]
    min_spice: Mapped[int | None]
    max_spice: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "restaurant_id"],
            ["carts.id", "carts.restaurant_id"],
            name="fk_cart_items_cart_restaurant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_cart_items_dish_restaurant",
            ondelete="RESTRICT",
        ),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_cart_items_quantity"),
        Index("ix_cart_items_dish_restaurant", "dish_id", "restaurant_id"),
    )

    cart_id: Mapped[UUID] = mapped_column(primary_key=True)
    dish_id: Mapped[str] = mapped_column(String(5), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(String(4))
    quantity: Mapped[int]


class CartQuantityTarget(Base):
    __tablename__ = "cart_quantity_targets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "restaurant_id"],
            ["carts.id", "carts.restaurant_id"],
            name="fk_cart_targets_cart_restaurant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_cart_targets_dish_restaurant",
            ondelete="RESTRICT",
        ),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_cart_targets_quantity"),
        Index("ix_cart_targets_dish_restaurant", "dish_id", "restaurant_id"),
    )

    cart_id: Mapped[UUID] = mapped_column(primary_key=True)
    dish_id: Mapped[str] = mapped_column(String(5), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(String(4))
    quantity: Mapped[int]
