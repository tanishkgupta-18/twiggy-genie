"""add checkout authorization and orders

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("carts", sa.Column("budget_override_paise", sa.BigInteger(), nullable=True))
    op.add_column(
        "carts", sa.Column("budget_override_profile_revision", sa.Integer(), nullable=True)
    )
    op.create_unique_constraint("uq_carts_id_owner", "carts", ["id", "user_id"])
    op.create_check_constraint(
        "ck_carts_budget_override",
        "carts",
        "(budget_override_paise IS NULL AND budget_override_profile_revision IS NULL) OR "
        "(budget_override_paise > 0 AND budget_override_profile_revision IS NOT NULL "
        "AND budget_override_paise IS NOT NULL AND budget_override_profile_revision >= 0)",
    )
    op.create_table(
        "budget_approvals",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("cart_version", sa.BigInteger(), nullable=False),
        sa.Column("profile_revision", sa.Integer(), nullable=False),
        sa.Column("previous_max_paise", sa.BigInteger(), nullable=False),
        sa.Column("new_max_paise", sa.BigInteger(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cart_version > 0 AND profile_revision >= 0", name="ck_budget_approval_versions"
        ),
        sa.CheckConstraint(
            "previous_max_paise >= 0 AND new_max_paise > previous_max_paise",
            name="ck_budget_approval_increase",
        ),
        sa.ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name="fk_budget_approval_cart_owner",
        ),
        sa.PrimaryKeyConstraint("user_id", "action_id"),
        sa.UniqueConstraint("cart_id", "cart_version", name="uq_budget_approval_cart_version"),
    )
    op.create_table(
        "order_confirmations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("cart_version", sa.BigInteger(), nullable=False),
        sa.Column("profile_revision", sa.Integer(), nullable=False),
        sa.Column(
            "channel",
            sa.Enum(
                "web",
                "genie",
                "external",
                name="ck_confirmation_channel",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("requires_extra_confirmation", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "cart_version > 0 AND profile_revision >= 0", name="ck_confirmation_versions"
        ),
        sa.CheckConstraint(
            "consumed_at IS NULL OR invalidated_at IS NULL", name="ck_confirmation_final_state"
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_confirmation_expiry"),
        sa.CheckConstraint(
            "requires_extra_confirmation = (total_paise > 200000)",
            name="ck_confirmation_high_value",
        ),
        sa.CheckConstraint("total_paise > 0", name="ck_confirmation_positive_total"),
        sa.ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name="fk_confirmations_cart_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("digest"),
        sa.UniqueConstraint("id", "cart_id", "user_id", name="uq_confirmations_checkout_identity"),
        sa.UniqueConstraint("id", "user_id", name="uq_confirmations_id_owner"),
    )
    op.create_index(
        "ix_confirmation_pending_cart",
        "order_confirmations",
        ["cart_id", "expires_at"],
        unique=False,
        postgresql_where=sa.text("consumed_at IS NULL AND invalidated_at IS NULL"),
    )
    op.create_table(
        "approval_events",
        sa.Column("confirmation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "stage",
            sa.Enum(
                "approve",
                "high_value",
                name="ck_order_approval_stage",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["confirmation_id", "user_id"],
            ["order_confirmations.id", "order_confirmations.user_id"],
            name="fk_approval_confirmation_owner",
        ),
        sa.PrimaryKeyConstraint("confirmation_id", "stage"),
        sa.UniqueConstraint("user_id", "action_id", name="uq_order_approval_owner_action"),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("confirmation_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(length=4), nullable=False),
        sa.Column("restaurant_name", sa.String(length=200), nullable=False),
        sa.Column("delivery", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("eta_minutes", sa.Integer(), nullable=False),
        sa.Column("eta_is_estimated", sa.Boolean(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PLACED",
                "ACCEPTED",
                "PREPARING",
                "OUT_FOR_DELIVERY",
                "DELIVERED",
                "CANCELLED",
                name="ck_order_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("simulation_mode", sa.String(length=11), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("estimated_delivery_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accept_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prepare_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatch_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deliver_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_transition_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status IN ('DELIVERED', 'CANCELLED')) = (next_transition_at IS NULL)",
            name="ck_order_terminal_schedule",
        ),
        sa.CheckConstraint(
            "simulation_mode IN ('standard', 'accelerated')", name="ck_order_simulation"
        ),
        sa.CheckConstraint(
            "placed_at < accept_at AND accept_at < prepare_at "
            "AND prepare_at < dispatch_at AND dispatch_at < deliver_at",
            name="ck_order_schedule",
        ),
        sa.CheckConstraint("total_paise > 0 AND eta_minutes > 0", name="ck_order_total_eta"),
        sa.ForeignKeyConstraint(
            ["confirmation_id", "cart_id", "user_id"],
            [
                "order_confirmations.id",
                "order_confirmations.cart_id",
                "order_confirmations.user_id",
            ],
            name="fk_order_confirmation_cart_owner",
        ),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cart_id"),
        sa.UniqueConstraint("confirmation_id"),
    )
    op.create_index(
        "ix_orders_due",
        "orders",
        ["next_transition_at"],
        unique=False,
        postgresql_where=sa.text("next_transition_at IS NOT NULL"),
    )
    op.create_index(
        "ix_orders_owner_history", "orders", ["user_id", "placed_at", "id"], unique=False
    )
    op.create_table(
        "order_items",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=5), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_paise", sa.BigInteger(), nullable=False),
        sa.Column("prep_minutes", sa.Integer(), nullable=False),
        sa.Column("catalog_labels", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_order_item_quantity"),
        sa.CheckConstraint(
            "unit_price_paise > 0 AND prep_minutes > 0", name="ck_order_item_values"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
        ),
        sa.PrimaryKeyConstraint("order_id", "dish_id"),
    )
    op.create_table(
        "order_status_events",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PLACED",
                "ACCEPTED",
                "PREPARING",
                "OUT_FOR_DELIVERY",
                "DELIVERED",
                "CANCELLED",
                name="ck_order_event_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.CheckConstraint("reason IS NULL OR status = 'CANCELLED'", name="ck_order_cancel_reason"),
        sa.CheckConstraint("sequence BETWEEN 0 AND 4", name="ck_order_event_sequence"),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
        ),
        sa.PrimaryKeyConstraint("order_id", "sequence"),
        sa.UniqueConstraint("order_id", "status", name="uq_order_status_once"),
    )


def downgrade() -> None:
    op.drop_table("order_status_events")
    op.drop_table("order_items")
    op.drop_index("ix_orders_owner_history", table_name="orders")
    op.drop_index(
        "ix_orders_due",
        table_name="orders",
        postgresql_where=sa.text("next_transition_at IS NOT NULL"),
    )
    op.drop_table("orders")
    op.drop_table("approval_events")
    op.drop_index(
        "ix_confirmation_pending_cart",
        table_name="order_confirmations",
        postgresql_where=sa.text("consumed_at IS NULL AND invalidated_at IS NULL"),
    )
    op.drop_table("order_confirmations")
    op.drop_table("budget_approvals")
    op.drop_constraint("ck_carts_budget_override", "carts", type_="check")
    op.drop_constraint("uq_carts_id_owner", "carts", type_="unique")
    op.drop_column("carts", "budget_override_profile_revision")
    op.drop_column("carts", "budget_override_paise")
