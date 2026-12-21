"""Durable checkout authorizations, order snapshots, and lifecycle events."""

from datetime import datetime
from enum import StrEnum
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
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base

HIGH_VALUE_PAISE = 200_000


class CheckoutChannel(StrEnum):
    WEB = "web"
    GENIE = "genie"
    EXTERNAL = "external"


class ApprovalStage(StrEnum):
    APPROVE = "approve"
    HIGH_VALUE = "high_value"


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name="fk_confirmations_cart_owner",
        ),
        UniqueConstraint("id", "cart_id", "user_id", name="uq_confirmations_checkout_identity"),
        UniqueConstraint("id", "user_id", name="uq_confirmations_id_owner"),
        CheckConstraint(
            "cart_version > 0 AND profile_revision >= 0", name="ck_confirmation_versions"
        ),
        CheckConstraint("expires_at > created_at", name="ck_confirmation_expiry"),
        CheckConstraint("total_paise > 0", name="ck_confirmation_positive_total"),
        CheckConstraint(
            "consumed_at IS NULL OR invalidated_at IS NULL",
            name="ck_confirmation_final_state",
        ),
        CheckConstraint(
            f"requires_extra_confirmation = (total_paise > {HIGH_VALUE_PAISE})",
            name="ck_confirmation_high_value",
        ),
        Index(
            "ix_confirmation_pending_cart",
            "cart_id",
            "expires_at",
            postgresql_where=text("consumed_at IS NULL AND invalidated_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID]
    cart_id: Mapped[UUID]
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    cart_version: Mapped[int] = mapped_column(BigInteger)
    profile_revision: Mapped[int]
    channel: Mapped[CheckoutChannel] = mapped_column(
        Enum(
            CheckoutChannel,
            values_callable=lambda enum: [row.value for row in enum],
            name="ck_confirmation_channel",
            native_enum=False,
            create_constraint=True,
        )
    )
    snapshot: Mapped[dict[str, object]] = mapped_column(JSONB)
    total_paise: Mapped[int] = mapped_column(BigInteger)
    requires_extra_confirmation: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApprovalEvent(Base):
    __tablename__ = "approval_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["confirmation_id", "user_id"],
            ["order_confirmations.id", "order_confirmations.user_id"],
            name="fk_approval_confirmation_owner",
        ),
        UniqueConstraint("user_id", "action_id", name="uq_order_approval_owner_action"),
    )

    confirmation_id: Mapped[UUID] = mapped_column(primary_key=True)
    stage: Mapped[ApprovalStage] = mapped_column(
        Enum(
            ApprovalStage,
            values_callable=lambda enum: [row.value for row in enum],
            name="ck_order_approval_stage",
            native_enum=False,
            create_constraint=True,
        ),
        primary_key=True,
    )
    user_id: Mapped[UUID]
    action_id: Mapped[UUID]
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BudgetApproval(Base):
    __tablename__ = "budget_approvals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name="fk_budget_approval_cart_owner",
        ),
        UniqueConstraint("cart_id", "cart_version", name="uq_budget_approval_cart_version"),
        CheckConstraint(
            "cart_version > 0 AND profile_revision >= 0", name="ck_budget_approval_versions"
        ),
        CheckConstraint(
            "previous_max_paise >= 0 AND new_max_paise > previous_max_paise",
            name="ck_budget_approval_increase",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    action_id: Mapped[UUID] = mapped_column(primary_key=True)
    cart_id: Mapped[UUID]
    cart_version: Mapped[int] = mapped_column(BigInteger)
    profile_revision: Mapped[int]
    previous_max_paise: Mapped[int] = mapped_column(BigInteger)
    new_max_paise: Mapped[int] = mapped_column(BigInteger)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["confirmation_id", "cart_id", "user_id"],
            [
                "order_confirmations.id",
                "order_confirmations.cart_id",
                "order_confirmations.user_id",
            ],
            name="fk_order_confirmation_cart_owner",
        ),
        CheckConstraint("total_paise > 0 AND eta_minutes > 0", name="ck_order_total_eta"),
        CheckConstraint(
            "simulation_mode IN ('standard', 'accelerated')", name="ck_order_simulation"
        ),
        CheckConstraint(
            "placed_at < accept_at AND accept_at < prepare_at AND prepare_at < dispatch_at "
            "AND dispatch_at < deliver_at",
            name="ck_order_schedule",
        ),
        CheckConstraint(
            "(status IN ('DELIVERED', 'CANCELLED')) = (next_transition_at IS NULL)",
            name="ck_order_terminal_schedule",
        ),
        Index("ix_orders_owner_history", "user_id", "placed_at", "id"),
        Index(
            "ix_orders_due",
            "next_transition_at",
            postgresql_where=text("next_transition_at IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID]
    cart_id: Mapped[UUID] = mapped_column(unique=True)
    confirmation_id: Mapped[UUID] = mapped_column(unique=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id", ondelete="RESTRICT"))
    restaurant_name: Mapped[str] = mapped_column(String(200))
    delivery: Mapped[dict[str, object]] = mapped_column(JSONB)
    total_paise: Mapped[int] = mapped_column(BigInteger)
    eta_minutes: Mapped[int]
    eta_is_estimated: Mapped[bool]
    status: Mapped[OrderStatus] = mapped_column(
        Enum(
            OrderStatus,
            values_callable=lambda enum: [row.value for row in enum],
            name="ck_order_status",
            native_enum=False,
            create_constraint=True,
        )
    )
    simulation_mode: Mapped[str] = mapped_column(String(11))
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    estimated_delivery_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accept_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    prepare_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dispatch_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deliver_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_transition_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_order_item_quantity"),
        CheckConstraint("unit_price_paise > 0 AND prep_minutes > 0", name="ck_order_item_values"),
    )

    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(String(5), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int]
    unit_price_paise: Mapped[int] = mapped_column(BigInteger)
    prep_minutes: Mapped[int]
    catalog_labels: Mapped[dict[str, object]] = mapped_column(JSONB)


class OrderStatusEvent(Base):
    __tablename__ = "order_status_events"
    __table_args__ = (
        UniqueConstraint("order_id", "status", name="uq_order_status_once"),
        CheckConstraint("sequence BETWEEN 0 AND 4", name="ck_order_event_sequence"),
        CheckConstraint("reason IS NULL OR status = 'CANCELLED'", name="ck_order_cancel_reason"),
    )

    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[OrderStatus] = mapped_column(
        Enum(
            OrderStatus,
            values_callable=lambda enum: [row.value for row in enum],
            name="ck_order_event_status",
            native_enum=False,
            create_constraint=True,
        )
    )
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(300))
